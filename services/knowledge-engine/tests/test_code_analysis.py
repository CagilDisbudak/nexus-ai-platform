"""Tree-sitter extraction and cross-file resolution per language (CODE-001 to CODE-003, CODE-005)."""

from __future__ import annotations

import pytest

from nexus_knowledge.code.analysis import analyze, file_role, is_manifest, language_for
from nexus_knowledge.code.drafts import FileAnalysis, generic_argument, string_value
from nexus_knowledge.code.graph import EdgeDraft, GraphResult, build_graph, route_pattern
from nexus_knowledge.code.manifests import parse_manifest
from tests.code_fixtures import (
    ALL_LANGUAGES,
    FLASK_FASTAPI_REPO,
    JAVA_REPO,
    JS_REPO,
    PYTHON_REPO,
    TS_REPO,
)


def _analyze(files: dict[str, str]) -> tuple[dict[str, FileAnalysis], GraphResult]:
    analyses = {
        path: a for path, content in files.items() if (a := analyze(path, content.encode()))
    }
    manifests = {path: parse_manifest(path, c) for path, c in files.items() if is_manifest(path)}
    return analyses, build_graph(analyses, set(files), manifests)


def _label(analyses: dict[str, FileAnalysis], path: str | None, index: int | None) -> str | None:
    if path is None:
        return None
    if index is None:
        return path
    return analyses[path].symbols[index].qualified_name


def _edges(
    analyses: dict[str, FileAnalysis], result: GraphResult, kind: str
) -> set[tuple[str | None, str | None, str, float]]:
    def label(edge: EdgeDraft) -> tuple[str | None, str | None, str, float]:
        target = _label(analyses, edge.target_path, edge.target_symbol) or edge.target_external
        return (
            _label(analyses, edge.source_path, edge.source_symbol),
            target,
            edge.provenance,
            edge.confidence,
        )

    return {label(edge) for edge in result.edges if edge.kind == kind}


def _symbols(analyses: dict[str, FileAnalysis], kind: str) -> dict[str, dict[str, object]]:
    return {s.name: s.details for a in analyses.values() for s in a.symbols if s.kind == kind}


