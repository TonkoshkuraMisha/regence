# --- FILE: design/piece-sets/tools/generate_drafts.py ---
"""
Draws the draft piece sets of task 36.13 from the owner's specifications (design/piece-sets/inbox/regence_*.md):
D "Paris classic", E "Amber club", F "Noble minimalism" and the hybrid F+E "Regence Signature".

Every set shares one geometry - the 45x45 grid, the symmetry axis x = 22.5, the base line y = 42 and the piece heights
of the specifications - and differs by its pedestal, palette, stroke widths, gold belt, halo and the inner lines each
side carries. A piece is a stack of closed shapes (plate, foot, collar ring, body, head) drawn bottom to top, so the
outlines of the stacked shapes give the rings their edges; inner lines and the knight's eye are added on top.

Output: design/piece-sets/drafts/<set>/{w,b}{K,Q,R,B,N,P}.svg. Nothing here ships to players; the chosen set is copied
to frontend/public/assets/pieces/ by hand after the owner picks it.

Run from the repository root: uv run python design/piece-sets/tools/generate_drafts.py
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRAFTS = ROOT / "drafts"
CX = 22.5
PIECES = "KQRBNP"


# --- shape helpers ---------------------------------------------------------------------------------------------


def _n(value: float) -> str:
    """A coordinate without trailing zeros (smaller files)."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def rrect(x: float, y: float, w: float, h: float, r: float) -> str:
    """A rounded rectangle as a path."""
    r = min(r, w / 2, h / 2)
    return (f"M{_n(x + r)} {_n(y)}H{_n(x + w - r)}Q{_n(x + w)} {_n(y)} {_n(x + w)} {_n(y + r)}V{_n(y + h - r)}"
            f"Q{_n(x + w)} {_n(y + h)} {_n(x + w - r)} {_n(y + h)}H{_n(x + r)}Q{_n(x)} {_n(y + h)} {_n(x)} {_n(y + h - r)}"
            f"V{_n(y + r)}Q{_n(x)} {_n(y)} {_n(x + r)} {_n(y)}Z")


def centered_rrect(width: float, top: float, bottom: float, r: float = 0.8) -> str:
    """A ring or plate centred on the axis."""
    return rrect(CX - width / 2, top, width, bottom - top, r)


def bell(bottom_w: float, bottom_y: float, top_w: float, top_y: float) -> str:
    """
    The foot of a pedestal as an ogee, like the sketches: a convex bulge from the plate, then a concave neck rising
    straight into the collar.
    """
    rise = bottom_y - top_y
    span = (bottom_w - top_w) / 2  # how far the foot reaches out beyond the collar on each side

    def side(sign: int) -> tuple[str, str]:
        lo, hi = CX + sign * bottom_w / 2, CX + sign * top_w / 2
        mx, my = CX + sign * (top_w / 2 + span * 0.45), bottom_y - rise * 0.5
        up = (f"C{_n(lo)} {_n(bottom_y - rise * 0.35)} {_n(mx + sign * span * 0.25)} {_n(my + rise * 0.12)} {_n(mx)} {_n(my)}"
              f"C{_n(mx - sign * span * 0.25)} {_n(my - rise * 0.12)} {_n(hi)} {_n(top_y + rise * 0.3)} {_n(hi)} {_n(top_y)}")
        down = (f"C{_n(hi)} {_n(top_y + rise * 0.3)} {_n(mx - sign * span * 0.25)} {_n(my - rise * 0.12)} {_n(mx)} {_n(my)}"
                f"C{_n(mx + sign * span * 0.25)} {_n(my + rise * 0.12)} {_n(lo)} {_n(bottom_y - rise * 0.35)} "
                f"{_n(lo)} {_n(bottom_y)}")
        return up, down

    left_up, _ = side(-1)
    _, right_down = side(1)
    return f"M{_n(CX - bottom_w / 2)} {_n(bottom_y)}{left_up}H{_n(CX + top_w / 2)}{right_down}Z"


def column(bottom_w: float, bottom_y: float, top_w: float, top_y: float, waist: float = 0.6) -> str:
    """The body: a column narrowing upwards with gently concave sides."""
    lo, hi = CX - bottom_w / 2, CX - top_w / 2
    ro, ri = CX + bottom_w / 2, CX + top_w / 2
    rise = bottom_y - top_y
    return (f"M{_n(lo)} {_n(bottom_y)}C{_n(lo + waist)} {_n(bottom_y - rise * 0.4)} {_n(hi)} {_n(top_y + rise * 0.35)} "
            f"{_n(hi)} {_n(top_y)}H{_n(ri)}C{_n(ri)} {_n(top_y + rise * 0.35)} {_n(ro - waist)} {_n(bottom_y - rise * 0.4)} "
            f"{_n(ro)} {_n(bottom_y)}Z")


