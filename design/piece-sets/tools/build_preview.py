# --- FILE: design/piece-sets/tools/build_preview.py ---
"""
Builds design/piece-sets/drafts/preview.html: the owner's page for choosing a piece set (task 36.13).

For every draft set (drafts/<key>/, made by generate_drafts.py) the page shows the starting position on a walnut board
and all 12 pieces at 24, 45 and 72 px on five board themes of the site (colours from
frontend/src/config/boardAppearance.ts). Every SVG is embedded once as a CSS background (a data URI), so the page stays
small however many squares use it. Ukrainian text: the page is for the owner.

Run from the repository root after generate_drafts.py: uv run python design/piece-sets/tools/build_preview.py
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
DRAFTS = ROOT / "drafts"

# Sets in the order of the specifications, with the owner-facing name and character (from inbox/regence_*.md).
SETS = (
    ("fe-regence-signature", "F+E", "Regence Signature",
     "Рекомендований: чисті лінії F і один тонкий золотий поясок на постаменті з E."),
    ("f-noble-minimal", "F", "Шляхетний мінімалізм",
     "Найспокійніший: лише чисті дуги, 2–3 світлі лінії на чорних, найкраща читабельність на 24 px."),
    ("e-amber-club", "E", "Бурштиновий клуб",
     "Фірмовий клубний: золотий комірець на кожній фігурі, у ферзя золота й основа корони."),
    ("d-paris-classic", "D", "Паризька класика",
     "Салонний Стаунтон: двоступеневий постамент, тонший контур, світлий ореол навколо чорних."),
)
# Board themes of the site: id, Ukrainian name, light square, dark square.
THEMES = (
    ("walnut", "Горіх", "#DFC8A2", "#966C46"),
    ("maple", "Клен", "#F0D9B5", "#B58863"),
    ("tournament", "Турнірна", "#EBECD0", "#739552"),
    ("slate", "Сланець", "#DEE3E6", "#788A94"),
    ("ebony", "Чорне дерево", "#C9B79C", "#3E2E25"),
)
SIZES = (24, 45, 72)
# A strip wider than this (all 12 pieces in one row) is split into the white and the black row.
STRIP_MAX_PX = 600
CODES = [f"{side}{piece}" for side in "wb" for piece in "KQRBNP"]
BACK_RANK = "RNBQKBNR"


def piece_css() -> str:
    """One CSS class per set and piece, holding the SVG as a data URI."""
    rules = []
    for key, *_ in SETS:
        for code in CODES:
            svg = (DRAFTS / key / f"{code}.svg").read_text(encoding="utf-8").strip()
            rules.append(f'.{key} .{code}{{background-image:url("data:image/svg+xml,{quote(svg, safe=":/=\' ")}")}}')
    return "\n".join(rules)


def board(light: str, dark: str) -> str:
    """The starting position, a1 at the bottom left."""
    cells = []
    for rank in range(8, 0, -1):
        for file in range(8):
            colour = dark if (rank + file) % 2 == 1 else light  # a1 is a dark square
            code = ""
            if rank in (1, 8):
                code = ("w" if rank == 1 else "b") + BACK_RANK[file]
            elif rank in (2, 7):
                code = ("w" if rank == 2 else "b") + "P"
            attr = f' class="{code}"' if code else ""
            cells.append(f'<i style="background-color:{colour}"{attr}></i>')
    return f'<div class="board" role="img" aria-label="Стартова позиція">{"".join(cells)}</div>'


def strip(size: int, light: str, dark: str) -> str:
    """All 12 pieces at one size on alternating squares."""
    cells = "".join(f'<i class="{code}" style="width:{size}px;height:{size}px;background-color:'
                    f'{light if i % 2 == 0 else dark}"></i>' for i, code in enumerate(CODES))
    # The largest size breaks into two rows of six (white above black) instead of a ragged wrap.
    limit = f' style="max-width:{size * 6}px"' if size * 12 > STRIP_MAX_PX else ""
    return f'<div class="strip"{limit}>{cells}</div>'


def section(key: str, letter: str, name: str, about: str) -> str:
    """One set: the board and the size table."""
    rows = []
    for _, theme, light, dark in THEMES:
        sizes = "".join(f'<div class="cell"><span class="size">{size} px</span>{strip(size, light, dark)}</div>'
                        for size in SIZES)
        rows.append(f'<div class="theme"><h4>{theme}</h4><div class="sizes">{sizes}</div></div>')
    return (f'<section class="set {key}" id="{key}"><header><span class="letter">{letter}</span>'
            f'<div><h2>{name}</h2><p>{about}</p></div></header>'
            f'<div class="layout">{board(THEMES[0][2], THEMES[0][3])}<div class="themes">{"".join(rows)}</div></div>'
            f'</section>')


PAGE = """<title>Набори фігур Regence</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@600;700&family=Manrope:wght@400;600&display=swap">
<style>
/* Layout: one column of sets, each a walnut board beside its size table, the site's own dark-wood look. */
:root {
  --bg: #17100A; --panel: #22180F; --line: #4A3420; --fg: #EFE4D0; --muted: #B9A584; --gold: #C69B4B;
  --display: "Cormorant Garamond", Georgia, serif; --body: Manrope, system-ui, sans-serif;
  color-scheme: dark;
}
body { background: var(--bg); color: var(--fg); font: 15px/1.55 var(--body);
  padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px));
  padding-block: 28px 48px; }
