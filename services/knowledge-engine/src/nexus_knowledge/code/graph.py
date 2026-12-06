"""Cross-file resolution: turns per-file parse results into the repository graph (CODE-003, CODE-005).

Every edge points from the dependent to what it depends on (importer → imported, caller → callee,
subclass → base, endpoint → handler, test → tested code, manifest → dependency), so change impact is a reverse
traversal. Provenance rules:

- IMPORTS: ``static`` when the module resolves to exactly one repository file (or is external, named as
  written); ``inferred`` when several files could match and the closest one was chosen.
- CALLS: ``static`` when the callee resolves through the syntax alone (a definition in an enclosing scope, the
  enclosing class for self/this/super, an imported module or class, or a declared Java type); ``inferred``
  for receiver types guessed from assignments or annotations (0.85) and for name-only matches (0.6 split
  between at most three candidates; common method names are never matched by name).
- EXTENDS / IMPLEMENTS / REFERENCES: ``static`` when the type resolves (or is external and named as written);
  ``inferred`` for name-only matches.
- EXPOSES: ``static`` (route registrations and decorators are syntax).
- TESTS: always ``inferred`` (calls from tests, test-client routes, imports, naming conventions).
"""

from __future__ import annotations

import builtins
import posixpath
import re
from collections import defaultdict
from dataclasses import dataclass, field

from nexus_knowledge.code.drafts import (
    HTTP_METHODS,
    CallDraft,
    FileAnalysis,
    ImportDraft,
    RouteDraft,
    SymbolDraft,
    strip_generics,
)
from nexus_knowledge.code.manifests import DependencyDraft

STATIC = "static"
INFERRED = "inferred"
_CALLABLE = {"function", "method", "class", "model", "test"}
_TYPES = {"class", "model"}
_JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
# Never matched by name only: too common to identify a callee.
_COMMON_WORDS = (
    "get set add append extend insert update save delete remove pop clear copy items keys values filter exclude "
    "all first last count exists create get_or_create order_by select_related prefetch_related annotate "
    "aggregate map forEach reduce push then catch finally join split strip format replace lower upper "
    "startswith endswith read write close open send emit on off log info debug warning warn error exception "
    "print len str int float list dict tuple toString equals hashCode size isEmpty length stream collect of "
    "apply call bind run execute init __init__ main setUp tearDown assertEqual assertTrue assertFalse "
    "assertIn assertRaises expect toBe toEqual is_valid json data render validate clean find findOne "
    "findAll findById orElse orElseThrow put patch post head options use listen next resolve reject "
    "sort reverse index trim parse dumps loads encode decode"
)
_COMMON_NAMES = frozenset(_COMMON_WORDS.split())
_JS_GLOBALS = (
    "require console setTimeout setInterval clearTimeout clearInterval parseInt parseFloat Number String "
    "Boolean Array Object Promise JSON Math Date Error TypeError Map Set WeakMap Symbol fetch describe it "
    "test expect beforeEach afterEach beforeAll afterAll jest isNaN encodeURIComponent"
)
_BUILTINS = {
    "python": frozenset(dir(builtins)) | {"super"},
    "javascript": frozenset(_JS_GLOBALS.split()),
    "java": frozenset(),
}
_BUILTINS["typescript"] = _BUILTINS["javascript"]
_STANDARD_ACTIONS = {
    "list": ("GET", False),
    "create": ("POST", False),
    "retrieve": ("GET", True),
    "update": ("PUT", True),
    "partial_update": ("PATCH", True),
    "destroy": ("DELETE", True),
}
_VIEWSET_ACTIONS = {
    "ModelViewSet": tuple(_STANDARD_ACTIONS),
    "ReadOnlyModelViewSet": ("list", "retrieve"),
    "ListModelMixin": ("list",),
    "CreateModelMixin": ("create",),
    "RetrieveModelMixin": ("retrieve",),
    "UpdateModelMixin": ("update", "partial_update"),
    "DestroyModelMixin": ("destroy",),
}
_ROUTE_PARAMETER = re.compile(r"<[^>]+>|\{[^}]+\}|:[A-Za-z_]\w*|\(\?P<[^>]+>[^)]*\)|\([^)]*\)")


@dataclass(frozen=True, slots=True)
class Ref:
    path: str
    symbol: int | None


@dataclass(frozen=True, slots=True)
class Binding:
    path: str | None = None
    symbol: int | None = None
    member: str | None = None
    external: str | None = None
    certain: bool = True