def hline(x0: float, x1: float, y: float) -> str:
    """A straight inner line."""
    return f"M{_n(x0)} {_n(y)}H{_n(x1)}"


def sag(half: float, y: float, depth: float = 0.6) -> str:
    """A slightly sagging inner line across the axis (a "smile" under a crown, an arc on a foot)."""
    return f"M{_n(CX - half)} {_n(y)}Q{_n(CX)} {_n(y + depth * 2)} {_n(CX + half)} {_n(y)}"


# --- the sets ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SetStyle:
    """One draft set: its pedestal, palette and the inner lines of each side (piece letter -> line names)."""

    key: str
    title: str
    pedestal: str  # "two_step" (D), "one_step" (F, F+E) or "gold_collar" (E)
    stroke: float
    inner: float
    fill_w: str
    fill_b: str
    line_w: str  # outline of the white pieces and their inner lines
    line_b: str  # outline of the black pieces
    inner_b: str  # inner lines of the black pieces
    gold: str | None = None
    belt: tuple[float, float] | None = None  # F+E: a gold band across the foot, (top, bottom)
    halo: str | None = None  # D: a faint light ring around the black pieces
    heights: dict[str, float] = field(default_factory=dict)
    lines_w: dict[str, tuple[str, ...]] = field(default_factory=dict)
    lines_b: dict[str, tuple[str, ...]] = field(default_factory=dict)


GOLD = "#C69B4B"
# Outline of a gold part: thin, so the belt stays a visible warm strip at 24 px yet keeps a dark edge on amber squares.
GOLD_OUTLINE = 0.8
# Share of the set's outline width that a crown ball gets (2.6-wide balls are mostly outline at full width).
BALL_OUTLINE = 0.65
F_HEIGHTS = {"K": 3.5, "Q": 5.5, "R": 10.5, "B": 7.5, "N": 8.5, "P": 15.0}

SETS = (
    SetStyle(
        key="d-paris-classic", title="D - Paris classic", pedestal="two_step", stroke=1.5, inner=1.2,
        fill_w="#F7F3EA", fill_b="#231F1D", line_w="#1A1715", line_b="#141110", inner_b="#E8DEC8",
        halo="#E8DEC8", heights={**F_HEIGHTS, "R": 10.0, "P": 14.5},
        lines_w={"K": ("king_center", "foot_arc"), "Q": ("crown_base", "foot_arc"), "R": ("cornice", "foot_arc"),
                 "B": ("slit", "foot_arc"), "N": ("mane", "jaw"), "P": ()},
        lines_b={"K": ("crown_base", "collar", "step"), "Q": ("crown_base", "collar", "step"),
                 "R": ("cornice", "step", "plate"), "B": ("slit", "collar", "step"), "N": ("mane", "jaw", "step"),
                 "P": ("head_ring", "step")},
    ),
    SetStyle(
        key="e-amber-club", title="E - Amber club", pedestal="gold_collar", stroke=1.6, inner=1.3,
        fill_w="#F8F4EC", fill_b="#24201D", line_w="#1F1B18", line_b="#14110F", inner_b="#E6DCC8", gold=GOLD,
        heights=F_HEIGHTS,
        lines_w={"K": (), "Q": (), "R": ("cornice",), "B": ("slit",), "N": ("mane", "jaw"), "P": ()},
        lines_b={"K": ("crown_base",), "Q": ("crown_base",), "R": ("cornice",), "B": ("slit", "head_ring"),
                 "N": ("mane", "jaw"), "P": ("head_ring",)},
    ),
    SetStyle(
        key="f-noble-minimal", title="F - Noble minimalism", pedestal="one_step", stroke=1.6, inner=1.4,
        fill_w="#F7F3EA", fill_b="#211E1C", line_w="#1A1715", line_b="#1A1715", inner_b="#EFE9DC",
        heights=F_HEIGHTS,
        lines_w={"K": ("king_center",), "Q": ("crown_base",), "R": ("cornice",), "B": ("slit",),
                 "N": ("mane", "jaw"), "P": ()},
        lines_b={"K": ("crown_base", "plate"), "Q": ("crown_base", "plate"), "R": ("cornice", "plate"),
                 "B": ("slit", "plate"), "N": ("mane", "jaw", "plate"), "P": ("plate",)},
    ),
    SetStyle(
        key="fe-regence-signature", title="F+E - Regence Signature", pedestal="one_step", stroke=1.6, inner=1.4,
        fill_w="#F7F3EA", fill_b="#211E1C", line_w="#1A1715", line_b="#1A1715", inner_b="#EFE9DC", gold=GOLD,
        belt=(36.8, 38.6), heights=F_HEIGHTS,
        lines_w={"K": ("king_center",), "Q": ("crown_base",), "R": ("cornice",), "B": ("slit",),
                 "N": ("mane", "jaw"), "P": ()},
        lines_b={"K": ("crown_base",), "Q": ("crown_base",), "R": ("cornice",), "B": ("slit",),
                 "N": ("mane", "jaw"), "P": ()},
    ),
)

