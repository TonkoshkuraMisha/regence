// "Must-know positions" of the endgame (task 27.9): three tiers from the exercises of trainer 14.4 (content/endgames.json),
// each verified by endgame tablebases. The "mastered" mark is a completed exercise (record endgame-<id>).
// The tiers sit in the Big course as modules E2.4, E3.5 and E5.3. Within a tier the order is mates, pawn endings, rook
// endings, then the rest (task 53.2; the trainer's data test holds it).

export const MUST_KNOW: readonly (readonly string[])[] = [
    // I - level 2: elementary mates, king and pawn, opposition, rook pawn, queen versus pawn.
    ['kq_center', 'kr_edge', 'square_win', 'kp_key_square', 'kp_sixth', 'kp_opposition_def', 'rook_pawn_def', 'q_vs_pawn'],
    // II - level 3: two bishops, two pawns, Lucena, Philidor, rook behind a passed pawn, rook versus pawn, "wrong" bishop,
    // queen versus pawn on the c- and a-file.
    ['bb_center', 'two_pawns', 'lucena', 'philidor', 'rook_behind_pawn', 'rook_vs_pawn', 'wrong_bishop', 'q_vs_c_pawn_def',
        'q_vs_a_pawn_def'],
    // III - level 5: bishop and knight, Vancura, queen versus rook and knight, defences against a rook, opposite-coloured bishops.
    ['bn_corner', 'vancura', 'q_vs_rook', 'q_vs_knight', 'rook_vs_bishop_def', 'rook_vs_knight_def', 'opposite_bishops_def'],
];

// The minimum every player needs (task 53.2): simple mates, the rule of the square, key squares and opposition, the Lucena
// and Philidor positions - marked "Essential" in the trainer's catalogue, all of them must-know positions.
export const MINIMUM: readonly string[] = ['kq_center', 'kr_edge', 'square_win', 'kp_key_square', 'kp_opposition_def', 'lucena', 'philidor'];

// Studies (27.9) - only by long-dead composers, each with an entry in ATTRIBUTION.md; course module E4.4.
export const STUDIES: readonly string[] = [
    'study_saavedra', 'study_reti', 'study_kling_horwitz', 'study_troitzky_1909', 'study_grigoriev_1928',
    'study_grigoriev_1930', 'study_grigoriev_1936', 'study_grigoriev_1936_draw',
];
