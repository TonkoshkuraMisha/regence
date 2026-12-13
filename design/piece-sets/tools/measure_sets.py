"""
Measures 2D chess piece sets on a square cell (task 36.13: the owner's own set must fill its square comfortably).

Why: the first drafts were drawn from sketches of tall, narrow cells and lost their proportions on the square board, and
they looked small. Before redrawing, this tool measures how the well-known sets of other sites fill their square, so the
new set has targets taken from the field, not guessed.

What it measures. Each image is drawn into a square of SIZE px exactly as a site draws it (the whole image = the
square) and its opaque pixels (alpha > ALPHA_CUT) form the piece's mask. Per piece:
- height, width: the mask's bounding box as a share of the square side;
- top, bottom, left, right: the empty margins around it;
- ink: opaque pixels as a share of the square (the visual weight);
- solid: the silhouette with its holes filled row by row, as a share of the square (how big the shape looks);
- box_fill: ink / bounding box (how blocky or airy the shape is);
- cx, cy: the centre of mass, as a share of the side (0.5 = centred);
- dark: the share of the ink darker than DARK_CUT (for white pieces: the outline and inner lines);
- luma: the mean brightness of the ink (white and black pieces apart).
Per set: the medians of the pieces, the king and pawn heights, the pawn-to-king ratio and the spread of heights.

Sources (registry SOURCES - a new site is one entry):
- lichess: the open sets of the lila repository (public/piece/<set>/<color><Piece>.svg, listed through the GitHub API);
- chesscom: the piece themes of chess.com (PNG, 150 px, images.chesscomfiles.com) - measured only, never copied;
- regence-shipped: the sets on the site now (frontend/public/assets/pieces/), with the scalePercent the board applies;
- regence-drafts: the drafts of design/piece-sets/drafts/.
Third-party images are cached outside the repository (CACHE, default ~/.cache/regence-piece-research) and never committed:
only the numbers are (design/piece-sets/research/metrics.csv and sets.csv). REPORT.md is written from them.

Run from the repository root (resvg-py renders SVG; nothing is added to the project's dependencies):
    uv run --no-project --with resvg-py --with numpy --with pillow python design/piece-sets/tools/measure_sets.py
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import statistics
import sys
import time
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "design" / "piece-sets" / "research"
CACHE = Path(os.environ.get("PIECE_RESEARCH_CACHE", Path.home() / ".cache" / "regence-piece-research"))
SIZE = 240  # the square side in px for every measurement
ALPHA_CUT = 0.5  # a pixel at least this opaque belongs to the piece
DARK_CUT = 0.35  # ink darker than this (0..1 luma) counts as outline / line work
PIECES = ("K", "Q", "R", "B", "N", "P")
COLORS = ("w", "b")
USER_AGENT = "piece-set-research/1.0"
PAUSE_S = 0.05  # between downloads, to be polite to the hosts
LICHESS_LIST = "https://api.github.com/repos/lichess-org/lila/contents/public/piece"
LICHESS_FILE = "https://raw.githubusercontent.com/lichess-org/lila/master/public/piece/{set}/{color}{piece}.svg"
CHESSCOM_FILE = "https://images.chesscomfiles.com/chess-themes/pieces/{set}/150/{color}{piece}.png"
# The 2D piece themes of chess.com (the 3D ones are photographs at an angle and are left out).
CHESSCOM_SETS = (
    "neo", "classic", "alpha", "book", "bubblegum", "cases", "club", "condal", "dash", "game_room", "glass", "gothic",
    "graffiti", "icy_sea", "light", "lolz", "marble", "maya", "metal", "modern", "nature", "neon", "neo_wood",
    "newspaper", "ocean", "sky", "space", "tigers", "tournament", "vintage", "wood", "8_bit",
)
# Lichess sets that are not drawings of pieces (letters, blindfold) are kept but marked, so the medians can skip them.
# Comments and the XML declaration before the root element.
LEADING_COMMENTS = re.compile(r"\A\s*(?:<\?xml[^>]*\?>\s*)?(?:<!--.*?-->\s*)+", re.S)
# The root element and its width/height in physical units, with the CSS px per unit (96 dpi).
ROOT_TAG = re.compile(r"<svg\b[^>]*>", re.S)
PHYSICAL_SIZE = re.compile(r'\b(width|height)="([0-9.]+)(mm|cm|in|pt|pc)"')
PX_PER_UNIT = {"mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96.0, "pt": 96 / 72, "pc": 16.0}
NOT_PICTORIAL = {"letter", "disguised", "mono", "shapes"}


@dataclass
class PieceMetrics:
    source: str
    set: str
    piece: str  # e.g. "wK"
    scale: float  # the share of the square the site draws the image at (1.0 = the whole square)
    height: float
    width: float
    top: float
    bottom: float
    left: float
    right: float
    ink: float
    solid: float
    box_fill: float
    cx: float
    cy: float
    dark: float
    luma: float


def _fetch(url: str, path: Path) -> bytes | None:
    """The file from the cache, or downloaded once into it; None when the host has no such file."""
    if path.exists():
        data = path.read_bytes()
        return data or None
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=30) as r:
            data = r.read()
    except OSError as exc:
        print(f"  skip {url}: {exc}", file=sys.stderr)
        path.write_bytes(b"")  # remembered as missing
        return None
    time.sleep(PAUSE_S)
    path.write_bytes(data)
    return data


def _rgba_from_svg(data: bytes) -> np.ndarray | None:
    """The SVG rendered to a SIZE square; None (reported) when resvg cannot parse it."""
    import resvg_py  # only this tool needs it (see the docstring)

    # resvg refuses a document that opens with a comment (the licence header of some lichess sets): drop it.
    text = LEADING_COMMENTS.sub("", data.decode("utf-8"))
    # resvg also refuses a root sized in physical units (width="50mm" in merida, tatiana...): convert them to px.
    root = ROOT_TAG.search(text)
    if root:
        fixed = PHYSICAL_SIZE.sub(lambda m: f'{m[1]}="{float(m[2]) * PX_PER_UNIT[m[3]]:.3f}"', root[0])
        text = text[:root.start()] + fixed + text[root.end():]
    try:
        png = bytes(resvg_py.svg_to_bytes(svg_string=text, width=SIZE, height=SIZE))
    except ValueError as exc:
        print(f"  skip unparsable svg: {exc}", file=sys.stderr)
        return None
    return _rgba_from_png(png)


def _rgba_from_png(data: bytes) -> np.ndarray:
    image = Image.open(io.BytesIO(data)).convert("RGBA")
    if image.size != (SIZE, SIZE):
        image = image.resize((SIZE, SIZE), Image.LANCZOS)
    return np.asarray(image, dtype=np.float32) / 255.0


def _scaled(rgba: np.ndarray, scale: float) -> np.ndarray:
    """The image as the board draws it: shrunk to `scale` of the square, centred (the board's scalePercent)."""
    if scale >= 0.999:
        return rgba
    side = round(SIZE * scale)
    small = Image.fromarray((rgba * 255).astype(np.uint8), "RGBA").resize((side, side), Image.LANCZOS)
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    canvas.paste(small, ((SIZE - side) // 2, (SIZE - side) // 2))
    return np.asarray(canvas, dtype=np.float32) / 255.0


def measure(rgba: np.ndarray | None, source: str, set_name: str, piece: str, scale: float = 1.0) -> PieceMetrics | None:
    """The metrics of one piece image (see the module docstring); None for an empty or unreadable image."""
    if rgba is None:
        return None
    rgba = _scaled(rgba, scale)
    mask = rgba[..., 3] > ALPHA_CUT
    if not mask.any():
        return None
    rows, cols = np.where(mask)
    top, bottom, left, right = rows.min(), rows.max(), cols.min(), cols.max()
    h, w = bottom - top + 1, right - left + 1
    ink = mask.sum()
    solid = 0
    for r in range(top, bottom + 1):  # the silhouette with holes filled: each row from its first to its last pixel
        line = np.where(mask[r])[0]
        if line.size:
            solid += line[-1] - line[0] + 1
    luma = 0.2126 * rgba[..., 0] + 0.7152 * rgba[..., 1] + 0.0722 * rgba[..., 2]
    side = float(SIZE)
    return PieceMetrics(
        source=source, set=set_name, piece=piece, scale=scale,
        height=h / side, width=w / side, top=top / side, bottom=(SIZE - 1 - bottom) / side,
        left=left / side, right=(SIZE - 1 - right) / side,
        ink=ink / side ** 2, solid=solid / side ** 2, box_fill=ink / float(h * w),
        cx=cols.mean() / side, cy=rows.mean() / side,
        dark=float((luma[mask] < DARK_CUT).mean()), luma=float(luma[mask].mean()),
    )


# --- sources ----------------------------------------------------------------------------------------------------


def lichess() -> list[PieceMetrics]:
    listing = _fetch(LICHESS_LIST, CACHE / "lichess" / "_list.json")
    names = sorted(entry["name"] for entry in json.loads(listing or b"[]") if entry.get("type") == "dir")
    found = []
    for name in names:
        for color in COLORS:
            for piece in PIECES:
                data = _fetch(LICHESS_FILE.format(set=name, color=color, piece=piece),
                              CACHE / "lichess" / name / f"{color}{piece}.svg")
                if data and (m := measure(_rgba_from_svg(data), "lichess", name, color + piece)):
                    found.append(m)
    return found


def chesscom() -> list[PieceMetrics]:
    found = []
    for name in CHESSCOM_SETS:
        for color in COLORS:
            for piece in PIECES:
                data = _fetch(CHESSCOM_FILE.format(set=name, color=color, piece=piece.lower()),
                              CACHE / "chesscom" / name / f"{color}{piece}.png")
                if data and (m := measure(_rgba_from_png(data), "chesscom", name, color + piece)):
                    found.append(m)
    return found


def _shipped_scales() -> dict[str, float]:
    """The scalePercent the board applies to each shipped set (frontend/src/config/boardAppearance.ts)."""
    text = (ROOT / "frontend" / "src" / "config" / "boardAppearance.ts").read_text(encoding="utf-8")
    scales = {}
    for folder, percent in re.findall(r"folder:\s*'([\w-]+)'[\s\S]*?scalePercent:\s*(\d+)", text):
        scales.setdefault(folder, int(percent) / 100)
    return scales


def _local(source: str, folder: Path, scales: dict[str, float] | None = None) -> list[PieceMetrics]:
    found = []
    for set_dir in sorted(p for p in folder.iterdir() if p.is_dir()):
        scale = (scales or {}).get(set_dir.name, 1.0)
        for color in COLORS:
            for piece in PIECES:
                path = set_dir / f"{color}{piece}.svg"
                if path.exists() and (m := measure(_rgba_from_svg(path.read_bytes()), source, set_dir.name,
                                                   color + piece, scale)):
                    found.append(m)
    return found


def regence_shipped() -> list[PieceMetrics]:
    return _local("regence-shipped", ROOT / "frontend" / "public" / "assets" / "pieces", _shipped_scales())


def regence_drafts() -> list[PieceMetrics]:
    return _local("regence-drafts", ROOT / "design" / "piece-sets" / "drafts")


SOURCES = {"lichess": lichess, "chesscom": chesscom, "regence-shipped": regence_shipped, "regence-drafts": regence_drafts}


# --- summaries --------------------------------------------------------------------------------------------------


def _median(values: list[float]) -> float:
    return statistics.median(values) if values else float("nan")


def set_summary(rows: list[PieceMetrics]) -> dict:
    """One line per set: the medians over its 12 pieces and the height hierarchy."""
    by_piece = {m.piece: m for m in rows}
    heights = {p: _median([by_piece[c + p].height for c in COLORS if c + p in by_piece]) for p in PIECES}
    return {
        "source": rows[0].source, "set": rows[0].set, "pieces": len(rows), "scale": rows[0].scale,
        "pictorial": rows[0].set not in NOT_PICTORIAL,
        "height_K": heights["K"], "height_P": heights["P"], "pawn_to_king": heights["P"] / heights["K"],
        "height_spread": max(heights.values()) - min(heights.values()),
        "width_max": max(m.width for m in rows),
        "ink": _median([m.ink for m in rows]), "solid": _median([m.solid for m in rows]),
        "box_fill": _median([m.box_fill for m in rows]),
        "bottom": _median([m.bottom for m in rows]), "top_K": _median([by_piece[c + "K"].top for c in COLORS]),
        "cy": _median([m.cy for m in rows]),
        "dark_white": _median([m.dark for m in rows if m.piece[0] == "w"]),
        "luma_white": _median([m.luma for m in rows if m.piece[0] == "w"]),
        "luma_black": _median([m.luma for m in rows if m.piece[0] == "b"]),
        **{f"h_{p}": heights[p] for p in PIECES},
        **{f"w_{p}": _median([by_piece[c + p].width for c in COLORS if c + p in by_piece]) for p in PIECES},
        **{f"solid_{p}": _median([by_piece[c + p].solid for c in COLORS if c + p in by_piece]) for p in PIECES},
    }


def main() -> None:
    wanted = sys.argv[1:] or list(SOURCES)
    OUT.mkdir(parents=True, exist_ok=True)
    rows: list[PieceMetrics] = []
    for name in wanted:
        print(f"measuring {name} ...")
        rows += SOURCES[name]()
    with (OUT / "metrics.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(asdict(rows[0])))
        writer.writeheader()
        for m in rows:
            writer.writerow({k: round(v, 4) if isinstance(v, float) else v for k, v in asdict(m).items()})
    sets: dict[tuple[str, str], list[PieceMetrics]] = {}
    for m in rows:
        sets.setdefault((m.source, m.set), []).append(m)
    summaries = [set_summary(group) for group in sets.values() if len(group) == len(PIECES) * len(COLORS)]
    with (OUT / "sets.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(summaries[0]))
        writer.writeheader()
        for s in summaries:
            writer.writerow({k: round(v, 4) if isinstance(v, float) else v for k, v in s.items()})
    print(f"{len(rows)} pieces, {len(summaries)} complete sets -> {OUT}")


if __name__ == "__main__":
    main()