# The collar ring between the body and the foot (D, F, F+E; E has its own gold collar at 34.0-36.2 by its spec):
# high enough that the foot reads as a rounded bulb, as in the sketches.
RING_TOP, RING_BOTTOM = 31.4, 33.0

# Pedestal proportions per piece: plate (base) width, foot top width, collar ring width, body width at the collar.
PROPORTIONS = {
    "K": (28.0, 13.0, 16.0, 12.4),
    "Q": (27.0, 12.4, 15.4, 11.8),
    "R": (25.0, 12.4, 15.4, 12.6),
    "B": (24.0, 11.0, 14.0, 10.6),
    "N": (25.0, 12.4, 15.4, 14.6),
    "P": (21.0, 9.6, 12.6, 9.2),
}


@dataclass
class Drawing:
    """A piece being built: shapes bottom to top, a gold band (clipped to one shape), inner lines and an eye."""

    shapes: list[tuple[str, str]] = field(default_factory=list)  # (name, path)
    gold_shapes: set[str] = field(default_factory=set)
    lines: dict[str, str] = field(default_factory=dict)
    eye: tuple[float, float] | None = None


def pedestal(style: SetStyle, piece: str, d: Drawing) -> float:
    """Adds the plate, the foot and the collar ring; returns the y where the body starts."""
    plate_w, foot_top, ring_w, _ = PROPORTIONS[piece]
    if style.pedestal == "two_step":
        d.shapes.append(("plate", centered_rrect(plate_w, 40.5, 42.0, 0.6)))
        d.shapes.append(("step", centered_rrect(plate_w - 2.6, 38.9, 40.5, 0.6)))
        d.shapes.append(("foot", bell(plate_w - 5.0, 38.9, foot_top, RING_BOTTOM)))
        ring_top, ring_bottom = RING_TOP, RING_BOTTOM
        d.lines["step"] = hline(CX - plate_w / 2 + 1.6, CX + plate_w / 2 - 1.6, 40.5)
        d.lines["plate"] = hline(CX - plate_w / 2 + 1.2, CX + plate_w / 2 - 1.2, 41.25)
        d.lines["foot_arc"] = sag(foot_top / 2 + 1.6, 37.2, 0.4)
    else:
        d.shapes.append(("plate", centered_rrect(plate_w, 40.0, 42.0, 0.7)))
        if style.pedestal == "gold_collar":
            # E: the collar ring itself is the gold belt (y 34.0-36.2; the pawn's is thinner).
            ring_top, ring_bottom = (34.4, 36.2) if piece == "P" else (34.0, 36.2)
            d.shapes.append(("foot", bell(plate_w - 3.0, 40.0, foot_top, ring_bottom)))
            d.gold_shapes.add("collar")
        else:
            d.shapes.append(("foot", bell(plate_w - 3.0, 40.0, foot_top, RING_BOTTOM)))
            ring_top, ring_bottom = RING_TOP, RING_BOTTOM
        d.lines["plate"] = hline(CX - plate_w / 2 + 1.4, CX + plate_w / 2 - 1.4, 40.0)
        d.lines["step"] = d.lines["plate"]
        d.lines["foot_arc"] = sag(foot_top / 2 + 1.6, 37.6, 0.4)
    d.shapes.append(("collar", centered_rrect(ring_w, ring_top, ring_bottom)))
    d.lines["collar"] = hline(CX - ring_w / 2 + 1.0, CX + ring_w / 2 - 1.0, (ring_top + ring_bottom) / 2)
    return ring_top + 0.2


