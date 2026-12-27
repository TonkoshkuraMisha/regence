// --- FILE: frontend/src/components/ui/squareMarks.ts ---
// The marks a board draws on a square, one source for the boards a player plays on and the position diagrams that
// preview them, so a preview marks a square exactly as the drill's own board does (task 48.31, step 7, after the
// independent review): a tint over the whole square (the highlighted squares of puzzles/PuzzleBoard.tsx: the piece to
// move, a quiz's square) and a round dot (the square a coordinate drill asks about, trainers/CoordinateGames.tsx). A
// board draws its pieces over these marks. Tailwind finds class names in the source, so each stays one whole literal.

/** A tint over the whole square. */
export const SQUARE_TINT_CLASS = 'absolute inset-0 bg-sky-400/40';

/** A round dot in the middle of the square. */
export const SQUARE_DOT_CLASS = 'absolute inset-[12%] rounded-full bg-amber-400/80';