@dataclass(slots=True)
class EdgeDraft:
    kind: str
    source_path: str
    source_symbol: int | None
    target_path: str | None
    target_symbol: int | None
    target_external: str | None
    provenance: str
    confidence: float
    line: int | None


@dataclass(slots=True)
class GraphResult:
    edges: list[EdgeDraft]
    unresolved_calls: int = 0
    endpoints: int = 0
    models: int = 0
    tests: int = 0
    warnings: list[str] = field(default_factory=list)


def _python_parts(path: str) -> list[str]:
    parts = path.removesuffix(".py").split("/")
    return parts[:-1] if parts[-1] == "__init__" else parts


def _stem(path: str) -> str:
    return posixpath.splitext(posixpath.basename(path))[0]


def _external_package(spec: str) -> str:
    if spec.startswith("@"):
        return "/".join(spec.split("/")[:2])
    return spec.split("/", 1)[0]


def route_pattern(route: str) -> re.Pattern[str]:
    cleaned = route.strip().lstrip("^").rstrip("$").strip("/")
    pieces = []
    last = 0
    for match in _ROUTE_PARAMETER.finditer(cleaned):
        pieces.append(re.escape(cleaned[last : match.start()]))
        pieces.append("[^/]+")
        last = match.end()
    pieces.append(re.escape(cleaned[last:]))
    return re.compile("".join(pieces))


def _django_route(*parts: str) -> str:
    joined = "".join(part.lstrip("^").rstrip("$") for part in parts)
    return "/" + re.sub(r"/{2,}", "/", joined.lstrip("/"))


