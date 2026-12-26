// --- FILE: frontend/src/components/ui/AnswerMark.tsx ---
// A right/wrong mark that does not rely on colour (task 49.6, colour blindness; WCAG 1.4.1 "Use of colour"). A quiz button,
// an answer option or a feedback line that turns green or red also shows a tick or a cross, so a player who cannot tell red
// from green still sees which answer was right. The glyphs are one constant (VERDICT_GLYPH), shared with the puzzle board's
// square mark and the puzzle history (components/puzzles). The mark is aria-hidden: a screen reader already has the option's
// own text and, where the caller shows one, its verdict in words (a lesson's feedback line, a quiz's explanation or score),
// so the glyph is not read out as a stray symbol. No data or network.

/** A verdict an answer can show: the right answer, or the player's wrong pick. */
export type AnswerVerdict = 'right' | 'wrong';

/** The sign of each verdict, the same everywhere on the site. */
export const VERDICT_GLYPH: Record<AnswerVerdict, string> = {right: '✓', wrong: '✗'};

/**
 * The verdict an option shows once the player has picked (picked null or undefined: nothing yet): the right answer gets
 * "right" whichever option was picked, the player's own wrong pick gets "wrong", every other option nothing.
 */
export function verdictOf<T>(option: T, answer: T, picked: T | null | undefined): AnswerVerdict | null {
    if (picked === null || picked === undefined) return null;
    if (option === answer) return 'right';
    return option === picked ? 'wrong' : null;
}

/** The mark before an answer's text; nothing for a null verdict. */
export function AnswerMark({verdict}: { verdict: AnswerVerdict | null }) {
    if (!verdict) return null;
    return <span aria-hidden="true" data-testid={`answer-mark-${verdict}`} className="font-bold mr-1.5">{VERDICT_GLYPH[verdict]}</span>;
}
