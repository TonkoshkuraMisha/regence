#!/usr/bin/env python3
# --- FILE: make_snapshot.py ---
"""
A text snapshot of the project for a model to read.

Run from the project root:
    python make_snapshot.py                          # ONE file with the core of the project (the default):
                                                     # _project_snapshot/regence_core_for_review.txt, at most
                                                     # MAX_CORE_LINES (17.5k, owner decision 05.12.2026)
    python make_snapshot.py --status                 # project status summary only, no snapshot
    python make_snapshot.py --parts                  # the whole repository in 80 KiB parts (hundreds of files with
                                                     # the tests - only when every file is needed)
    python make_snapshot.py --parts --no-tests       # the same without the tests
    python make_snapshot.py --parts --scope backend  # backend only (ToDo, migrations, src, scripts)

Every run first clears the files an earlier run wrote into the output folder (the core file, the parts, README.txt,
STATUS.md, unreadable_files.txt), so the folder holds exactly what this run produced - a core run no longer sits next to
hundreds of parts from an older one.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_MAX_KB = 80
OUTPUT_DIR_NAME = "_project_snapshot"
MAX_DATA_JSON_BYTES = 15 * 1024  # Collapse large JSON files (> 15 KB)
SAFE_CONTEXT_TOKENS = 260_000  # Safe token threshold for one chat window without evicting earlier parts

EXCLUDED_DIRS = {
    ".git", ".hg", ".svn",
    ".idea", ".vscode",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".tox", ".nox",
    ".venv", "venv", "env",
    "node_modules", "bower_components",
    "dist", "build", "target", "coverage", "htmlcov",
    ".next", ".nuxt", ".cache",
    "site-packages", "vendor",
    "bin", "downloaded_pgns", "data",
    "playwright-report", "test-results", "blob-report",
    OUTPUT_DIR_NAME,
}

EXCLUDED_FILES = {
    "package-lock.json", "npm-shrinkwrap.json",
    "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "bun.lock",
    ".env", ".env.local", ".env.development", ".env.production",
    ".env.test", ".env.staging",
    "id_rsa", "id_ed25519", "known_hosts",
    "unreadable_files.txt",
    "style_bonus_golden.json",
    # The translation catalog: en.ts is the source with every key and text, uk.ts repeats its structure
    # (--all-i18n includes it).
    "uk.ts",
}

EXCLUDED_SUFFIXES = {
    ".pyc", ".pyo", ".pyd", ".so", ".dll", ".exe", ".bin",
    ".db", ".sqlite", ".sqlite3",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg",
    ".pdf", ".zip", ".7z", ".rar", ".tar", ".gz",
    ".mp3", ".mp4", ".mov", ".avi", ".wav",
    ".ttf", ".otf", ".woff", ".woff2",
    ".class", ".jar", ".war", ".pgn",
}

TEXT_SUFFIXES = {
    ".py", ".pyi",
    ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs",
    ".html", ".htm", ".css", ".scss", ".sass", ".less",
    ".json", ".jsonc", ".yaml", ".yml", ".toml", ".ini", ".cfg",
    ".md", ".rst", ".txt",
    ".sql", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
    ".Mako", ".mako",
}

TEXT_FILENAMES = {
    "Dockerfile", "Makefile", "Procfile", "Justfile",
    ".gitignore", ".dockerignore", ".editorconfig",
    ".prettierrc", ".eslintrc", ".npmrc", "README",
}

SECRET_PATH_PARTS = {
    "secrets", "secret", "credentials", "private",
}

PRIORITY_FILES = [
    "ToDo.md",
    "pyproject.toml",
    "uv.lock",
    "pyproject.toml",
    "pytest.ini",
    "alembic.ini",
    "Dockerfile",
    "docker-compose.yml",
    "docker-compose.prod.yml",
    ".github/workflows/ci.yml",
    "frontend/package.json",
    "frontend/vite.config.ts",
    "frontend/tsconfig.json",
]


def is_test_file(relative_posix: str) -> bool:
    """Tells whether a file belongs to the tests (backend, frontend, e2e)."""
    lower = relative_posix.lower()
    parts = lower.split("/")
    filename = parts[-1]
    if lower.startswith("tests/") or lower.startswith("frontend/e2e/"):
        return True
    if "__tests__" in parts or "test" in parts:
        return True
    return filename.startswith("test_") or ".test." in filename or ".spec." in filename or ".e2e." in filename


def is_text_candidate(
        path: Path,
        relative: str,
        *,
        no_tests: bool = False,
        include_all_i18n: bool = False,
        scope: str = "all",
) -> bool:
    name = path.name
    name_lower = name.lower()
    suffix = path.suffix.lower()
    rel_posix = relative.replace("\\", "/")
    rel_lower = rel_posix.lower()
    rel_parts = {part.lower() for part in Path(rel_posix).parts}

    if name in EXCLUDED_FILES and not (include_all_i18n and name == "uk.ts"):
        return False
    if "snapshot" in name_lower and suffix == ".txt":
        return False
    if name_lower.endswith("_generated_book.json"):
        return False
    if suffix in EXCLUDED_SUFFIXES:
        return False
    if rel_parts & SECRET_PATH_PARTS:
        return False
    if re.search(r"(^|/)\.env(?:\.|$)", rel_posix, re.I):
        return False

    if (no_tests or scope == "code") and is_test_file(rel_posix):
        return False

    if scope == "backend" and rel_lower.startswith("frontend/"):
        return False
    if scope == "frontend" and rel_lower.startswith(("src/", "tests/", "migrations/", "scripts/")):
        return False

    if suffix in TEXT_SUFFIXES or name in TEXT_FILENAMES:
        return True

    if not suffix:
        try:
            sample = path.read_bytes()[:4096]
        except OSError:
            return False
        return b"\x00" not in sample

    return False


def get_group_priority(relative_posix: str) -> tuple[int, str]:
    """
    Orders the files so that ALL working code goes into the first parts
    and the tests into the very end:
    0..N - priority manifests (ToDo.md, pyproject.toml, etc.)
    100  - DB migrations (migrations/)
    200  - backend source code (src/)
    300  - frontend source code without tests (frontend/src/)
    400  - scripts and documentation (scripts/, docs/, *.md)
    500  - backend tests (tests/)
    600  - frontend tests and E2E (frontend/**/__tests__, *.test.*, frontend/e2e/)
    """
    lower = relative_posix.lower()
    for idx, prio_name in enumerate(PRIORITY_FILES):
        if lower == prio_name.lower():
            return (idx, lower)

    if is_test_file(relative_posix):
        if lower.startswith("tests/"):
            return (500, lower)
        return (600, lower)

    if lower.startswith("migrations/"):
        return (100, lower)
    if lower.startswith("src/"):
        return (200, lower)
    if lower.startswith("frontend/"):
        return (300, lower)
    if lower.startswith(("scripts/", "docs/")):
        return (400, lower)
    return (450, lower)


def collect_files(
        root: Path,
        *,
        no_tests: bool = False,
        include_all_i18n: bool = False,
        scope: str = "all",
) -> list[Path]:
    files: list[Path] = []

    for current, dirs, filenames in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        dirs[:] = sorted(
            d for d in dirs
            if d not in EXCLUDED_DIRS
            and not (current_path / d).is_symlink()
        )

        for filename in filenames:
            path = current_path / filename
            if path.is_symlink() or not path.is_file():
                continue

            relative = path.relative_to(root).as_posix()
            if is_text_candidate(
                    path,
                    relative,
                    no_tests=no_tests,
                    include_all_i18n=include_all_i18n,
                    scope=scope,
            ):
                files.append(path)

    return sorted(files, key=lambda p: get_group_priority(p.relative_to(root).as_posix()))


def decode_file(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", errors="replace")


def _truncate_json_value(value: Any, max_items: int = 3, depth: int = 0) -> Any:
    """Recursively collapses long lists and dicts inside large JSON files."""
    if depth > 4:
        return "..."
    if isinstance(value, dict):
        items = list(value.items())
        result = {k: _truncate_json_value(v, max_items=max_items, depth=depth + 1) for k, v in items[:max_items]}
        if len(items) > max_items:
            result[f"... (+{len(items) - max_items} keys)"] = "..."
        return result
    if isinstance(value, list):
        if len(value) <= max_items:
            return [_truncate_json_value(v, max_items=max_items, depth=depth + 1) for v in value]
        head = [_truncate_json_value(v, max_items=max_items, depth=depth + 1) for v in value[:max_items]]
        head.append(f"... (+{len(value) - max_items} items)")
        return head
    return value


def maybe_summarize_large_json(path: Path, relative: str, content: str, full_json: bool) -> str:
    """
    If this is a large JSON file (> 15 KB), collapses its structure (including nested lists)
    to the first 3 elements at every level so that data does not clog the context.
    """
    if full_json or path.suffix.lower() != ".json":
        return content

    raw_size = len(content.encode("utf-8"))
    if raw_size <= MAX_DATA_JSON_BYTES:
        return content

    try:
        parsed = json.loads(content)
        summarized = _truncate_json_value(parsed, max_items=3)
        sample_str = json.dumps(summarized, ensure_ascii=False, indent=2)
        return (
            f"// [AUTO-SUMMARY: Large JSON file ({raw_size // 1024} KiB). "
            f"Only the first 3 elements of each level are shown. Run with --full-json for the full output]\n"
            f"{sample_str}"
        )
    except Exception:
        return content


def make_file_blocks(
        root: Path,
        files: list[Path],
        full_json: bool = False,
) -> tuple[list[tuple[str, str]], list[str]]:
    blocks: list[tuple[str, str]] = []
    unreadable: list[str] = []

    for path in files:
        relative = path.relative_to(root).as_posix()
        try:
            content = decode_file(path)
        except OSError as exc:
            unreadable.append(f"{relative}: {exc}")
            continue

        content = content.replace("\r\n", "\n").replace("\r", "\n")
        content = maybe_summarize_large_json(path, relative, content, full_json)

        sep = "=" * 88
        block = (
            f"\n{sep}\n"
            f"FILE: {relative}\n"
            f"{sep}\n"
            f"{content.rstrip()}\n"
        )
        blocks.append((relative, block))

    return blocks, unreadable


def split_oversized_block(relative: str, block: str, max_bytes: int) -> list[tuple[str, str]]:
    """Splits one very large file at line boundaries if it alone exceeds the part limit."""
    if len(block.encode("utf-8")) <= max_bytes:
        return [(relative, block)]

    pieces: list[tuple[str, str]] = []
    remaining = block
    part_idx = 1

    while remaining:
        low, high = 1, len(remaining)
        best = 1

        while low <= high:
            middle = (low + high) // 2
            size = len(remaining[:middle].encode("utf-8"))
            if size <= max_bytes:
                best = middle
                low = middle + 1
            else:
                high = middle - 1

        if best < len(remaining):
            newline = remaining.rfind("\n", 0, best)
            if newline > best // 2:
                best = newline + 1

        chunk_text = remaining[:best]
        label = f"{relative} (chunk {part_idx})"
        pieces.append((label, chunk_text))
        remaining = remaining[best:]
        part_idx += 1

    return pieces


def pack_parts(
        blocks: list[tuple[str, str]],
        max_bytes: int,
) -> list[tuple[list[str], str]]:
    """Packs file blocks into parts so that each part is strictly <= max_bytes."""
    chunks: list[tuple[str, str]] = []
    for relative, block in blocks:
        chunks.extend(split_oversized_block(relative, block, max_bytes))

    parts: list[tuple[list[str], str]] = []
    current_files: list[str] = []
    current_texts: list[str] = []
    current_size = 0

    for label, chunk in chunks:
        chunk_size = len(chunk.encode("utf-8"))
        if current_texts and current_size + chunk_size > max_bytes:
            parts.append((current_files, "".join(current_texts)))
            current_files = []
            current_texts = []
            current_size = 0

        current_files.append(label)
        current_texts.append(chunk)
        current_size += chunk_size

    if current_texts:
        parts.append((current_files, "".join(current_texts)))

    return parts or [([], "[No suitable text files found]\n")]


# --- The core file for an external review (--core) --------------------------------------------------
# One file that a model can analyse without losing detail (about 14k lines, ~180k tokens): the rules and architecture,
# the full code of the live-game core, infrastructure and the client side of a live game. A new core module is added
# to its section here; everything else stays reachable through the map of source files at the top of the file.
CORE_FILE_NAME = "regence_core_for_review.txt"
CORE_SECTIONS: list[tuple[str, list[str]]] = [
    ("1. Rules and architecture", [
        "CLAUDE.md", "docs/STANDARD.md", "docs/ARCHITECTURE.md",
    ]),
    ("2. Domain models", [
        "src/models/game_outcome.py", "src/models/game.py", "src/models/user.py", "src/models/active_game.py",
        "src/models/rating_history.py", "src/models/arena.py",
    ]),
    ("3. Configuration, errors, security", [
        "src/core/config.py", "src/core/errors.py", "src/core/security.py", "src/core/feature_flags.py", "src/main.py",
    ]),
    ("4. API layer: WebSocket, auth, limits, fair play", [
        "src/api/websockets.py", "src/api/ws_protocol.py", "src/api/deps.py", "src/api/auth.py",
        "src/api/rate_limit.py", "src/api/fair_play.py",
    ]),
    ("5. Game core services", [
        "src/services/game_engine.py", "src/services/game_state.py", "src/services/matchmaker.py",
        "src/services/connection_manager.py", "src/services/drain.py", "src/services/rating.py",
        "src/services/rating_ledger.py", "src/services/anticheat.py", "src/services/odds.py", "src/services/arena.py",
        "src/services/engine_pool.py", "src/services/auth_sessions.py", "src/services/account.py",
        "src/services/kid_mode.py",
    ]),
    ("6. Infrastructure and CI", [
        "Dockerfile", "docker-compose.prod.yml", "frontend/nginx_locations.inc", "scripts/backup/pg_backup.sh",
        ".github/workflows/ci.yml", ".github/workflows/security.yml", ".github/workflows/nightly.yml",
    ]),
    ("7. Client: the live game", [
        "frontend/src/services/http.ts", "frontend/src/services/gameSocket.ts", "frontend/src/services/wsProtocol.ts",
        "frontend/src/components/chessboard/hooks/useGameSocket.ts",
        "frontend/src/components/chessboard/hooks/useClock.ts",
        "frontend/src/components/chessboard/hooks/usePremoves.ts",
    ]),
]
# The width of the rows of the file map.
CORE_MAP_WIDTH = 118
# The core file's line limit: a deep review in one model window (about 15k lines, the owner's note of 02.12.2026; 17k on
# 03.12 and 17.5k by the owner's decision of 05.12.2026 as the live-game core grew). Above it the run warns.
MAX_CORE_LINES = 17_500
# The files a run writes into the output folder, cleared before every run.
SNAPSHOT_OUTPUTS = ("snapshot_[0-9][0-9][0-9].txt", "README.txt", "STATUS.md", "unreadable_files.txt")


def _git_lines(root: Path, *args: str) -> list[str]:
    """Output lines of a git command in the project, or [] outside a git checkout."""
    import subprocess

    try:
        result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", check=True)
    except (OSError, subprocess.CalledProcessError):
        return []
    return result.stdout.splitlines()


def build_core(root: Path, output: Path) -> Path:
    """
    Writes the core file: a header (what the project is, what is in and out, what to review), the contents, a map of
    every source file of the server, the client and the migrations (tests and lesson content left out), then the
    files of CORE_SECTIONS in full between "=== FILE: path ===" separators. A listed file that does not exist (yet) is
    skipped. The working tree is read as it is - run it on an up-to-date dev.
    """
    present = [(title, [f for f in files if (root / f).is_file()]) for title, files in CORE_SECTIONS]
    contents = {f: decode_file(root / f).replace("\r\n", "\n") for _, files in present for f in files}
    commit = " ".join(_git_lines(root, "log", "-1", "--format=%h %cs %s"))[:100] or "unknown"
    tracked = _git_lines(root, "ls-files") or [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()]
    sources = [p for p in tracked if p.startswith(("src/", "frontend/src/", "migrations/versions/"))
               and "__tests__" not in p and ".test." not in p and "/content/" not in p]
    by_dir: dict[str, list[str]] = {}
    for p in sources:
        folder, _, name = p.rpartition("/")
        by_dir.setdefault(folder, []).append(name)
    code_lines = sum(len(contents[f].splitlines()) for f in contents)

    out: list[str] = [
        "REGENCE - CORE SNAPSHOT FOR AN EXTERNAL REVIEW",
        "=" * 78,
        f"Source: {commit}",
        "Regence (regence.club) is an online chess club in the browser: live games between people with clocks and",
        "ratings, historical bots, arenas and tournaments, puzzles, a school.",
        "Stack: Python 3.14, FastAPI, SQLAlchemy 2 (asyncpg), PostgreSQL 16, Redis 7 (game state, WATCH/MULTI),",
        "Celery, python-chess, Stockfish; React 19 + TypeScript, Vite, Tailwind v4; Docker Compose; GitHub Actions.",
        "",
        f"WHAT IS IN THIS FILE ({code_lines} lines of the project's files): the rules the project holds itself to, the",
        "architecture, and the full code of the live-game core - protocol, moves, clocks, results, rating, matchmaking,",
        "fair play, accounts and child safety - plus infrastructure, CI and the client side of a live game. NOT",
        "included: bots, mentor, puzzles, school, library, social features, UI pages (the board component only",
        "renders; its game logic is in the hooks included here), translations, lesson content, tests, migrations.",
        "Their file names are in the map below; ask for any file by its path.",
        "",
        "SUGGESTED REVIEW FOCUS: correctness and races of the live game (moves, clocks, game end, rating applied once),",
        "security (auth, WebSocket, rate limits, personal data), operability (deploy, backups, health), and gaps",
        "against docs/STANDARD.md, the standard the project follows (section 1 of this file).",
        "",
        "CONTENTS",
    ]
    for title, files in present:
        out.append(f"  {title}")
        out += [f"      {f}  ({len(contents[f].splitlines())} lines)" for f in files]
    out += ["", "MAP OF SOURCE FILES (server, client, migrations; tests and lesson content left out)"]
    for folder in sorted(by_dir):
        out.append(f"  {folder}/")
        row = "      "
        for name in sorted(by_dir[folder]):
            if len(row) + len(name) + 2 > CORE_MAP_WIDTH:
                out.append(row.rstrip())
                row = "      "
            row += name + "  "
        out.append(row.rstrip())
    out.append("")
    for title, files in present:
        out += ["#" * 78, f"# {title}", "#" * 78, ""]
        for f in files:
            out += [f"=== FILE: {f} ===", contents[f].rstrip("\n"), f"=== END FILE: {f} ===", ""]

    output.mkdir(parents=True, exist_ok=True)
    target = output / CORE_FILE_NAME
    target.write_text("\n".join(out) + "\n", encoding="utf-8")
    return target


def clear_outputs(output: Path) -> int:
    """Removes the files an earlier run wrote into the output folder (SNAPSHOT_OUTPUTS and the core file); returns how
    many. Nothing else in the folder is touched."""
    removed = 0
    for pattern in (*SNAPSHOT_OUTPUTS, CORE_FILE_NAME):
        for old in output.glob(pattern):
            old.unlink()
            removed += 1
    return removed


def main() -> int:
    parser = argparse.ArgumentParser(
        description="A project snapshot for a model: by default one file with the core (--parts - the whole repository)."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Project root (current folder by default).",
    )
    parser.add_argument(
        "--max-kb",
        type=float,
        default=DEFAULT_MAX_KB,
        help=f"Maximum size of one part in KiB (default {DEFAULT_MAX_KB} KiB).",
    )
    parser.add_argument(
        "--max-mb",
        type=float,
        default=None,
        help="Alternative limit in MiB (overrides --max-kb if given).",
    )
    parser.add_argument(
        "--no-tests",
        action="store_true",
        help="Exclude all tests (tests/, __tests__/, e2e/, *.test.*) so that all the code fits into the AI context.",
    )
    parser.add_argument(
        "--scope",
        choices=("all", "code", "backend", "frontend"),
        default="all",
        help="Snapshot scope: all (everything), code (code without tests), backend, frontend.",
    )
    parser.add_argument(
        "--all-i18n",
        action="store_true",
        help="Include both language catalogs (en.ts and uk.ts), not just the source en.ts.",
    )
    parser.add_argument(
        "--full-json",
        action="store_true",
        help="Do not collapse large JSON opening books.",
    )
    parser.add_argument(
        "--parts",
        action="store_true",
        help="The whole repository in --max-kb parts instead of the one core file (hundreds of files with the tests).",
    )
    parser.add_argument(
        "--core",
        action="store_true",
        help=f"The one core file ({CORE_FILE_NAME}) - the default, kept for old commands.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Only print the project status summary, no snapshot.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help=f"Output folder (default ./{OUTPUT_DIR_NAME}).",
    )
    args = parser.parse_args()

    root = args.root.expanduser().resolve()
    if not root.is_dir():
        print(f"Error: folder not found: {root}", file=sys.stderr)
        return 2

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from project_status import build_status

    status = build_status(root)
    if args.status:
        print(status)
        return 0

    output = args.output.expanduser().resolve() if args.output else root / OUTPUT_DIR_NAME
    if output.is_dir():
        removed = clear_outputs(output)
        if removed:
            print(f"Cleared {removed} files of an earlier snapshot in {output}")

    if not args.parts:
        target = build_core(root, output)
        size = target.stat().st_size
        lines = len(target.read_text(encoding="utf-8").splitlines())
        print(f"{target}: {lines} lines, {size // 1024} KiB, ~{size // 4 // 1000}k tokens")
        if lines > MAX_CORE_LINES:
            print(f"Warning: the core file is over {MAX_CORE_LINES} lines - trim CORE_SECTIONS (owner decision 05.12.2026).")
        return 0

    if args.max_mb is not None:
        max_kb = args.max_mb * 1024.0
    else:
        max_kb = args.max_kb

    if max_kb <= 10:
        print("Error: the part size must be greater than 10 KiB.", file=sys.stderr)
        return 2

    # Leave a 3 KiB reserve for the part header and footer
    max_bytes = max(8192, int(max_kb * 1024) - 3072)

    files = collect_files(
        root,
        no_tests=args.no_tests,
        include_all_i18n=args.all_i18n,
        scope=args.scope,
    )
    blocks, unreadable = make_file_blocks(root, files, full_json=args.full_json)
    parts = pack_parts(blocks, max_bytes)

    output.mkdir(parents=True, exist_ok=True)

    total_parts = len(parts)
    index_lines = [
        status,
        "=" * 88,
        f"PROJECT: {root.name} (scope={args.scope}, no_tests={args.no_tests})",
        f"ROOT: {root}",
        f"FILES INCLUDED: {len(blocks)}",
        f"PARTS: {total_parts} (target <= {max_kb:.0f} KiB per part)",
        "",
        "UPLOAD ALL PARTS IN NUMERICAL ORDER (snapshot_001.txt .. snapshot_00N.txt).",
        "",
        "TABLE OF CONTENTS BY PART:",
    ]

    print(f"Project: {root} (mode: scope={args.scope}, no_tests={args.no_tests})")
    print(f"Text files included: {len(blocks)}")
    print(f"Number of parts: {total_parts} (limit ~{max_kb:.0f} KiB per file)\n")

    total_size = 0
    dash_line = "-" * 88
    for number, (part_files, content) in enumerate(parts, start=1):
        filename = f"snapshot_{number:03d}.txt"
        status_block = f"{status}\n{'=' * 88}\n" if number == 1 else ""
        header = (
                status_block
                + f"PROJECT SNAPSHOT — PART {number}/{total_parts}\n"
                  f"Project: {root.name}\n"
                  f"Files in this part ({len(part_files)}): {', '.join(part_files)}\n"
                  f"{dash_line}\n"
        )
        footer = (
            f"\n{dash_line}\n"
            f"END OF PART {number}/{total_parts}\n"
        )
        destination = output / filename
        destination.write_text(header + content + footer, encoding="utf-8", newline="\n")
        size = destination.stat().st_size
        total_size += size

        print(f"  [{number:02d}/{total_parts:02d}] {filename}: {size / 1024:.1f} KiB ({len(part_files)} files)")
        index_lines.append(f"\n--- {filename} ({size / 1024:.1f} KiB) ---")
        for pf in part_files:
            index_lines.append(f"  - {pf}")

    (output / "README.txt").write_text("\n".join(index_lines) + "\n", encoding="utf-8")
    (output / "STATUS.md").write_text(status, encoding="utf-8")

    if unreadable:
        report = output / "unreadable_files.txt"
        report.write_text("\n".join(unreadable), encoding="utf-8")
        print(f"\nCould not read files: {len(unreadable)} (see {report})")

    est_tokens = int(total_size / 3.5)
    print(f"\nDone! Snapshot folder: {output}")
    print(f"Total size: {total_size / 1024:.1f} KiB (~{est_tokens // 1000}k tokens)")
    if est_tokens > SAFE_CONTEXT_TOKENS:
        print(
            f"⚠️  Warning: the size (~{est_tokens // 1000}k tokens) exceeds the safe chat window "
            f"(~{SAFE_CONTEXT_TOKENS // 1000}k).\n"
            f"   For one file with the core run: python make_snapshot.py; for every file without tests: --parts --no-tests"
        )
    else:
        print("✅ The snapshot fits entirely into the AI context window without evicting the earlier parts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