def test_python_django_drf_symbols_and_edges() -> None:
    analyses, result = _analyze(PYTHON_REPO)
    services = analyses["bank/accounts/services.py"]
    assert [(s.kind, s.name) for s in services.symbols] == [
        ("module", "services"),
        ("function", "remaining_limit"),
        ("function", "spent_today"),
        ("function", "update_daily_limit"),
        ("function", "legacy_export"),
        ("class", "LimitPolicy"),
        ("method", "check"),
        ("method", "limit_for"),
    ]
    assert services.symbols[1].signature == "def remaining_limit(account: Account) -> Decimal"
    calls = _edges(analyses, result, "CALLS")
    assert (
        "bank.accounts.services.remaining_limit",
        "bank.accounts.services.spent_today",
        "static",
        1.0,
    ) in calls
    # self.method() resolves to the enclosing class; module.function() through an explicit import.
    assert (
        "bank.accounts.services.LimitPolicy.check",
        "bank.accounts.services.LimitPolicy.limit_for",
        "static",
        1.0,
    ) in calls
    assert (
        "bank.accounts.views.AccountViewSet.daily_limit",
        "bank.accounts.services.update_daily_limit",
        "static",
        1.0,
    ) in calls
    # The receiver type comes from an assignment, which Python does not enforce: inferred.
    assert (
        "bank.accounts.views.health",
        "bank.accounts.services.LimitPolicy.check",
        "inferred",
        0.85,
    ) in calls
    imports = _edges(analyses, result, "IMPORTS")
    assert (
        "bank.accounts.services",
        "bank.accounts.models.Account",
        "static",
        1.0,
    ) in imports
    assert ("bank.accounts.models", "django.db", "static", 1.0) in imports
    assert ("bank.accounts.views", "bank/accounts/services.py", "static", 1.0) in imports
    extends = _edges(analyses, result, "EXTENDS")
    assert (
        "bank.accounts.models.Account",
        "django.db.models.Model",
        "static",
        1.0,
    ) in extends
    assert _symbols(analyses, "model") == {
        "Account": {"framework": "django"},
        "Transaction": {"framework": "django"},
    }
    assert (
        "bank.accounts.models.Transaction",
        "bank.accounts.models.Account",
        "static",
        1.0,
    ) in _edges(analyses, result, "REFERENCES")
    endpoints = _symbols(analyses, "endpoint")
    assert set(endpoints) == {
        "GET /api/accounts/",
        "GET /api/accounts/{pk}/",
        "PATCH /api/accounts/{pk}/daily-limit/",
        "GET /api/health/",
    }
    assert endpoints["PATCH /api/accounts/{pk}/daily-limit/"]["handler"] == (
        "bank.accounts.views.AccountViewSet.daily_limit"
    )
    assert endpoints["GET /api/health/"]["framework"] == "django"
    tests = {s.qualified_name for a in analyses.values() for s in a.symbols if s.kind == "test"}
    assert tests == {
        "bank.accounts.tests.test_services.test_rejects_non_positive_limit",
        "bank.accounts.tests.test_services.test_patch_endpoint",
        "bank.accounts.tests.test_services.TestPolicy.test_policy",
    }
    tested = _edges(analyses, result, "TESTS")
    assert (
        "bank.accounts.tests.test_services.test_rejects_non_positive_limit",
        "bank.accounts.services.update_daily_limit",
        "inferred",
        0.8,
    ) in tested
    # A test-client request is matched to the endpoint's route pattern.
    assert (
        "bank.accounts.tests.test_services.test_patch_endpoint",
        "PATCH /api/accounts/{pk}/daily-limit/",
        "inferred",
        0.7,
    ) in tested
    assert all(provenance == "inferred" for _, _, provenance, _ in tested)
    assert analyses["bank/manage.py"].entry_points[1].kind == "main"
    broken = analyses["bank/broken.py"]
    assert broken.error_count >= 1
    assert [s.name for s in broken.symbols][:2] == [
        "broken",
        "fine",
    ]  # partial trees are still used


def test_flask_fastapi_and_sqlalchemy() -> None:
    analyses, result = _analyze(FLASK_FASTAPI_REPO)
    assert set(_symbols(analyses, "endpoint")) == {
        "GET /ping",
        "POST /ping",
        "GET /api/items/<int:item_id>",
        "DELETE /v1/orders/{order_id}",
    }
    assert _symbols(analyses, "endpoint")["DELETE /v1/orders/{order_id}"]["framework"] == "fastapi"
    models = _symbols(analyses, "model")
    assert models["Order"]["framework"] == "sqlalchemy"
    assert "Base" not in models
    assert ("svc.api.Order", "svc.api.Line", "static", 1.0) in _edges(
        analyses, result, "REFERENCES"
    )
    kinds = {e.kind for a in analyses.values() for e in a.entry_points}
    assert kinds == {"application"}


def test_javascript_commonjs_express_and_jest() -> None:
    analyses, result = _analyze(JS_REPO)
    endpoints = _symbols(analyses, "endpoint")
    assert set(endpoints) == {"GET /users", "POST /users", "GET /health"}
    assert endpoints["GET /users"]["handler"] == "web/src/users.listUsers"
    exposes = _edges(analyses, result, "EXPOSES")
    assert ("GET /health", "web/src/users.health", "static", 1.0) in exposes
    calls = _edges(analyses, result, "CALLS")
    assert ("web/src/users.UserStore.active", "web/src/users.Store.all", "static", 1.0) in calls
    assert ("web/src/server", "web/src/audit.audit", "static", 1.0) in calls
    tests = [s for a in analyses.values() for s in a.symbols if s.kind == "test"]
    assert [(t.name, t.details) for t in tests] == [("users", {"suite": True}), ("lists users", {})]
    assert (
        "web/src/users.test > users > lists users",
        "web/src/users.listUsers",
        "inferred",
        0.8,
    ) in _edges(analyses, result, "TESTS")
    assert analyses["web/src/server.js"].entry_points[0].detail == "app.listen()"
    assert (
        analyses["web/src/users.js"]
        .symbols[analyses["web/src/users.js"].top_level("health") or 0]
        .kind
        == "function"
    )


