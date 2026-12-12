# How piece sets fill a square cell: the field, our sets, our drafts (task 36.13)

Measured on 04.12.2026 by `design/piece-sets/tools/measure_sets.py` (numbers: `metrics.csv` per piece, `sets.csv` per
set). Every image is drawn into a 240 px square the way a site draws it; our shipped sets include the board's
`scalePercent`. All values are shares of the square side (areas: of the square).

**The field** is 71 pictorial sets: 39 open sets of lichess (letter and blindfold sets left out) and 32 2D themes of
chess.com (measured only; the images stay in a local cache and are never committed). Both sites agree closely, so one
median is used. **Shipped** are our 9 pictorial sets as the board draws them now; **drafts** are the first D, E, F and
FE (before the redraw of 04.12, see the last section) at full scale. The four drafts share one skeleton, so their
geometry is the same. `sets.csv` and `metrics.csv` now hold the redrawn drafts.

## Results

| Metric (median) | Field | Shipped | Drafts | What it means |
|---|---|---|---|---|
| King height | 0.81 | 0.80 | **0.89** | drafts: the tallest king |
| Pawn height | 0.72 | 0.64 | **0.63** | drafts: a small pawn |
| Pawn / king | 0.88 | 0.80 | **0.71** | the field's pawn is almost as tall as the king |
| Widest piece | 0.83 | 0.75 | **0.66** | drafts are narrow |
| Silhouette area | 0.37 (p25-p75 0.33-0.40) | 0.37 | **0.28** | drafts look about a quarter smaller |
| Bottom margin | 0.09 | 0.10 | **0.05** | drafts stand on the edge of the cell |
| Centre of mass (from top) | 0.56 | 0.55 | **0.61** | drafts sit low and heavy |
| Dark ink of white pieces | 0.28 | 0.41 | **0.58** | drafts' white pieces are busy with lines |

Per piece (height / width / silhouette area):

| Piece | Field | Drafts |
|---|---|---|
| King | 0.81 / 0.78 / 0.41 | 0.89 / 0.66 / 0.30 |
| Queen | 0.80 / 0.81 / 0.45 | 0.84 / 0.63 / 0.30 |
| Rook | 0.74 / 0.62 / 0.35 | 0.73 / 0.59 / 0.27 |
| Bishop | 0.82 / 0.76 / 0.32 | 0.80 / 0.57 / 0.23 |
| Knight | 0.80 / 0.70 / 0.40 | 0.78 / 0.60 / 0.31 |
| Pawn | 0.72 / 0.53 / 0.22 | 0.63 / 0.50 / 0.18 |

## Why the drafts look small and broken on the square

1. **Drawn for a tall cell.** Height is at or above the field, width 15-25% below it (the queen 0.63 against 0.81,
   the bishop 0.57 against 0.76). On a square the empty sides are what the eye sees.
2. **A quarter less mass.** The silhouette covers 0.28 of the square against 0.37; the eye reads size by area, not by
   the king's height.
3. **A small pawn.** Pawns are half of the pieces on the board; at 0.71 of the king they shrink the whole position.
4. **Too many lines.** More than half of a white piece's ink is dark outline and detail (field 0.28), which also
   blurs at 24-45 px.
5. **Board scale on top.** Shipped, a set is drawn at 88-94% (`scalePercent`), shrinking everything by another 6-12%.

## Targets for the new set (drawn at `scalePercent` 100, the margins live inside the SVG)

| | King | Queen | Rook | Bishop | Knight | Pawn |
|---|---|---|---|---|---|---|
| Height | 0.82 | 0.80 | 0.74 | 0.80 | 0.79 | 0.71 |
| Width | 0.78 | 0.82 | 0.64 | 0.74 | 0.72 | 0.54 |

- Silhouette area 0.38-0.40 per set (the upper half of the field: pieces read large without crowding the cell).
- One baseline: bottom margin 0.08-0.09 for every piece; centre of mass 0.55-0.57.
- Pawn to king 0.86-0.88.
- Dark ink of white pieces at most 0.40: one outline weight, few inner lines; check at 24, 45 and 72 px. (The field
  median of 0.28 is pulled down by shaded sets; outlined sets such as cburnett sit at 0.38-0.40.)
- The new set is measured with the same tool and must land inside the field's p25-p75 on every row above.

## After the redraw (04.12.2026)

The owner accepted the targets and asked for F first, then the rest. `tools/generate_drafts.py` now draws all four
sets on the square geometry (`BASE_Y`, `TOPS`, `PROPORTIONS`; outline 1.2 instead of 1.5-1.6); each set keeps its
pedestal, palette, gold and inner lines.

| Metric | Field | First drafts | F, FE | E | D |
|---|---|---|---|---|---|
| King height | 0.81 | 0.89 | 0.83 | 0.83 | 0.83 |
| Pawn / king | 0.88 | 0.71 | 0.87 | 0.87 | 0.87 |
| Widest piece | 0.83 | 0.66 | 0.83 | 0.83 | 0.83 |
| Silhouette area | 0.37 | 0.28 | 0.37 | 0.36 | 0.37 |
| Bottom margin | 0.09 | 0.05 | 0.08 | 0.08 | 0.08 |
| Centre of mass | 0.56 | 0.61 | 0.57 | 0.57 | 0.57 |
| Dark ink of white pieces | 0.28 | 0.58 | 0.42 | 0.42 | 0.46 |

Every piece is within 0.01 of its height and width target. The silhouette area is inside the field's p25-p75 but
below the 0.38-0.40 aim (king 0.39, queen 0.43, bishop 0.31); the next pass, after the owner looks at the pieces,
can add mass to those three. Board: the chosen set ships with `scalePercent` 100.
