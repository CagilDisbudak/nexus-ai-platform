"""Code intelligence (CODE-001 to CODE-005, ADR-0031): repository snapshots, Tree-sitter analysis, a code
graph in PostgreSQL, and tenant-scoped semantic code search.

Pipeline: a repository version is fetched (Git over HTTPS, an uploaded archive, or a bundled sample),
normalized into a snapshot (stored as a tar.gz in object storage and deduplicated by content hash), parsed
with Tree-sitter (Python, JavaScript, TypeScript including TSX, Java), turned into files, symbols, edges,
and dependencies, embedded for search, and marked ready. Every edge records its provenance:

- ``static``: read directly from the syntax tree (an import statement, a class's declared base, a call whose
  target resolves to exactly one definition in the same module, the enclosing class, or an explicitly
  imported module, a decorator or route registration). Confidence 1.0.
- ``inferred``: a heuristic (a call matched to definitions by name only, a receiver type guessed from an
  assignment or annotation, tests linked to code by naming conventions or imports). Confidence below 1.0.

Static analysis has limits, which the API reports with every summary (see ``LIMITATIONS``).
"""

from __future__ import annotations

LIMITATIONS: tuple[str, ...] = (
    "Analysis is static: code executed dynamically (reflection, getattr/setattr, eval, dynamic imports with "
    "computed names, dependency injection containers, monkey patching) is not seen.",
    "Calls through objects whose type is not declared in the source are matched by method name only and are "
    "marked inferred with a confidence below 1.0; they can be wrong or incomplete.",
    "Calls resolved to a method of the enclosing class (self/this) do not account for overrides in "
    "subclasses (dynamic dispatch); calls into third-party packages are not followed.",
    "Python module resolution assumes the repository root or a parent directory of the package is on the "
    "import path; namespace packages and path manipulation (sys.path) are not modeled.",
    "JavaScript/TypeScript resolution follows relative imports to files in the repository (with index files "
    "and common extensions); path aliases (tsconfig paths, webpack aliases) and package exports are not "
    "resolved and appear as external imports.",
    "Java resolution uses package declarations, imports, and same-package type names; overloads are not "
    "distinguished by parameter types.",
    "Endpoints are detected for Django (path/re_path, include, DRF routers and @action), Flask, FastAPI, "
    "Express, and Spring MVC annotations; routes built at runtime or registered by other frameworks are not, "
    "and mount prefixes applied in another file (Express app.use, FastAPI include_router) are not added.",
    "Database models are detected for Django, SQLAlchemy (declarative classes), and JPA @Entity (plus "
    "TypeORM @Entity); other ORMs are not.",
    "Tests are linked to the code they exercise heuristically (calls, imports, naming conventions, test "
    "client routes); these TESTS edges are always inferred.",
    "Dead-code candidates are symbols without static references; code used only dynamically, by "
    "frameworks, or by external consumers appears as a candidate, so review each candidate.",
    "Files larger than the per-file limit, binary files, vendored dependencies (node_modules, vendor), "
    "build output, and likely secret files (.env, private keys) are excluded from snapshots and analysis.",
    "Files with syntax errors are analyzed as far as Tree-sitter could parse them and are reported as "
    "partial.",
)