def test_typescript_interfaces_typeorm_and_tsx() -> None:
    analyses, result = _analyze(TS_REPO)
    assert analyses["ui/src/App.tsx"].error_count == 0  # parsed with the TSX grammar
    assert (
        "ui/src/repository.BaseRepository",
        "ui/src/repository.Repository",
        "static",
        1.0,
    ) in _edges(analyses, result, "IMPLEMENTS")
    assert (
        "ui/src/user.UserRepository",
        "ui/src/repository.BaseRepository",
        "static",
        1.0,
    ) in _edges(analyses, result, "EXTENDS")
    calls = _edges(analyses, result, "CALLS")
    # this.find() is inherited from the base class in another file.
    assert (
        "ui/src/user.UserRepository.byName",
        "ui/src/repository.BaseRepository.find",
        "static",
        1.0,
    ) in calls
    # The default import resolves to the default-exported function.
    assert ("ui/src/App.App", "ui/src/user.makeRepository", "static", 1.0) in calls
    assert _symbols(analyses, "model") == {"User": {"framework": "typeorm"}}
    interface = analyses["ui/src/repository.ts"].symbols[1]
    assert (interface.name, interface.details) == ("Repository", {"interface": True})


def test_java_spring_jpa_and_junit() -> None:
    analyses, result = _analyze(JAVA_REPO)
    endpoints = _symbols(analyses, "endpoint")
    assert set(endpoints) == {"GET /api/accounts/{id}/limit", "DELETE /api/accounts/{id}"}
    assert endpoints["GET /api/accounts/{id}/limit"]["handler"] == (
        "com.bank.web.AccountController.limit"
    )
    assert _symbols(analyses, "model") == {
        "Account": {"framework": "jpa"},
        "Customer": {"framework": "jpa"},
    }
    calls = _edges(analyses, result, "CALLS")
    # The field's declared type makes the call static.
    assert (
        "com.bank.web.AccountController.limit",
        "com.bank.service.AccountService.limitOf",
        "static",
        1.0,
    ) in calls
    assert (
        "com.bank.service.AccountService.limitOf",
        "com.bank.model.Account.limit",
        "static",
        1.0,
    ) in calls
    assert (
        "com.bank.service.AccountService",
        "com.bank.service.LimitService",
        "static",
        1.0,
    ) in _edges(analyses, result, "IMPLEMENTS")
    # On-demand import resolved to the types the file uses; same-package use is a reference.
    assert (
        "com.bank.service.AccountService",
        "com.bank.model.Account",
        "static",
        1.0,
    ) in _edges(analyses, result, "IMPORTS")
    references = _edges(analyses, result, "REFERENCES")
    assert ("com.bank.model.Account", "com.bank.model.Customer", "static", 1.0) in references
    assert (
        "com.bank.service.AccountServiceTest",
        "com.bank.service.AccountService",
        "static",
        1.0,
    ) in references
    tests = _edges(analyses, result, "TESTS")
    assert (
        "com.bank.service.AccountServiceTest.computesLimit",
        "com.bank.service.AccountService.limitOf",
        "inferred",
        0.8,
    ) in tests
    assert (
        "com.bank.service.AccountServiceTest",
        "com.bank.service.AccountService",
        "inferred",
        0.5,
    ) in tests
    controller = analyses["core/src/main/java/com/bank/web/AccountController.java"]
    assert controller.entry_points[0].detail == "main(String[])"


def test_name_only_calls_are_inferred_and_ambiguity_is_bounded() -> None:
    files = {
        "a.py": "def handle(job):\n    job.process_batch()\n    job.get()\n",
        "b.py": "class Worker:\n    def process_batch(self):\n        return 1\n",
        "c.py": "class Other:\n    def get(self):\n        return 2\n",
    }
    analyses, result = _analyze(files)
    calls = _edges(analyses, result, "CALLS")
    assert calls == {("a.handle", "b.Worker.process_batch", "inferred", 0.6)}  # `get` is too common
    assert result.unresolved_calls == 1


