# Task 39.183: before/after shots

The UI stand (`frontend/scripts/ui-stand.mjs`) in Chrome at the real 1.25 scale; before = `dev` ce714854, after = branch `fix/card-button-in-heading-39.183`.

- `puzzles-before.png` / `puzzles-after.png`: the puzzle hub (`--idle --path /puzzles --full`). Identical pixel for pixel.
- `newgame-before.png` / `newgame-after.png`: the "New game" window (`--idle --click new-game-open`). Identical pixel for pixel.
- `focus-hover-before-left-after-right.png`: the "A bot" card.
  - Top row: with keyboard focus (Tab).
  - Bottom row: under the mouse.
  - Before on the left, after on the right; identical pixel for pixel.
  - The focused control's name was the whole card's text before ("A botHistorical masters, ..."); after, it is "A bot".
