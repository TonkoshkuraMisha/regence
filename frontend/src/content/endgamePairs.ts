// --- FILE: frontend/src/content/endgamePairs.ts ---
// Paired positions of the endgame trainer (task 53.2, owner decision of 25.12.2026): one ending from both sides - a
// position the stronger side wins and one of the same material where the weaker side holds the draw (content/endgames.json).
// After a solved exercise the trainer offers its pair, so rook endings, pawn endings and the unequal ones (queen against
// pawn, rook and bishop against rook, bishop endings) are learnt from both sides. A won position cannot be held by the
// weaker side against perfect play, so the pair is a second position rather than the first one turned round (except the
// short side, where who moves decides). The trainer's data test holds every pair to one material and opposite results,
// and to one structure - rook's pawns, bishop's pawns, bishops of one colour or of opposite colours - except the one
// difference a pair names as the thing it teaches (its third element, one of CONTRASTS).

/** The differences of structure a pair may teach: a rook's pawn, a bishop's pawn, the bishops' colours. */
export const CONTRASTS = ['rookPawn', 'bishopPawn', 'bishopColours'] as const;
export type Contrast = typeof CONTRASTS[number];

/**
 * [the exercise the stronger side wins, the exercise of the same material the weaker side holds, the difference of
 * structure that decides between them when there is one]; an exercise is in one pair at most.
 */
export const PAIRS: readonly (readonly [win: string, draw: string, contrast?: Contrast])[] = [
    // King and pawn: the key squares win - the opposition holds; the king on the sixth wins - except with a rook's pawn.
    ['kp_key_square', 'kp_opposition_def'],
    ['kp_sixth', 'rook_pawn_def', 'rookPawn'],
    // Rook and pawn against rook: Lucena - Philidor; the short side, one position with the other side to move; the rule of
    // five - the frontal defence it decides.
    ['lucena', 'philidor'],
    ['rook_short_side_win', 'rook_short_side_def'],
    ['rook_rule_of_five', 'rook_frontal_def'],
    // Queen against a pawn on the seventh: a centre pawn loses, a bishop's pawn draws by stalemate; a rook's pawn loses only
    // with the stronger king near.
    ['q_vs_d_pawn', 'q_vs_c_pawn_def', 'bishopPawn'],
    ['q_vs_a_pawn_king_near', 'q_vs_a_pawn_def'],
    // Rook and bishop against rook: the Philidor position wins - the Cochrane defence holds.
    ['rb_vs_r_philidor', 'rb_vs_r_cochrane_def'],
    // Bishop and pawn against bishop: with bishops of one colour Centurini's position wins, with bishops of opposite
    // colours the defence holds (the owner named the opposite-coloured bishops among the pairs, 25.12.2026).
    ['centurini', 'opposite_bishops_def', 'bishopColours'],
    // Bishops of one colour, both sides (task 53.5): with the defending king too far the bishop drives the other off its
    // diagonal - a king in front of the pawn, on a square of the other colour, holds.
    ['same_bishops_win', 'same_bishops_def'],
];

/** The exercise of the other side of an exercise's ending - its pair - or undefined when it has none. */
export function otherSide(id: string): string | undefined {
    const pair = PAIRS.find(([win, draw]) => win === id || draw === id);
    if (!pair) return undefined;
    return pair[0] === id ? pair[1] : pair[0];
}