def king(top: float, base: float, d: Drawing) -> None:
    """Cross, cup crown flaring upwards, a ring under the crown and a tall body."""
    cross_bottom = top + 5.0
    crown_top, crown_bottom = cross_bottom, 15.4
    d.shapes.append(("body", column(PROPORTIONS["K"][3], base, 8.2, 17.0)))
    d.shapes.append(("ring", centered_rrect(13.6, crown_bottom, 17.2)))
    d.shapes.append(("crown", (
        f"M{_n(CX - 5.0)} {_n(crown_bottom)}C{_n(CX - 6.2)} {_n(crown_bottom - 2.6)} {_n(CX - 8.0)} {_n(crown_top + 3.4)} "
        f"{_n(CX - 7.8)} {_n(crown_top + 1.4)}Q{_n(CX - 7.6)} {_n(crown_top)} {_n(CX - 6.0)} {_n(crown_top)}"
        f"H{_n(CX + 6.0)}Q{_n(CX + 7.6)} {_n(crown_top)} {_n(CX + 7.8)} {_n(crown_top + 1.4)}"
        f"C{_n(CX + 8.0)} {_n(crown_top + 3.4)} {_n(CX + 6.2)} {_n(crown_bottom - 2.6)} {_n(CX + 5.0)} {_n(crown_bottom)}Z")))
    arm_top, arm_bottom = top + 1.3, top + 3.3  # a 2.0-thick crossbar, kept at 24 px
    stem, arm = 1.2, 3.6
    d.shapes.append(("cross", (
        f"M{_n(CX - stem)} {_n(top)}H{_n(CX + stem)}V{_n(arm_top)}H{_n(CX + arm)}V{_n(arm_bottom)}H{_n(CX + stem)}"
        f"V{_n(cross_bottom)}H{_n(CX - stem)}V{_n(arm_bottom)}H{_n(CX - arm)}V{_n(arm_top)}H{_n(CX - stem)}Z")))
    d.lines["king_center"] = f"M{_n(CX)} {_n(crown_top + 1.8)}V{_n(crown_bottom - 1.2)}"
    d.lines["crown_base"] = sag(5.4, crown_bottom - 1.1, 0.35)


def queen(top: float, base: float, d: Drawing) -> None:
    """Five-pointed crown opening like a fan, balls on the points, a ring and a body."""
    ball_r = 1.3
    tip = top + ball_r * 2 - 0.2  # the middle point sits just inside its ball
    crown_bottom = 16.4
    d.shapes.append(("body", column(PROPORTIONS["Q"][3], base, 7.6, 18.0)))
    d.shapes.append(("ring", centered_rrect(13.2, crown_bottom, 18.0)))
    xs = (-8.4, -4.3, 0.0, 4.3, 8.4)
    ys = (tip + 2.2, tip + 0.6, tip, tip + 0.6, tip + 2.2)
    valleys = ((-6.1, 12.9), (-2.15, 12.2), (2.15, 12.2), (6.1, 12.9))
    pts = [f"M{_n(CX - 5.2)} {_n(crown_bottom)}"]
    for i, (x, y) in enumerate(zip(xs, ys, strict=True)):
        pts.append(f"L{_n(CX + x)} {_n(y)}")
        if i < len(valleys):
            vx, vy = valleys[i]
            pts.append(f"L{_n(CX + vx)} {_n(vy)}")
    pts.append(f"L{_n(CX + 5.2)} {_n(crown_bottom)}Z")
    d.shapes.append(("crown", "".join(pts)))
    for x, y in zip(xs, ys, strict=True):
        cy = y - ball_r + 0.2
        d.shapes.append(("ball", f"M{_n(CX + x - ball_r)} {_n(cy)}a{_n(ball_r)} {_n(ball_r)} 0 1 0 {_n(ball_r * 2)} 0"
                                 f"a{_n(ball_r)} {_n(ball_r)} 0 1 0 {_n(-ball_r * 2)} 0Z"))
    d.lines["crown_base"] = sag(4.9, crown_bottom - 1.2, 0.35)


