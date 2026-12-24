#!/usr/bin/env python3
# --- FILE: make_snapshot.py ---
"""
A text snapshot of the project for a model to read, in parts of at most MAX_PART_LINES (3,500) lines - about 130-150 KB,
the size a model reads whole without losing a line (owner decision 07.12.2026).

Run from the project root:
    python make_snapshot.py                          # the core of the project (the default): a review brief
                                                     # (snapshot_brief.py), the rules, the architecture and the
                                                     # live-game core, whole, in parts
                                                     # -> _project_snapshot/regence_core_<i>_of_<n>.txt
    python make_snapshot.py --area tournaments       # one subject's code and tests whole (--area all: every area,
                                                     # the core and all areas cover every source file)
                                                     # -> _project_snapshot/regence_area_<name>_<i>_of_<n>.txt
    python make_snapshot.py --status                 # project status summary only, no snapshot
    python make_snapshot.py --parts                  # the whole repository (hundreds of parts with the tests)
    python make_snapshot.py --parts --no-tests       # the same without the tests
    python make_snapshot.py --parts --scope backend  # backend only (ToDo, migrations, src, scripts)

Each part holds whole files between "=== FILE: path ===" and "=== END FILE: path ==="; a file longer than a part is split
into pieces named with their line numbers, so every line is in exactly one part. INDEX.txt lists which part holds which
file. Every run first clears the files an earlier run wrote into the output folder (the parts, the old single core file,
README.txt, STATUS.md, INDEX.txt, unreadable_files.txt), so the folder holds exactly what this run produced.

The brief that opens the core (task 48.29) is what turns the code into a review: the reviewer's task and report format,
the open tasks, every module with its description and test count, the routes, tables, settings, beat schedule,
coverage floors, hotspots, recent fixes and risk markers - see snapshot_brief.py.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

# One portion of a snapshot, in lines (owner decision 07.12.2026): a model reads a part of up to 3,500 lines (about
# 130-150 KB) whole, so no line of it is lost. Every part, of the core and of --parts, keeps to it.
MAX_PART_LINES = 3_500
# ...and at most this many bytes (the same decision: 130-150 KB): a part of long lines (tables) ends here before its lines do.
MAX_PART_BYTES = 150 * 1024
# Lines a part's own header takes (title, how to read the parts, the files in it, a rule).
PART_HEADER_LINES = 6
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
    # Lock files: thousands of lines of versions and hashes, nothing a reviewer reads (uv.lock alone is ~320 KB, two
    # parts); the manifests pyproject.toml and package.json say what the project depends on.
    "package-lock.json", "npm-shrinkwrap.json", "uv.lock",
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


def read_text_files(
        root: Path,
        files: list[Path],
        full_json: bool = False,
) -> tuple[list[tuple[str, str]], list[str]]:
    """The text of each file as (relative path, content with \n line ends; a large JSON book summarised), and the
    files that could not be read."""
    texts: list[tuple[str, str]] = []
    unreadable: list[str] = []
    for path in files:
        relative = path.relative_to(root).as_posix()
        try:
            content = decode_file(path)
        except OSError as exc:
            unreadable.append(f"{relative}: {exc}")
            continue
        content = content.replace("\r\n", "\n").replace("\r", "\n")
        texts.append((relative, maybe_summarize_large_json(path, relative, content, full_json)))
    return texts, unreadable


def _size(lines: list[str]) -> int:
    """The bytes these lines take in a part (UTF-8, a newline after each)."""
    return sum(len(line.encode("utf-8")) + 1 for line in lines)


def file_pieces(
        path: str, content: str, room: int, room_bytes: int = MAX_PART_BYTES - 2048,
) -> list[tuple[str, list[str]]]:
    """
    One file as blocks of lines between "=== FILE: path ===" and "=== END FILE: path ===": whole when it fits into room
    lines and room_bytes; otherwise in pieces within both, each named with its line numbers ("path (lines 1-3494 of
    5120)") - every line of the file is in exactly one piece.
    """
    lines = content.rstrip("\n").split("\n") if content.strip() else []
    body = max(1, room - 3)            # the two separators and a blank line after the block
    body_bytes = room_bytes - 300      # the separators with a long path and its line numbers
    if len(lines) <= body and _size(lines) <= body_bytes:
        return [(path, [f"=== FILE: {path} ===", *lines, f"=== END FILE: {path} ===", ""])]
    chunks: list[tuple[int, list[str]]] = []
    start = 0
    while start < len(lines):
        chunk: list[str] = []
        size = 0
        while start + len(chunk) < len(lines) and len(chunk) < body:
            line_size = len(lines[start + len(chunk)].encode("utf-8")) + 1
            if chunk and size + line_size > body_bytes:
                break
            chunk.append(lines[start + len(chunk)])
            size += line_size
        chunks.append((start, chunk))
        start += len(chunk)
    pieces = []
    for first, chunk in chunks:
        label = f"{path} (lines {first + 1}-{first + len(chunk)} of {len(lines)})"
        pieces.append((label, [f"=== FILE: {label} ===", *chunk, f"=== END FILE: {label} ===", ""]))
    return pieces


def pack_by_lines(
        pieces: list[tuple[str, list[str]]], room: int, room_bytes: int = MAX_PART_BYTES - 2048,
) -> list[tuple[list[str], list[str]]]:
    """Packs the blocks in their order into parts of at most room lines and room_bytes; a block is never split
    (file_pieces already cut every block to fit). Returns (labels, lines) per part."""
    parts: list[tuple[list[str], list[str]]] = []
    labels: list[str] = []
    lines: list[str] = []
    size = 0
    for label, block in pieces:
        block_size = _size(block)
        if lines and (len(lines) + len(block) > room or size + block_size > room_bytes):
            parts.append((labels, lines))
            labels, lines, size = [], [], 0
        labels.append(label)
        lines += block
        size += block_size
    if lines:
        parts.append((labels, lines))
    return parts


def write_parts(output: Path, name: str, title: str, parts: list[tuple[list[str], list[str]]]) -> list[Path]:
    """Writes the parts as name.format(i, n) with a short header (title, how to read them, the files inside); every part
    is at most MAX_PART_LINES lines."""
    output.mkdir(parents=True, exist_ok=True)
    total = len(parts)
    written = []
    for number, (labels, lines) in enumerate(parts, start=1):
        header = [
            f"{title} - PART {number} OF {total}",
            f"Read all {total} parts in order. Each holds whole files; a file longer than a part is split with its line "
            "numbers in the separators.",
            f"Files in this part: {', '.join(labels)}",
            "=" * 78,
            "",
        ]
        target = output / name.format(number, total)
        target.write_text("\n".join(header + lines) + "\n", encoding="utf-8", newline="\n")
        written.append(target)
    return written


# --- The core of the project for an external review (the default) ---------------------------------------------------
# The rules and architecture, the full code of the live-game core, infrastructure and the client side of a live game -
# whole, in parts of at most MAX_PART_LINES (regence_core_<i>_of_<n>.txt). The core has no length limit (owner decision
# 08.12.2026): the limit is on a part, so that no line is lost when a part is read. A new core module is
# added to its section here; everything else stays reachable through the map of source files at the start of part 1.
CORE_PART_NAME = "regence_core_{}_of_{}.txt"
# The single core file of the runs before the parts (07.12.2026): cleared like the other outputs.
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
        "src/services/game_engine.py", "src/services/game_state.py", "src/services/lag_probe.py",
        "src/services/matchmaker.py", "src/services/matchmaking_rules.py", "src/services/connection_manager.py",
        "src/services/drain.py", "src/services/elo.py", "src/services/rating.py", "src/services/rating_ledger.py",
        "src/services/anticheat.py", "src/services/odds.py", "src/services/arena.py", "src/services/engine_pool.py",
        "src/services/auth_sessions.py", "src/services/account.py", "src/services/kid_mode.py",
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
# The files a run writes into the output folder, cleared before every run.
SNAPSHOT_OUTPUTS = ("snapshot_[0-9][0-9][0-9].txt", "snapshot_*_of_*.txt", "regence_core_*_of_*.txt",
                    "regence_area_*_of_*.txt", "README.txt", "STATUS.md", "INDEX.txt", "unreadable_files.txt")
AREA_PART_NAME = "regence_area_{area}_{{}}_of_{{}}.txt"


def _git_lines(root: Path, *args: str) -> list[str]:
    """Output lines of a git command in the project, or [] outside a git checkout."""
    import subprocess

    try:
        result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", check=True)
    except (OSError, subprocess.CalledProcessError):
        return []
    return result.stdout.splitlines()


def build_core(root: Path, output: Path, brief: list[str] | None = None) -> list[Path]:
    """
    Writes the core file: the review brief (snapshot_brief.build_brief, when given), a header (what the project is,
    what is in and out, what to review), the contents, a map of every source file of the server, the client and the
    migrations (tests and lesson content left out), then the files of CORE_SECTIONS in full between "=== FILE: path ==="
    separators. A listed file that does not exist (yet) is skipped. The working tree is read as it is - run it on an
    up-to-date dev (the brief warns about uncommitted changes).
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
        f"WHAT IS IN THESE PARTS ({code_lines} lines of the project's files): the rules the project holds itself to, the",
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

    room = MAX_PART_LINES - PART_HEADER_LINES
    pieces = _text_pieces("review brief", brief or [], room) + _text_pieces("introduction and map", out, room)
    for title, files in present:
        section = ["#" * 78, f"# {title}", "#" * 78, ""]
        for index, f in enumerate(files):
            for number, (label, block) in enumerate(file_pieces(f, contents[f], room - len(section))):
                # The section's title travels with its first file, never alone at the end of a part.
                pieces.append((label, (section if index == 0 and number == 0 else []) + block))
    for old_part in output.glob("regence_core_*_of_*.txt") if output.is_dir() else []:
        old_part.unlink()
    return write_parts(output, CORE_PART_NAME, "REGENCE - CORE SNAPSHOT FOR AN EXTERNAL REVIEW", pack_by_lines(pieces, room))


