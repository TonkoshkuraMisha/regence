"""
Rule 6 of CLAUDE.md (descriptions; task 43.17): every server module has a docstring and every client source file starts
with a comment - what it does, by which rules, where its data comes from. Their accuracy is reviewed; their presence is
checked here, so a new file without one fails.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_every_server_module_has_a_docstring():
    missing = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        if source.strip() and ast.get_docstring(ast.parse(source)) is None:
            missing.append(path.relative_to(ROOT).as_posix())
    assert not missing, f"modules without a docstring: {missing}"


def test_every_client_source_file_starts_with_a_comment():
    missing = []
    for path in sorted((ROOT / "frontend" / "src").rglob("*.ts*")):
        relative = path.relative_to(ROOT).as_posix()
        if "__tests__" in relative or relative.endswith(".d.ts") or path.suffix not in (".ts", ".tsx"):
            continue
        head = path.read_text(encoding="utf-8").lstrip()
        if not head.startswith(("//", "/*")):
            missing.append(relative)
    assert not missing, f"client files without a header comment: {missing}"