def rook(top: float, base: float, d: Drawing) -> None:
    """A tower: a wide top with three merlons, a sloped cornice and a straight massive body."""
    half, gap, depth = 7.6, 2.5, 2.4
    merlon = (half * 2 - gap * 2) / 3
    block_bottom = top + 4.7
    body_top = block_bottom + 2.3
    d.shapes.append(("body", column(PROPORTIONS["R"][3], base, 10.4, body_top, waist=0.3)))
    d.shapes.append(("cornice", f"M{_n(CX - half)} {_n(block_bottom)}H{_n(CX + half)}L{_n(CX + 5.2)} {_n(body_top)}"
                                f"H{_n(CX - 5.2)}Z"))
    x1 = CX - half + merlon
    x2 = x1 + gap
    x3 = CX + half - merlon - gap
    x4 = x3 + gap
    d.shapes.append(("top", (
        f"M{_n(CX - half)} {_n(block_bottom)}V{_n(top)}H{_n(x1)}V{_n(top + depth)}H{_n(x2)}V{_n(top)}H{_n(x3)}"
        f"V{_n(top + depth)}H{_n(x4)}V{_n(top)}H{_n(CX + half)}V{_n(block_bottom)}Z")))
    d.lines["cornice"] = hline(CX - half + 1.0, CX + half - 1.0, block_bottom - 1.0)


def bishop(top: float, base: float, d: Drawing) -> None:
    """A mitre with a small ball on top and a diagonal slit on the right, a narrow collar and a slim body."""
    ball_r = 1.2
    mitre_top = top + ball_r * 2 + 0.2
    mitre_bottom = 19.8
    d.shapes.append(("body", column(PROPORTIONS["B"][3], base, 6.0, 21.4)))
    d.shapes.append(("ring", centered_rrect(11.8, mitre_bottom, 21.5)))
    d.shapes.append(("mitre", (
        f"M{_n(CX - 3.6)} {_n(mitre_bottom)}C{_n(CX - 7.0)} {_n(mitre_bottom - 3.2)} {_n(CX - 6.0)} {_n(mitre_top + 3.4)} "
        f"{_n(CX)} {_n(mitre_top)}C{_n(CX + 6.0)} {_n(mitre_top + 3.4)} {_n(CX + 7.0)} {_n(mitre_bottom - 3.2)} "
        f"{_n(CX + 3.6)} {_n(mitre_bottom)}Z")))
    cy = top + ball_r
    d.shapes.append(("ball", f"M{_n(CX - ball_r)} {_n(cy)}a{_n(ball_r)} {_n(ball_r)} 0 1 0 {_n(ball_r * 2)} 0"
                             f"a{_n(ball_r)} {_n(ball_r)} 0 1 0 {_n(-ball_r * 2)} 0Z"))
    d.lines["head_ring"] = hline(CX - 3.8, CX + 3.8, mitre_bottom + 0.85)
    d.lines["slit"] = f"M{_n(CX + 3.9)} {_n(mitre_top + 3.0)}L{_n(CX + 0.6)} {_n(mitre_top + 7.0)}"


def knight(top: float, base: float, d: Drawing) -> None:
    """A clean profile facing left: pointed ear, smooth mane arc, soft muzzle, no nostril or mouth."""
    t = top
    head = (
        f"M15.4 {_n(base)}"
        f"C14.8 30.2 20.4 27.4 19.6 23.0"                    # front of the neck: an S down to the collar
        f"C17.4 23.2 13.8 24.0 11.6 23.3"                    # under the jaw towards the muzzle
        f"C9.9 22.7 9.3 20.8 10.1 19.8"                      # soft rounded muzzle
        f"C11.8 17.4 14.0 14.6 16.4 {_n(t + 4.2)}"           # the face up to the forehead
        f"L18.0 {_n(t)}"                                     # the ear tip
        f"L20.6 {_n(t + 2.6)}"                               # back of the ear
        f"C26.4 {_n(t + 2.4)} 32.0 {_n(t + 6.4)} 32.8 {_n(t + 12.0)}"  # crest of the mane
        f"C33.6 27.2 32.0 30.4 30.0 32.0"                    # the mane falling to the withers
        f"L31.2 32.6"                                        # the small flick at its end
        f"C30.4 33.2 29.8 33.6 29.6 {_n(base)}Z"
    )
    d.shapes.append(("head", head))
    d.lines["mane"] = (f"M21.6 {_n(t + 3.4)}C27.4 {_n(t + 4.4)} 30.6 {_n(t + 9.6)} 30.2 {_n(t + 15.6)}"
                       f"C29.9 27.4 29.0 29.6 28.0 31.0")
    d.lines["jaw"] = "M20.6 17.0C21.2 19.2 20.6 21.2 18.6 22.2"
    d.eye = (16.6, t + 7.3)