def _text_pieces(label: str, lines: list[str], room: int) -> list[tuple[str, list[str]]]:
    """Generated text (the brief, the introduction) as blocks of at most room lines and the part's byte budget."""
    if not lines:
        return []
    pieces: list[tuple[str, list[str]]] = []
    start = 0
    while start < len(lines):
        chunk: list[str] = []
        size = 0
        while start + len(chunk) < len(lines) and len(chunk) < room:
            line_size = len(lines[start + len(chunk)].encode("utf-8")) + 1
            if chunk and size + line_size > MAX_PART_BYTES - 4096:
                break
            chunk.append(lines[start + len(chunk)])
            size += line_size
        pieces.append((f"{label} (lines {start + 1}-{start + len(chunk)})" if len(chunk) < len(lines) else label,
                       chunk))
        start += len(chunk)
    return pieces


def build_area(root: Path, output: Path, area: str) -> list[Path]:
    """
    Writes one area pack (snapshot_brief.AREAS or OTHER_AREAS): a header with the area's title and its file list, then
    its source files and its tests whole, in parts named regence_area_<area>_<i>_of_<n>.txt.
    """
    from snapshot_brief import area_files, area_title, tracked_files

    sources, tests = area_files(tracked_files(root), area)
    title = area_title(area)
    header = [f"REGENCE - AREA PACK: {area} - {title}", "=" * 78,
              f"Source files ({len(sources)}), then their tests ({len(tests)}); the core snapshot holds the rules, the",
              "architecture and the review brief - read it first.", ""]
    header += [f"  {f}" for f in sources] + [""] + [f"  {f}" for f in tests] + [""]
    room = MAX_PART_LINES - PART_HEADER_LINES
    pieces = _text_pieces("area file list", header, room)
    for path in (*sources, *tests):
        try:
            content = decode_file(root / path).replace("\r\n", "\n")
        except OSError:
            continue
        pieces += file_pieces(path, content, room)
    return write_parts(output, AREA_PART_NAME.format(area=area), f"REGENCE - AREA PACK: {area}",
                       pack_by_lines(pieces, room))