def test_dependency_manifests() -> None:
    for path in ("core/pom.xml", "core/build.gradle", "svc/pyproject.toml", "web/package.json"):
        assert is_manifest(path)
    pom = parse_manifest("core/pom.xml", JAVA_REPO["core/pom.xml"])
    assert [(d.name, d.version_spec, d.scope) for d in pom] == [
        ("org.springframework:spring-webmvc", "6.2.1", "compile"),
        ("org.junit.jupiter:junit-jupiter", "5.11.0", "test"),
    ]
    gradle = parse_manifest("core/build.gradle", JAVA_REPO["core/build.gradle"])
    assert {(d.name, d.version_spec, d.scope) for d in gradle} == {
        ("com.google.guava:guava", "33.0.0-jre", "implementation"),
        ("org.mockito:mockito-core", "5.12.0", "testImplementation"),
    }
    pyproject = parse_manifest("svc/pyproject.toml", FLASK_FASTAPI_REPO["svc/pyproject.toml"])
    assert {(d.name, d.version_spec, d.scope) for d in pyproject} == {
        ("fastapi", ">=0.110", "main"),
        ("flask", "==3.1.0", "main"),
        ("pytest", "", "optional:dev"),
        ("ruff", "", "group:lint"),
        ("requests", "^2.32", "main"),
    }
    requirements = parse_manifest(
        "requirements-dev.txt",
        "# tools\n-r base.txt\nruff>=0.15 ; python_version>'3'\ngit+https://x/y\n",
    )
    assert [(d.name, d.version_spec, d.scope, d.line) for d in requirements] == [
        ("ruff", ">=0.15", "dev", 3)
    ]
    # Entity declarations are refused before the XML parser sees them; malformed files yield nothing.
    assert parse_manifest("pom.xml", "<!DOCTYPE x [<!ENTITY a 'b'>]><project/>") == []
    assert parse_manifest("package.json", "{not json") == []
    assert parse_manifest("package.json", "[]") == []
    assert parse_manifest("pyproject.toml", "[project") == []
    assert parse_manifest("setup.cfg", "[metadata]") == []


def test_languages_roles_and_helpers() -> None:
    assert language_for("a/b.tsx") == "typescript"
    assert language_for("a/b.mjs") == "javascript"
    assert language_for("README.md") is None
    assert analyze("README.md", b"# hi") is None
    assert file_role("requirements.txt", None) == "manifest"
    assert file_role("tests/test_x.py", "python") == "test"
    assert file_role("src/App.test.tsx", "typescript") == "test"
    assert file_role("src/test/java/a/BTest.java", "java") == "test"
    assert file_role("bank/settings.py", "python") == "config"
    assert file_role("docker-compose.yml", None) == "config"
    assert file_role("src/app.py", "python") == "source"
    assert file_role("docs/guide.md", None) == "docs"
    assert file_role("assets/logo.svg", None) == "other"
    assert generic_argument("Mapped[list['Line']]") == "Line"
    assert generic_argument("List<Account>") == "Account"
    assert generic_argument("Account") is None
    assert string_value(None) is None
    pattern = route_pattern("/api/accounts/<int:pk>/limit/")
    assert pattern.fullmatch("api/accounts/7/limit")
    assert not pattern.fullmatch("api/accounts/7")
    assert route_pattern("^users/(?P<id>[0-9]+)/$").fullmatch("users/12")
    assert route_pattern("/users/:id").fullmatch("users/abc")


@pytest.mark.parametrize("path", sorted(p for p in ALL_LANGUAGES if language_for(p)))
def test_every_fixture_file_parses(path: str) -> None:
    analysis = analyze(path, ALL_LANGUAGES[path].encode())
    assert analysis is not None
    assert analysis.symbols[0].kind == "module"
    assert analysis.error_count == (1 if path == "bank/broken.py" else 0)