main { max-width: 1180px; margin: 0 auto; display: grid; gap: 28px; }
h1, h2 { font-family: var(--display); font-weight: 700; text-wrap: balance; margin: 0; letter-spacing: .01em; }
h1 { font-size: clamp(30px, 5vw, 44px); }
h2 { font-size: 28px; }
h4 { margin: 0 0 6px; font: 600 12px var(--body); letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
p { margin: 0; max-width: 65ch; }
.intro { display: grid; gap: 10px; }
.intro p { color: var(--muted); }
.ask { color: var(--fg); border-left: 3px solid var(--gold); padding-left: 12px; }
.jump { display: flex; flex-wrap: wrap; gap: 8px; }
.jump a { color: var(--fg); text-decoration: none; border: 1px solid var(--line); border-radius: 999px; padding: 4px 12px; }
.jump a:hover, .jump a:focus-visible { border-color: var(--gold); outline: none; }
.set { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 20px; display: grid; gap: 16px; }
.set header { display: flex; gap: 14px; align-items: center; }
.set header p { color: var(--muted); }
.letter { font: 700 22px var(--display); color: var(--bg); background: var(--gold); border-radius: 8px; min-width: 48px;
  height: 48px; display: grid; place-items: center; padding: 0 6px; }
.layout { display: grid; grid-template-columns: minmax(0, 360px) minmax(0, 1fr); gap: 24px; align-items: start; }
.board { display: grid; grid-template-columns: repeat(8, 1fr); width: 100%; max-width: 360px; aspect-ratio: 1;
  border: 3px solid #3A2614; border-radius: 4px; }
.board i, .strip i { display: block; background-size: contain; background-repeat: no-repeat; background-position: center; }
.themes { display: grid; gap: 14px; min-width: 0; }
.sizes { display: grid; gap: 6px; }
.cell { display: flex; align-items: center; gap: 10px; }
.size { font: 600 11px var(--body); color: var(--muted); min-width: 40px; font-variant-numeric: tabular-nums; }
.strip { display: flex; flex-wrap: wrap; min-width: 0; }
.cell { min-width: 0; }
@media (max-width: 860px) { .layout { grid-template-columns: minmax(0, 1fr); } }
PIECES
</style>
<main>
  <div class="intro">
    <h1>Набори фігур Regence</h1>
    <p>Чотири чернетки за вашими специфікаціями з <code>design/piece-sets/inbox/</code>: кожна — 12 SVG у сітці 45×45,
    база на одній лінії, висоти фігур за таблицями специфікацій. Нижче — стартова позиція й усі фігури в розмірах
    нотації (24 px), дошки (45 px) і великого екрана (72 px) на п'яти темах сайту.</p>
    <p class="ask">Відповідь: літера набору (F+E, F, E або D) і, якщо треба, правки: «F+E, але кінь ширший».
    Обраний набір доведу до чистового й поставлю на сайт.</p>
    <nav class="jump" aria-label="Набори">LINKS</nav>
  </div>
  SECTIONS
</main>
"""


def main() -> None:
    """Writes drafts/preview.html."""
    links = "".join(f'<a href="#{key}">{letter} · {name}</a>' for key, letter, name, _ in SETS)
    html = (PAGE.replace("PIECES", piece_css()).replace("LINKS", links)
            .replace("SECTIONS", "\n".join(section(*s) for s in SETS)))
    out = DRAFTS / "preview.html"
    out.write_text(html, encoding="utf-8")
    print(f"{out} ({out.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