def write_index(output: Path, written: list[Path]) -> Path:
    """INDEX.txt: every part written with the files (or file pieces) it holds, read back from the part headers."""
    rows = []
    for part in written:
        with part.open(encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("Files in this part: "):
                    rows.append(f"{part.name}: {line.removeprefix('Files in this part: ').strip()}")
                    break
    index = output / "INDEX.txt"
    index.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return index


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
        description=f"A project snapshot for a model in parts of at most {MAX_PART_LINES} lines: by default the core "
                    "(--parts - the whole repository)."
    )
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Project root (current folder by default).")
    parser.add_argument(
        "--parts",
        action="store_true",
        help="The whole repository instead of the core (with the tests - hundreds of parts; see --no-tests, --scope).",
    )
    parser.add_argument(
        "--core",
        action="store_true",
        help="The core of the project - the default, kept for old commands.",
    )
    parser.add_argument(
        "--no-tests",
        action="store_true",
        help="With --parts: leave out the tests (tests/, __tests__/, e2e/, *.test.*).",
    )
    parser.add_argument(
        "--scope",
        choices=("all", "code", "backend", "frontend"),
        default="all",
        help="With --parts: all (everything), code (code without tests), backend, frontend.",
    )
    parser.add_argument(
        "--all-i18n",
        action="store_true",
        help="With --parts: both language catalogs (en.ts and uk.ts), not just the source en.ts.",
    )
    parser.add_argument("--full-json", action="store_true", help="With --parts: do not collapse large JSON books.")
    parser.add_argument("--status", action="store_true", help="Only print the project status summary, no snapshot.")
    parser.add_argument("--area", action="append", default=[],
                        help="An area pack instead of the core: a name of snapshot_brief.AREAS or OTHER_AREAS, or 'all' "
                             "(repeatable).")
    parser.add_argument("--no-brief", action="store_true", help="The core without the review brief.")
    parser.add_argument("--output", type=Path, default=None, help=f"Output folder (default ./{OUTPUT_DIR_NAME}).")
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

    if args.area:
        from snapshot_brief import AREAS, OTHER_AREAS

        known = (*AREAS, *OTHER_AREAS)
        areas = known if "all" in args.area else args.area
        unknown = [a for a in areas if a not in known]
        if unknown:
            print(f"Error: unknown area {', '.join(unknown)}; known: {', '.join(known)}, all", file=sys.stderr)
            return 2
        written = [part for area in areas for part in build_area(root, output, area)]
        write_index(output, written)
        report(written)
        return 0

    if not args.parts:
        from snapshot_brief import build_brief

        written = build_core(root, output, None if args.no_brief else build_brief(root))
        write_index(output, written)
        report(written)
        return 0

    files = collect_files(root, no_tests=args.no_tests, include_all_i18n=args.all_i18n, scope=args.scope)
    texts, unreadable = read_text_files(root, files, full_json=args.full_json)
    room = MAX_PART_LINES - PART_HEADER_LINES
    pieces = [("project status", status.rstrip("\n").split("\n") + [""])]
    for relative, content in texts:
        pieces += file_pieces(relative, content, room)
    parts = pack_by_lines(pieces, room)
    written = write_parts(output, "snapshot_{:03d}_of_{}.txt", f"PROJECT SNAPSHOT ({root.name}, scope={args.scope}, "
                          f"no_tests={args.no_tests})", parts)
    (output / "STATUS.md").write_text(status, encoding="utf-8")
    write_index(output, written)
    if unreadable:
        report_file = output / "unreadable_files.txt"
        report_file.write_text("\n".join(unreadable), encoding="utf-8")
        print(f"Could not read files: {len(unreadable)} (see {report_file})")
    print(f"Text files included: {len(texts)}")
    report(written)
    return 0


def report(written: list[Path]) -> int:
    """Prints each part with its lines and size and the total; returns the total of lines."""
    total_lines = total_bytes = 0
    for path in written:
        lines = len(path.read_text(encoding="utf-8").splitlines())
        size = path.stat().st_size
        total_lines += lines
        total_bytes += size
        print(f"  {path.name}: {lines} lines, {size // 1024} KiB")
    print(f"{len(written)} parts of at most {MAX_PART_LINES} lines in {written[0].parent if written else '-'}: "
          f"{total_lines} lines, {total_bytes // 1024} KiB, ~{total_bytes // 4 // 1000}k tokens")
    if total_bytes // 4 > SAFE_CONTEXT_TOKENS:
        print(f"Note: more than one model window (~{SAFE_CONTEXT_TOKENS // 1000}k tokens) in all - give the parts in turns "
              "(the brief first), or narrow the scope (--area, --scope).")
    return total_lines


if __name__ == "__main__":
    raise SystemExit(main())
