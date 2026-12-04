# Piece-set design materials (task 36.13)

Source materials from the outside designer for Regence's own piece sets: sketches, specifications, references.
Nothing here ships to players. The site loads pieces only from `frontend/public/assets/pieces/`, and a set gets
there only after the owner picks it.

## How it works
1. The owner drops the designer's files into `inbox/`, one subfolder per batch or per set
   (for example `inbox/2026-12-05-classic/`), and tells the developer.
2. From these materials the developer generates the full sets: 12 SVG per set (`wK.svg` … `bP.svg`, 45×45 grid),
   and a preview page with every piece on light and dark squares at 24, 45 and 72 px. Generated drafts go to
   `drafts/<set-name>/`, the page to `drafts/preview.html`. Both are made by the scripts in `tools/`
   (`generate_drafts.py`, then `build_preview.py`, run from the repository root with `uv run python`).
3. The owner picks. Only the chosen set moves to `frontend/public/assets/pieces/<name>/`, with an entry in the
   piece registry and `ATTRIBUTION.md`, and a check by `tests/test_assets_licensing.py`.

## Rules for the files
- **Rights:** the owner is the designer of these sets (03.12.2026), so no transfer of rights is needed; the sets are
  "© Regence" in `ATTRIBUTION.md`. Only if an outside designer contributes a batch, put their written transfer of all
  rights next to it as `RIGHTS.md` or a PDF.
- **Language:** specifications and notes in English or Ukrainian. Russian must not appear anywhere in the
  repository, and `tests/test_language_policy.py` fails on it. Ask the designer to send texts in English or
  Ukrainian, or get them translated before committing.
- **Formats:** SVG, PDF, PNG, JPG, Markdown or TXT. Keep files under 20 MB each. Heavy working sources
  (PSD, AI, Figma exports over 20 MB) stay with the designer or in cloud storage; add only a link to them here.
- **No third-party sets:** no copies or traces of commercial or GPL/AGPL sets as references (task 36.3).