class GraphBuilder:
    def __init__(
        self,
        analyses: dict[str, FileAnalysis],
        all_paths: set[str],
        manifests: dict[str, list[DependencyDraft]],
    ) -> None:
        self.files = analyses
        self.all_paths = all_paths
        self.manifests = manifests
        self.edges: dict[tuple[object, ...], EdgeDraft] = {}
        self.bindings: dict[str, dict[str, Binding]] = {path: {} for path in analyses}
        self.calls_from: dict[tuple[str, int], list[tuple[Ref, str, float]]] = defaultdict(list)
        self.endpoints: list[tuple[str, int, str, re.Pattern[str]]] = []
        self.unresolved_calls = 0
        self.python_modules: dict[str, list[str]] = defaultdict(list)
        self.java_types: dict[str, Ref] = {}
        self.java_packages: dict[str, list[tuple[str, Ref]]] = defaultdict(list)
        self.by_name: dict[str, list[Ref]] = defaultdict(list)
        for path, analysis in analyses.items():
            if analysis.language == "python":
                parts = _python_parts(path)
                for start in range(len(parts)):
                    self.python_modules[".".join(parts[start:])].append(path)
            for index, symbol in enumerate(analysis.symbols):
                if analysis.language == "java" and symbol.kind in _TYPES:
                    self.java_types[symbol.qualified_name] = Ref(path, index)
                    if symbol.parent == 0:
                        self.java_packages[analysis.package].append((symbol.name, Ref(path, index)))
                if symbol.kind in {"function", "method", "class", "model"}:
                    self.by_name[symbol.name].append(Ref(path, index))

    # Edges ---------------------------------------------------------------------------------------------
    def edge(
        self,
        kind: str,
        source: Ref,
        target: Ref | None,
        *,
        external: str | None = None,
        provenance: str = STATIC,
        confidence: float = 1.0,
        line: int | None = None,
    ) -> None:
        if target is None and external is None:
            return
        if target is not None and (target.path, target.symbol) == (source.path, source.symbol):
            return
        key = (
            kind,
            source.path,
            source.symbol,
            target.path if target else None,
            target.symbol if target else None,
            None if target else external[:300] if external else None,
        )
        current = self.edges.get(key)
        if current is not None and (
            current.provenance == STATIC or current.confidence >= confidence
        ):
            return
        self.edges[key] = EdgeDraft(
            kind,
            source.path,
            source.symbol,
            target.path if target else None,
            target.symbol if target else None,
            None if target else (external or "")[:300],
            provenance,
            round(min(max(confidence, 0.01), 1.0), 2),
            line,
        )

    def symbol(self, ref: Ref) -> SymbolDraft | None:
        if ref.symbol is None:
            return None
        return self.files[ref.path].symbols[ref.symbol]

    # Module resolution ---------------------------------------------------------------------------------
    def resolve_python(self, importer: str, module: str, level: int) -> tuple[str, bool] | None:
        if level:
            base = importer.split("/")[:-1]
            if level > 1:
                if len(base) < level - 1:
                    return None
                base = base[: len(base) - (level - 1)]
            parts = base + ([p for p in module.split(".") if p] if module else [])
            candidates = ["/".join([*parts, "__init__.py"])]
            if module:
                candidates.insert(0, "/".join(parts) + ".py")
            for candidate in candidates:
                if candidate in self.files:
                    return candidate, True
            return None
        importer_dir = posixpath.dirname(importer)
        depth = len(module.split("."))
        valid = []
        for path in self.python_modules.get(module, []):
            root = "/".join(_python_parts(path)[:-depth])
            if (
                root in {"", "src", "lib"}
                or importer_dir == root
                or importer_dir.startswith(root + "/")
            ):
                valid.append(path)
        if len(valid) == 1:
            return valid[0], True
        if valid:
            best = max(valid, key=lambda p: len(posixpath.commonprefix([p, importer])))
            return best, False
        return None

    def resolve_js(self, importer: str, spec: str) -> str | None:
        if not spec.startswith("."):
            return None
        base = posixpath.normpath(posixpath.join(posixpath.dirname(importer), spec))
        if base.startswith(".."):
            return None
        stem, extension = posixpath.splitext(base)
        candidates = [base, *(base + e for e in _JS_EXTENSIONS)]
        candidates += [f"{base}/index{e}" for e in _JS_EXTENSIONS]
        if extension in {".js", ".jsx", ".mjs", ".cjs"}:
            candidates += [stem + ".ts", stem + ".tsx"]
        code = next((c for c in candidates if c in self.files), None)
        return code or next((c for c in candidates if c in self.all_paths), None)

    # Bindings ------------------------------------------------------------------------------------------
    def build_bindings(self) -> None:
        for path, analysis in self.files.items():
            if analysis.language == "python":
                self._python_bindings(path, analysis)
            elif analysis.language == "java":
                self._java_bindings(path, analysis)
            else:
                self._js_bindings(path, analysis)

    def _python_bindings(self, path: str, analysis: FileAnalysis) -> None:
        local = self.bindings[path]
        for item in analysis.imports:
            prefix = "." * item.level
            if item.names or item.wildcard:
                module = self.resolve_python(path, item.module, item.level)
                for member, alias in item.names:
                    dotted = f"{item.module}.{member}" if item.module else member
                    submodule = self.resolve_python(path, dotted, item.level)
                    if submodule is not None:
                        local[alias] = Binding(path=submodule[0], certain=submodule[1])
                    elif module is not None:
                        local[alias] = Binding(path=module[0], member=member, certain=module[1])
                    else:
                        local[alias] = Binding(external=f"{prefix}{dotted}")
                if item.wildcard and module is not None:
                    for index, symbol in enumerate(self.files[module[0]].symbols):
                        if symbol.parent == 0 and symbol.kind != "endpoint":
                            local.setdefault(symbol.name, Binding(path=module[0], symbol=index))
                continue
            resolved = self.resolve_python(path, item.module, 0)
            target = (
                Binding(path=resolved[0], certain=resolved[1])
                if resolved
                else Binding(external=item.module)
            )
            local[item.alias or item.module] = target
            if item.alias is None and "." in item.module:
                head = item.module.split(".", 1)[0]
                head_resolved = self.resolve_python(path, head, 0)
                local.setdefault(
                    head,
                    Binding(path=head_resolved[0]) if head_resolved else Binding(external=head),
                )

    def _js_bindings(self, path: str, analysis: FileAnalysis) -> None:
        local = self.bindings[path]
        for item in analysis.imports:
            target = self.resolve_js(path, item.module)
            external = None if target else _external_package(item.module)
            if item.alias:
                local[item.alias] = Binding(path=target, external=external)
            for member, alias in item.names:
                local[alias] = Binding(path=target, member=member, external=external)

    def _java_bindings(self, path: str, analysis: FileAnalysis) -> None:
        local = self.bindings[path]
        for item in analysis.imports:
            if item.static:
                owner = self.java_types.get(item.module)
                for member, alias in item.names:
                    method = self._member_of_type(owner, member) if owner else None
                    local[alias] = (
                        Binding(path=method.path, symbol=method.symbol)
                        if method
                        else Binding(external=f"{item.module}.{member}")
                    )
            elif item.wildcard:
                for name, ref in self.java_packages.get(item.module, []):
                    if name in analysis.type_names:
                        local.setdefault(name, Binding(path=ref.path, symbol=ref.symbol))
            else:
                imported = self.java_types.get(item.module)
                name = item.module.rsplit(".", 1)[-1]
                local[name] = (
                    Binding(path=imported.path, symbol=imported.symbol)
                    if imported
                    else Binding(external=item.module)
                )
        for name, ref in self.java_packages.get(analysis.package, []):
            if ref.path != path and name in analysis.type_names and name not in local:
                local[name] = Binding(path=ref.path, symbol=ref.symbol)
                self.edge("REFERENCES", Ref(path, 0), ref)

    def resolve(self, binding: Binding, depth: int = 0) -> Ref | None:
        if binding.path is None:
            return None
        if binding.symbol is not None:
            return Ref(binding.path, binding.symbol)
        if binding.member is None:
            return Ref(binding.path, None)
        return self.member_of(binding.path, binding.member, depth)

    def member_of(self, path: str, name: str, depth: int = 0) -> Ref | None:
        analysis = self.files.get(path)
        if analysis is None or depth > 3:
            return None
        if name == "default" and analysis.language in {"javascript", "typescript"}:
            if analysis.default_export is None:
                return Ref(path, None)
            name = analysis.default_export
        index = analysis.top_level(name)
        if index is not None:
            return Ref(path, index)
        binding = self.bindings[path].get(name)
        if binding is not None:
            return self.resolve(binding, depth + 1)
        for item in analysis.imports:  # export * from './x'
            if item.wildcard and analysis.language in {"javascript", "typescript"}:
                target = self.resolve_js(path, item.module)
                if target and (found := self.member_of(target, name, depth + 1)):
                    return found
        return None

    def lookup(self, path: str, name: str) -> tuple[Ref | None, str | None, bool]:
        """Resolve a (possibly dotted) name as written in `path`: (target, external name, certain)."""
        analysis = self.files[path]
        index = analysis.top_level(name)
        if index is not None:
            return Ref(path, index), None, True
        binding = self.bindings[path].get(name)
        if binding is not None:
            return self.resolve(binding), binding.external, binding.certain
        if analysis.language == "java" and name in self.java_types:
            return self.java_types[name], None, True
        if "." in name:
            head, rest = name.split(".", 1)
            target, external, certain = self.lookup(path, head)
            if external is not None:
                return None, f"{external}.{rest}", certain
            if target is not None:
                if target.symbol is None:
                    member = self.member_of(target.path, rest.split(".", 1)[0])
                    return member, None, certain
                if self._is_type(target):
                    return self._member_of_type(target, rest.split(".", 1)[0]), None, certain
        return None, None, True

    def _member_of_type(self, owner: Ref | None, name: str, depth: int = 0) -> Ref | None:
        if owner is None or owner.symbol is None or depth > 3:
            return None
        analysis = self.files[owner.path]
        for index in analysis.children(owner.symbol, name):
            if analysis.symbols[index].kind in _CALLABLE:
                return Ref(owner.path, index)
        for base in (
            analysis.symbols[owner.symbol].bases + analysis.symbols[owner.symbol].implements
        ):
            parent, _, _ = self.lookup(owner.path, strip_generics(base))
            if parent is not None and (found := self._member_of_type(parent, name, depth + 1)):
                return found
        return None

    # Stages ----------------------------------------------------------------------------------------------
    def imports(self) -> None:
        for path, analysis in self.files.items():
            source = Ref(path, 0)
            for item in analysis.imports:
                if analysis.language == "python":
                    module = self.resolve_python(path, item.module, item.level) if (
                        item.module or item.level) else None  # fmt: skip
                    targets = []
                    for _, alias in item.names:
                        binding = self.bindings[path].get(alias)
                        if binding is not None and binding.path is not None:
                            targets.append(
                                (self.resolve(binding) or Ref(binding.path, None), binding.certain)
                            )
                    if not targets and module is not None:
                        targets.append((Ref(module[0], None), module[1]))
                    external = (
                        "." * item.level + item.module if not targets and module is None else None
                    )
                elif analysis.language == "java":
                    targets, external = self._java_import_targets(analysis, item)
                else:
                    resolved = self.resolve_js(path, item.module)
                    targets = []
                    if resolved:
                        for member, _ in item.names:
                            found = self.member_of(resolved, member)
                            if found is not None and found.symbol is not None:
                                targets.append((found, True))
                        targets = targets or [(Ref(resolved, None), True)]
                    external = None if resolved else _external_package(item.module)
                for target, certain in targets:
                    self.edge(
                        "IMPORTS",
                        source,
                        target,
                        provenance=STATIC if certain else INFERRED,
                        confidence=1.0 if certain else 0.7,
                        line=item.line,
                    )
                if external:
                    self.edge("IMPORTS", source, None, external=external, line=item.line)

    def _java_import_targets(
        self, analysis: FileAnalysis, item: ImportDraft
    ) -> tuple[list[tuple[Ref, bool]], str | None]:
        module = item.module
        if item.wildcard:
            refs = [
                (ref, True)
                for name, ref in self.java_packages.get(module, [])
                if name in analysis.type_names
            ]
            return refs, None if refs or module in self.java_packages else f"{module}.*"
        ref = self.java_types.get(module)
        if item.static:
            members = [self._member_of_type(ref, m) for m, _ in item.names] if ref else []
            found = [(m, True) for m in members if m is not None]
            return found or ([(ref, True)] if ref else []), None if ref else module
        return ([(ref, True)] if ref else []), None if ref else module

    def types(self) -> None:
        for path, analysis in self.files.items():
            for index, symbol in enumerate(analysis.symbols):
                if symbol.kind not in _TYPES:
                    continue
                for base in symbol.bases:
                    if base != "object":
                        self._link_type(path, index, base, "EXTENDS", symbol.start_line)
                for interface in symbol.implements:
                    self._link_type(path, index, interface, "IMPLEMENTS", symbol.start_line)

    def _link_type(self, path: str, index: int, name: str, kind: str, line: int) -> None:
        target, external, certain = self.lookup(path, strip_generics(name))
        source = Ref(path, index)
        if target is not None:
            self.edge(kind, source, target, provenance=STATIC if certain else INFERRED,
                      confidence=1.0 if certain else 0.7, line=line)  # fmt: skip
            return
        if external is None:
            candidates = [
                r for r in self.by_name.get(name.rsplit(".", 1)[-1], []) if self._is_type(r)
            ]
            if len(candidates) == 1:
                self.edge(
                    kind, source, candidates[0], provenance=INFERRED, confidence=0.6, line=line
                )
                return
        self.edge(kind, source, None, external=external or name, line=line)

    def _is_type(self, ref: Ref) -> bool:
        symbol = self.symbol(ref)
        return symbol is not None and symbol.kind in _TYPES

    def models(self) -> None:
        """Python ORM models: Django and Flask-SQLAlchemy `Model` subclasses, SQLAlchemy `__tablename__`
        classes, and subclasses of models defined in the repository."""
        bases: dict[tuple[str, int], list[EdgeDraft]] = defaultdict(list)
        for edge in self.edges.values():
            if edge.kind == "EXTENDS" and edge.source_symbol is not None:
                bases[(edge.source_path, edge.source_symbol)].append(edge)
        changed = True
        rounds = 0
        while changed and rounds < 5:
            changed, rounds = False, rounds + 1
            for path, analysis in self.files.items():
                if analysis.language != "python":
                    continue
                for index, symbol in enumerate(analysis.symbols):
                    if symbol.kind != "class":
                        continue
                    framework = None
                    for edge in bases.get((path, index), []):
                        external = edge.target_external or ""
                        if external.startswith("django.db.models") and external.endswith("Model"):
                            framework = "django"
                        elif external.endswith("db.Model") or external.startswith(
                            "flask_sqlalchemy"
                        ):
                            framework = "flask-sqlalchemy"
                        elif edge.target_path is not None and edge.target_symbol is not None:
                            parent = self.files[edge.target_path].symbols[edge.target_symbol]
                            if parent.kind == "model":
                                framework = str(parent.details.get("framework", "inherited"))
                    if framework is None and symbol.details.get("tablename"):
                        framework = "sqlalchemy"
                    if framework is None and any(
                        base in {"models.Model", "db.Model"} for base in symbol.bases
                    ):
                        framework = (
                            "django" if "models.Model" in symbol.bases else "flask-sqlalchemy"
                        )
                    if framework is not None:
                        symbol.kind = "model"
                        symbol.details["framework"] = framework
                        changed = True

    def calls(self) -> None:
        for path, analysis in self.files.items():
            for call in analysis.calls:
                caller = call.caller if call.caller is not None else 0
                targets = self._resolve_call(path, analysis, call, caller)
                if not targets:
                    self.unresolved_calls += 1
                for target, provenance, confidence in targets:
                    self.calls_from[(path, caller)].append((target, provenance, confidence))
                    self.edge("CALLS", Ref(path, caller), target, provenance=provenance,
                              confidence=confidence, line=call.line)  # fmt: skip

    def _enclosing_type(self, analysis: FileAnalysis, index: int | None) -> int | None:
        while index is not None:
            if analysis.symbols[index].kind in _TYPES:
                return index
            index = analysis.symbols[index].parent
        return None

    def _by_name(self, name: str, kinds: set[str]) -> list[tuple[Ref, str, float]]:
        if name in _COMMON_NAMES or name.startswith("__"):
            return []
        candidates = [
            r for r in self.by_name.get(name, []) if (s := self.symbol(r)) and s.kind in kinds
        ]
        production = [r for r in candidates if not self.files[r.path].is_test_file]
        candidates = production or candidates
        if not 1 <= len(candidates) <= 3:
            return []
        return [(r, INFERRED, 0.6 / len(candidates)) for r in candidates]

    def _resolve_call(
        self, path: str, analysis: FileAnalysis, call: CallDraft, caller: int
    ) -> list[tuple[Ref, str, float]]:
        language = analysis.language
        if call.receiver is None:
            scope: int | None = caller
            while scope is not None:
                symbol = analysis.symbols[scope]
                kinds = {"function", "class", "model"}
                if language == "java":
                    # Simple Java calls are methods of an enclosing type; `new X()` names a type.
                    kinds = _TYPES if call.constructor else {"method", "test"}
                    if not call.constructor and symbol.kind not in _TYPES:
                        kinds = set()
                elif symbol.kind in _TYPES:
                    kinds = set()  # Python and JavaScript class bodies are not enclosing scopes
                local = [
                    i
                    for i in analysis.children(scope, call.name)
                    if analysis.symbols[i].kind in kinds
                ]
                if len(local) == 1:
                    return [(Ref(path, local[0]), STATIC, 1.0)]
                if local:  # overloads: the parameter types decide, which is not modeled
                    return [(Ref(path, i), INFERRED, 0.5) for i in local]
                scope = symbol.parent
            target, external, certain = self.lookup(path, call.name)
            if target is not None:
                if target.symbol is None:
                    return [(Ref(target.path, 0), INFERRED, 0.7)]
                return [(target, STATIC if certain else INFERRED, 1.0 if certain else 0.7)]
            if external is not None or call.name in _BUILTINS.get(language, frozenset()):
                return []
            if language == "java" and not call.constructor:
                return []
            return self._by_name(call.name, {"function", "class", "model"})
        receiver = call.receiver
        if receiver in {"self", "this", "cls"}:
            owner = self._enclosing_type(analysis, caller)
            if owner is not None and (found := self._member_of_type(Ref(path, owner), call.name)):
                return [(found, STATIC, 1.0)]
            return self._by_name(call.name, {"method"})
        if receiver == "super" or receiver.startswith("super("):
            owner = self._enclosing_type(analysis, caller)
            if owner is not None:
                for base in analysis.symbols[owner].bases:
                    parent, _, _ = self.lookup(path, strip_generics(base))
                    if parent is not None and (found := self._member_of_type(parent, call.name)):
                        return [(found, STATIC, 1.0)]
            return []
        target, external, certain = self.lookup(path, receiver)
        if target is not None:
            if target.symbol is None:
                member = self.member_of(target.path, call.name)
                return (
                    [(member, STATIC if certain else INFERRED, 1.0 if certain else 0.7)]
                    if member
                    else []
                )
            if self._is_type(target):
                found = self._member_of_type(target, call.name)
                return [(found, STATIC, 1.0)] if found else []
            return []
        if external is not None:
            return []
        if call.receiver_type:
            owner_ref, owner_external, _ = self.lookup(path, call.receiver_type)
            if owner_ref is not None and self._is_type(owner_ref):
                found = self._member_of_type(owner_ref, call.name)
                if found is not None:
                    if call.receiver_type_declared:
                        return [(found, STATIC, 1.0)]
                    return [(found, INFERRED, 0.85)]
            if owner_external is not None:
                return []
        return self._by_name(call.name, {"method"})

    def references(self) -> None:
        for path, analysis in self.files.items():
            for reference in analysis.references:
                source = Ref(path, reference.source)
                target, external, certain = self.lookup(path, reference.target)
                if target is not None:
                    self.edge("REFERENCES", source, target, provenance=STATIC if certain else INFERRED,
                              confidence=1.0 if certain else 0.7, line=reference.line)  # fmt: skip
                    continue
                candidates = [r for r in self.by_name.get(reference.target, []) if self._is_type(r)]
                if len(candidates) == 1:
                    self.edge("REFERENCES", source, candidates[0], provenance=INFERRED,
                              confidence=0.8, line=reference.line)  # fmt: skip
                elif external is not None:
                    self.edge("REFERENCES", source, None, external=external, line=reference.line)

    # Endpoints -----------------------------------------------------------------------------------------
    def routes(self) -> None:
        includers: dict[str, list[tuple[str, str]]] = defaultdict(list)
        router_prefixes: dict[tuple[str, str], list[str]] = defaultdict(list)
        for path, analysis in self.files.items():
            for include in analysis.includes:
                if include.router:
                    router_prefixes[(path, include.router)].append(include.prefix)
                elif include.module:
                    target = self.resolve_python(path, include.module, 0)
                    if target is not None:
                        includers[target[0]].append((path, include.prefix))

        def prefixes(path: str, depth: int = 0) -> list[str]:
            if depth > 5 or path not in includers:
                return [""]
            found = {p + q for source, q in includers[path] for p in prefixes(source, depth + 1)}
            return sorted(found)[:5]

        for path, analysis in self.files.items():
            for route in list(analysis.routes):
                if route.framework == "django":
                    for prefix in prefixes(path):
                        self._django_route(path, analysis, route, prefix)
                elif route.viewset:
                    for prefix in prefixes(path):
                        for router_prefix in router_prefixes.get((path, route.router or ""), [""]):
                            self._viewset(path, analysis, route, prefix + router_prefix)
                else:
                    handler = (
                        Ref(path, route.handler_symbol)
                        if route.handler_symbol is not None
                        else None
                    )
                    certain = True
                    if handler is None and route.handler:
                        handler, _, certain = self.lookup(path, route.handler)
                    for method in route.methods:
                        self._endpoint(path, analysis, route, method, route.route, handler, certain)

    def _endpoint(
        self,
        path: str,
        analysis: FileAnalysis,
        route: RouteDraft,
        method: str,
        full_route: str,
        handler: Ref | None,
        certain: bool = True,
    ) -> None:
        name = f"{method} {full_route}"[:300]
        index = next(
            (i for i, s in enumerate(analysis.symbols) if s.kind == "endpoint" and s.name == name),
            None,
        )
        if index is None:
            target = self.symbol(handler) if handler is not None else None
            handler_name = target.qualified_name if target is not None else None
            index = analysis.add(
                SymbolDraft(
                    "endpoint",
                    name,
                    name,
                    route.line,
                    route.line,
                    signature=name,
                    parent=0,
                    details={
                        "method": method,
                        "route": full_route,
                        "framework": route.framework,
                        "handler": handler_name or route.handler,
                    },
                )
            )
            self.endpoints.append((path, index, method, route_pattern(full_route)))
        if handler is not None:
            self.edge("EXPOSES", Ref(path, index), handler, provenance=STATIC if certain else INFERRED,
                      confidence=1.0 if certain else 0.7, line=route.line)  # fmt: skip

    def _django_route(
        self, path: str, analysis: FileAnalysis, route: RouteDraft, prefix: str
    ) -> None:
        full = _django_route(prefix, route.route)
        handler, _, certain = self.lookup(path, route.handler or "")
        symbol = self.symbol(handler) if handler else None
        if handler is not None and symbol is not None and symbol.kind in _TYPES:
            target_file = self.files[handler.path]
            methods = [i for i in target_file.children(handler.symbol or 0)
                       if target_file.symbols[i].name in HTTP_METHODS]  # fmt: skip
            for method_index in methods:
                method = target_file.symbols[method_index].name.upper()
                self._endpoint(
                    path, analysis, route, method, full, Ref(handler.path, method_index), certain
                )
            if methods:
                return
        methods_list = ["ANY"]
        if symbol is not None and symbol.details.get("api_view"):
            methods_list = list(symbol.details["api_view"])
        for method in methods_list:
            self._endpoint(path, analysis, route, method, full, handler, certain)

    def _viewset(self, path: str, analysis: FileAnalysis, route: RouteDraft, prefix: str) -> None:
        base = _django_route(prefix, route.route.strip("^$/") + "/")
        handler, _, certain = self.lookup(path, route.handler or "")
        cls = self.symbol(handler) if handler else None
        if handler is None or cls is None or cls.kind not in _TYPES:
            self._endpoint(path, analysis, route, "ANY", base, None)
            return
        target_file = self.files[handler.path]
        methods = {
            target_file.symbols[i].name: i for i in target_file.children(handler.symbol or 0)
        }
        actions = {name for name in _STANDARD_ACTIONS if name in methods}
        for base_name in cls.bases:
            actions.update(_VIEWSET_ACTIONS.get(base_name.rsplit(".", 1)[-1], ()))
        for action in sorted(actions, key=list(_STANDARD_ACTIONS).index):
            method, detail = _STANDARD_ACTIONS[action]
            target = Ref(handler.path, methods[action]) if action in methods else handler
            self._endpoint(
                path, analysis, route, method, base + ("{pk}/" if detail else ""), target, certain
            )
        for name, index in methods.items():
            extra = target_file.symbols[index].details.get("action")
            if not extra:
                continue
            url = f"{base}{'{pk}/' if extra['detail'] else ''}{extra.get('url_path') or name}/"
            for method in extra["methods"]:
                self._endpoint(
                    path, analysis, route, method, url, Ref(handler.path, index), certain
                )

    # Tests ---------------------------------------------------------------------------------------------
    def tests(self) -> None:
        for path, analysis in self.files.items():
            descendants: dict[int, set[int]] = defaultdict(set)
            for index, symbol in enumerate(analysis.symbols):
                parent = symbol.parent
                while parent is not None:
                    descendants[parent].add(index)
                    parent = analysis.symbols[parent].parent
            for index, symbol in enumerate(analysis.symbols):
                if symbol.kind != "test" or symbol.details.get("suite"):
                    continue
                scope = {index} | descendants[index]
                source = Ref(path, index)
                for member in scope:
                    for target, provenance, confidence in self.calls_from.get((path, member), []):
                        target_symbol = self.symbol(target)
                        if self.files[target.path].is_test_file or (
                            target_symbol is not None and target_symbol.kind == "test"
                        ):
                            continue
                        self.edge("TESTS", source, target, provenance=INFERRED,
                                  confidence=0.8 if provenance == STATIC else confidence * 0.8,
                                  line=symbol.start_line)  # fmt: skip
                for call in analysis.calls:
                    if (call.caller in scope and call.name in HTTP_METHODS and call.first_argument
                            and call.first_argument.startswith("/")):  # fmt: skip
                        self._tests_route(source, call)
            if analysis.is_test_file:
                self._test_file(path, analysis)

    def _tests_route(self, source: Ref, call: CallDraft) -> None:
        url = (call.first_argument or "").split("?", 1)[0].strip("/")
        for path, index, method, pattern in self.endpoints:
            if method in {"ANY", call.name.upper()} and pattern.fullmatch(url):
                self.edge("TESTS", source, Ref(path, index), provenance=INFERRED, confidence=0.7,
                          line=call.line)  # fmt: skip

    def _test_file(self, path: str, analysis: FileAnalysis) -> None:
        source = Ref(path, 0)
        imported = {
            edge.target_path
            for edge in self.edges.values()
            if edge.kind == "IMPORTS" and edge.source_path == path and edge.target_path
        }
        for target in imported:
            target_analysis = self.files.get(target)
            if target_analysis is not None and not target_analysis.is_test_file:
                self.edge("TESTS", source, Ref(target, 0), provenance=INFERRED, confidence=0.6)
        stem = _stem(path)
        subject = re.sub(r"^test_|_test$|(Test|Tests|IT)$|[._-](test|spec)$", "", stem)
        if subject and subject != stem:
            matches = [
                p for p, a in self.files.items() if not a.is_test_file and _stem(p) == subject
            ]
            if len(matches) == 1:
                self.edge("TESTS", source, Ref(matches[0], 0), provenance=INFERRED, confidence=0.5)

    def structure(self) -> None:
        for path, analysis in self.files.items():
            for index, symbol in enumerate(analysis.symbols):
                if symbol.parent is not None:
                    self.edge(
                        "CONTAINS",
                        Ref(path, symbol.parent),
                        Ref(path, index),
                        line=symbol.start_line,
                    )
        for manifest, dependencies in self.manifests.items():
            for dependency in dependencies:
                self.edge(
                    "DEPENDS_ON",
                    Ref(manifest, None),
                    None,
                    external=f"{dependency.ecosystem}:{dependency.name}",
                    line=dependency.line,
                )

    def build(self) -> GraphResult:
        self.build_bindings()
        self.imports()
        self.types()
        self.models()
        self.calls()
        self.references()
        self.routes()
        self.tests()
        self.structure()
        symbols = [s for a in self.files.values() for s in a.symbols]
        return GraphResult(
            edges=list(self.edges.values()),
            unresolved_calls=self.unresolved_calls,
            endpoints=sum(1 for s in symbols if s.kind == "endpoint"),
            models=sum(1 for s in symbols if s.kind == "model"),
            tests=sum(1 for s in symbols if s.kind == "test" and not s.details.get("suite")),
        )


def build_graph(
    analyses: dict[str, FileAnalysis],
    all_paths: set[str],
    manifests: dict[str, list[DependencyDraft]],
) -> GraphResult:
    return GraphBuilder(analyses, all_paths, manifests).build()