def pawn(top: float, base: float, d: Drawing) -> None:
    """A round head, a neat collar and a cone body."""
    r = 4.5
    cy = top + r
    ring_top = cy + r - 0.3
    d.shapes.append(("body", column(PROPORTIONS["P"][3], base, 5.6, ring_top + 1.4, waist=0.9)))
    d.shapes.append(("head_ring_shape", centered_rrect(12.4, ring_top, ring_top + 1.7)))
    d.shapes.append(("head", f"M{_n(CX - r)} {_n(cy)}a{_n(r)} {_n(r)} 0 1 0 {_n(r * 2)} 0a{_n(r)} {_n(r)} 0 1 0 "
                             f"{_n(-r * 2)} 0Z"))
    d.lines["head_ring"] = hline(CX - 4.0, CX + 4.0, ring_top + 0.8)


BUILDERS = {"K": king, "Q": queen, "R": rook, "B": bishop, "N": knight, "P": pawn}


def render(style: SetStyle, piece: str, white: bool) -> str:
    """One SVG file."""
    d = Drawing()
    base = pedestal(style, piece, d)
    BUILDERS[piece](style.heights[piece], base, d)
    if style.pedestal == "gold_collar" and piece == "Q":
        d.gold_shapes.add("ring")  # E: the queen's crown also stands on gold
    fill = style.fill_w if white else style.fill_b
    outline = style.line_w if white else style.line_b
    inner = style.line_w if white else style.inner_b
    names = (style.lines_w if white else style.lines_b)[piece]
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 45 45">']
    if style.halo and not white:
        # D: a faint light ring (0.75 outside the outline) keeps black pieces visible on dark squares.
        out.append(f'<g fill="none" stroke="{style.halo}" stroke-opacity=".35" stroke-width="{_n(style.stroke + 1.5)}" '
                   f'stroke-linejoin="round">' + "".join(f'<path d="{p}"/>' for _, p in d.shapes) + "</g>")
    out.append(f'<g stroke="{outline}" stroke-width="{_n(style.stroke)}" stroke-linejoin="round" stroke-linecap="round">')
    for name, path in d.shapes:
        if name == "ball":
            out.append(f'<path d="{path}" fill="{fill}" stroke-width="{_n(style.stroke * BALL_OUTLINE)}"/>')
        elif name in d.gold_shapes and style.gold:
            out.append(f'<path d="{path}" fill="{style.gold}" stroke-width="{_n(GOLD_OUTLINE)}"/>')
        else:
            out.append(f'<path d="{path}" fill="{fill}"/>')
        if style.belt and name == "foot":
            top, bottom = style.belt
            if piece == "P":
                top, bottom = top + 0.15, top + 1.65  # the pawn's belt is 1.5 thick
            # A unique id: previews inline many files in one page, where ids are shared.
            clip = f"belt-{style.key}-{'w' if white else 'b'}{piece}"
            out.append(f'<clipPath id="{clip}"><path d="{path}"/></clipPath>')
            out.append(f'<rect x="0" y="{_n(top)}" width="45" height="{_n(bottom - top)}" fill="{style.gold}" '
                       f'stroke="none" clip-path="url(#{clip})"/>')
            out.append(f'<path d="{path}" fill="none"/>')
    out.append("</g>")
    if names:
        out.append(f'<g fill="none" stroke="{inner}" stroke-width="{_n(style.inner)}" stroke-linecap="round">'
                   + "".join(f'<path d="{d.lines[n]}"/>' for n in names) + "</g>")
    if d.eye:
        x, y = d.eye
        eye = inner if not white else outline
        out.append(f'<ellipse cx="{_n(x)}" cy="{_n(y)}" rx=".95" ry=".55" transform="rotate(-28 {_n(x)} {_n(y)})" '
                   f'fill="{eye}"/>')
    out.append("</svg>")
    return "".join(out) + "\n"


def main() -> None:
    """Writes every set into drafts/<key>/."""
    for style in SETS:
        folder = DRAFTS / style.key
        folder.mkdir(parents=True, exist_ok=True)
        for piece in PIECES:
            for white in (True, False):
                name = f"{'w' if white else 'b'}{piece}.svg"
                (folder / name).write_text(render(style, piece, white), encoding="utf-8")
    print(f"{len(SETS) * 12} files in {DRAFTS}")


if __name__ == "__main__":
    main()
