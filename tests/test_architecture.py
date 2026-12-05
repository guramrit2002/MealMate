"""core/ must not depend on adapters or channel/LLM SDKs (except the composition roots)."""

import ast
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent / "core"
FORBIDDEN = ("adapters", "telegram", "groq", "openai", "httpx", "requests")
COMPOSITION_ROOTS = ("container.py", "management")


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


def test_core_does_not_import_adapters_or_sdks() -> None:
    offenders = []
    for path in CORE.rglob("*.py"):
        rel = path.relative_to(CORE)
        if rel.parts[0] in COMPOSITION_ROOTS or "migrations" in rel.parts:
            continue
        for name in _imports(path):
            if name.split(".")[0] in FORBIDDEN:
                offenders.append(f"{rel}: {name}")
    assert offenders == []
