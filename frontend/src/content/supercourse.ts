// Big course (task 27.6, docs/RESEARCH.md#the-big-course-a-single-study-program-design-15112026): levels 0-5 by rank x branches T/M/E/S/O/C/G, modules with
// stable codes and step cells. A step leads to a ready section (the same exercises as programs 22.3); a module
// without steps is a placeholder in the frame for future content (not shown to the player, visible in "coverage" mode).
// Cell status (moduleStatus): ready - has ready steps, the player sees them; draft - has only work-in-progress steps (field
// draft: added by the author but not verified; not visible to the player, marked in the frame); empty - nothing. Course coverage for
// the author - coverage(): how many modules of each status per level and branch.
// Module names live in the i18n catalogs: supercourse.modules.<code, dot replaced by "_">.
// A "game with stops" step is one master game of the classics collection (game(id)), picked where its own intro names the
// module's idea: rooks on an open file, a weakened king, a pawn storm, steady positional play; for S2.2-S2.4 the game was
// found by scripts/dev/theme_games.py - the mentor's own rule (outpost, bad bishop, isolated pawn) holds for most of it;
// likewise the uncastled-king games of O1.1 (a demo) and M2.3 (king_center), and the closed, open and mobile centre of
// S2.5 (pawn_structures.center_type) and the miniatures of G1.1 (games of up to 25 moves ending in mate).
// A "demo" step (demo(id)) is the same game shown without questions - moves with the coach's comments - for levels
// where "what would you play?" is too early.

import type {Activity} from './programs';
import {MUST_KNOW, STUDIES} from './mustKnow';

export const BRANCHES = ['T', 'M', 'E', 'S', 'O', 'C', 'G'] as const;  // tactics, mate, endgame, strategy, opening, calculation, games
export type Branch = typeof BRANCHES[number];

export interface CourseModule {
    code: string;
    level: number;
    branch: Branch;
    /** Ready steps: the player sees them. */
    steps: Activity[];
    /** Work-in-progress steps: added by the author but not verified - not visible to the player, shown in the frame with a mark. */
    draft?: Activity[];
}

/** Course cell status: ready, in progress, empty. */
export type ModuleStatus = 'ready' | 'draft' | 'empty';
export const MODULE_STATUSES: ModuleStatus[] = ['ready', 'draft', 'empty'];

const b = (id: string): Activity => ({kind: 'basics', id});
const l = (id: string): Activity => ({kind: 'lesson', id});
const m = (id: string): Activity => ({kind: 'mates', id});
const e = (id: string): Activity => ({kind: 'endgame', id});
const th = (id: string): Activity => ({kind: 'theme', id});
const tr = (id: string): Activity => ({kind: 'trainer', id});
const mini = (id: string): Activity => ({kind: 'mini', id});
const ex = (id: string): Activity => ({kind: 'exam', id});
const lib = (structure: string): Activity => ({kind: 'library', structure});
const games = (moves: string): Activity => ({kind: 'library', moves});
const REPERTOIRE: Activity = {kind: 'repertoire'};
const CLASSICS: Activity = {kind: 'classics'};
// One master game with "what would you play?" stops (14.7): the game itself shows the module's idea in a real fight.
const game = (id: string): Activity => ({kind: 'classics', id});
const demo = (id: string): Activity => ({kind: 'classics', id, demo: true});
const GUESS: Activity = {kind: 'guess'};

function mod(code: string, branch: Branch, steps: Activity[] = [], draft: Activity[] = []): CourseModule {
    return {code, level: Number(code.slice(1).split('.')[0]), branch, steps, ...(draft.length ? {draft} : {})};
}

export const COURSE: CourseModule[] = [
    // --- Level 0. Basics ---
    mod('T0.0', 'T', [b('rook'), b('bishop'), b('queen'), b('knight'), b('kingPawn'), b('capture')]),
    mod('T0.1', 'T', [b('checkMate')]),
    mod('M0.1', 'M', [b('checkMate'), m('back_rank_mate')]),
    mod('E0.1', 'E', [e('kq_center'), e('kq_far'), e('kr_edge'), e('kr_center')]),
    mod('T0.2', 'T', [l('tactics-hanging-pieces'), th('hanging_piece')]),
    mod('O0.1', 'O', [b('special'), th('early_queen')]),
    mod('G0.1', 'G', [mini('pawn_war'), mini('king_pawns'), mini('capture_flag')]),
    mod('X0', 'G', [ex('level0')]),
    // --- Level 1. Beginner ---
    mod('T1.1', 'T', [l('tactics-double-attack'), th('fork'), th('fork_knight'), th('fork_pawn')]),
    mod('T1.2', 'T', [l('tactics-pin'), th('pin')]),
    mod('T1.3', 'T', [l('tactics-discovered-attack'), th('discovered_attack'), th('discovered_check')]),
    mod('T1.4', 'T', [l('tactics-skewer'), th('skewer')]),
    mod('T1.5', 'T', [l('tactics-find-threat'), th('find_the_threat'), th('defensive_move')]),
    mod('M1.1', 'M', [l('king-mate-in-one-two'), th('back_rank_mate')]),
    mod('M1.2', 'M', [l('king-back-rank'), m('back_rank_mate'), l('king-smothered-mate'), m('smothered_mate')]),
    mod('M1.3', 'M', [l('king-f7-weakness'), th('f7_f2_attack')]),
    mod('E1.1', 'E', [l('endgame-square'), e('square_win'), e('square_race'), e('kp_key_square'), l('endgame-opposition'), e('kp_opposition_def')]),
    mod('E1.2', 'E', [l('endgame-queen-vs-pawn'), e('q_vs_pawn')]),
    mod('E1.3', 'E', [l('endgame-simplify'), l('endgame-active-king')]),
    mod('O1.1', 'O', [l('opening-development'), th('development_lag'), demo('kasparov-seirawan-1996')]),
    mod('O1.2', 'O', [l('opening-traps'), th('opening_trap'), th('trap_scholars_mate'), th('trap_noahs_ark')]),
    mod('O1.3', 'O', [REPERTOIRE]),
    mod('C1.1', 'C', [l('calc-board-coordinates'), tr('coord_find'), tr('coord_name'), tr('coord_color'), tr('quiet_path')]),
    mod('C1.2', 'C', [l('calc-checks-captures-threats'), tr('calc_checks')]),
    mod('C1.3', 'C', [l('calc-distance-routes'), tr('calc_distance'), tr('knight_route')]),
    mod('G1.1', 'G', [tr('miniatures'), demo('kasparov-timman-1995'), demo('kostic-keres-1937'), game('korchnoi-solak-2002')]),
    mod('X1', 'G', [ex('level1')]),
    // --- Level 2. Class IV-III ---
    mod('T2.1', 'T', [l('tactics-double-check'), th('double_check'), th('windmill')]),
    mod('T2.2', 'T', [l('tactics-intermezzo'), th('intermezzo')]),
    mod('T2.3', 'T', [l('tactics-x-ray'), th('x_ray'), th('battery')]),
    mod('T2.4', 'T', [l('tactics-deflection'), th('deflection')]),
    mod('T2.5', 'T', [l('tactics-decoy'), th('decoy')]),
    mod('T2.6', 'T', [l('tactics-remove-defender'), th('remove_defender'), th('overload')]),
    mod('T2.7', 'T', [l('tactics-unstoppable-threat'), th('counterattack'), th('unstoppable_threat')]),
    mod('T2.8', 'T', [l('tactics-tempo-gain'), th('tempo_gain'), l('tactics-seventh-rank'), th('seventh_rank')]),
    mod('T2.9', 'T', [l('tactics-trapped-piece'), th('trapped_piece'), th('domination')]),
    mod('T2.10', 'T', [l('tactics-pawn-breakthrough'), th('pawn_breakthrough'), th('promotion'), th('underpromotion'), th('advanced_pawn')]),
    mod('M2.1', 'M', [l('king-mating-patterns'), m('anastasia_mate'), m('arabian_mate'), m('boden_mate'), m('double_bishop_mate'), m('epaulette_mate'), m('hook_mate')]),
    mod('M2.2', 'M', [l('king-rook-knight-mates'), l('king-bishop-mates')]),
    mod('M2.3', 'M', [l('king-exposed'), th('exposed_king'), game('konstantinopolsky-smyslov-1945'), game('tal-mikhalchishin-1978')]),
    mod('E2.1', 'E', [l('endgame-key-squares'), th('triangulation'), th('outflanking'), th('shouldering'), e('two_pawns'), e('two_pawns_connected')]),
    mod('E2.2', 'E', [l('endgame-lucena'), e('lucena'), e('philidor'), th('rook_behind_passer')]),
    mod('E2.3', 'E', [l('endgame-wrong-bishop'), e('wrong_bishop'), e('rook_pawn_def')]),
    mod('E2.4', 'E', MUST_KNOW[0].map(e)),
    mod('S2.1', 'S', [l('strategy-open-file'), th('open_file'), th('seventh_rank'), game('tolush-keres-1947')]),
    mod('S2.2', 'S', [l('strategy-outpost'), th('outpost'), game('spassky-petrosian-1969')]),
    mod('S2.3', 'S', [l('strategy-bad-bishop'), th('bad_bishop'), game('petrosian-nikolaevsky-1957')]),
    mod('S2.4', 'S', [l('strategy-weak-squares'), th('weak_squares'), th('isolated_pawn'), game('spassky-guimard-1962')]),
    mod('S2.5', 'S', [game('keres-botvinnik-1948'), game('geller-lipnitsky-1950'), game('tolush-smyslov-1952'),
        lib('symmetry'), lib('french_chain'), lib('kid_chain'), tr('structure_quiz')]),
    mod('O2.1', 'O', [REPERTOIRE]),
    mod('O2.2', 'O', [REPERTOIRE]),
    mod('C2.1', 'C', [l('calc-blindfold'), tr('blind_move'), tr('blind_where')]),
    mod('C2.2', 'C', [l('calc-exchange'), tr('calc_exchange')]),
    mod('C2.3', 'C', [l('calc-candidate-moves'), th('candidate_moves')]),
    mod('G2.1', 'G', [game('rubinstein-chigorin-1906'), game('reti-rubinstein-1928'), CLASSICS]),
    mod('G2.2', 'G', [GUESS]),
    mod('G2.3', 'G', [{kind: 'library'}]),
    mod('X2', 'G', [ex('level2')]),
    // --- Level 3. Class III-II ---
    mod('T3.1', 'T', [l('tactics-clearance'), th('clearance')]),
    mod('T3.2', 'T', [l('tactics-square-conquest'), th('remove_defender'), th('decoy')]),
    mod('T3.3', 'T', [l('tactics-clearance'), th('clearance')]),
    mod('T3.4', 'T', [l('tactics-interference'), th('interference')]),
    mod('T3.5', 'T', [l('tactics-blockade'), th('blockade')]),
    mod('T3.6', 'T', [l('tactics-quiet-move'), th('quiet_move')]),
    mod('T3.7', 'T', [l('tactics-combination'), th('combination')]),
    mod('T3.8', 'T', [l('tactics-save-the-game'), th('equality'), th('save_by_perpetual'), th('save_by_stalemate'), th('perpetual_check'), th('stalemate_trick'), th('fortress'), th('desperado')]),
    mod('M3.1', 'M', [l('king-greek-gift'), th('greek_gift'), th('double_bishop_sacrifice')]),
    mod('M3.2', 'M', [l('king-storm-and-lift'), th('pawn_storm'), th('rook_lift'), game('kagan-petrosian-1979')]),
    mod('M3.3', 'M', [l('king-flank-pawn-attack'), th('kingside_attack'), th('queenside_attack')]),
    mod('M3.4', 'M', [l('tactics-sacrifice-for-mate'), th('sacrifice')]),
    mod('E3.1', 'E', [l('endgame-bishop-vs-knight'), e('bishop_vs_knight')]),
    mod('E3.2', 'E', [l('endgame-opposite-bishops'), e('opposite_bishops_def')]),
    mod('E3.3', 'E', [l('endgame-queen-checks'), e('q_vs_knight'), e('q_vs_rook')]),
    mod('E3.4', 'E', [l('endgame-rook-vs-pawn'), e('rook_vs_pawn'), l('endgame-passed-pawn')]),
    mod('E3.5', 'E', MUST_KNOW[1].map(e)),
    mod('S3.1', 'S', [l('structure-spanish'), lib('spanish')]),
    mod('S3.2', 'S', [l('structure-french-chain'), lib('french_chain')]),
    mod('S3.3', 'S', [l('structure-symmetry'), lib('symmetry')]),
    mod('S3.4', 'S', [l('structure-french-exchange'), lib('french_exchange')]),
    mod('S3.5', 'S', [l('structure-saw'), lib('saw')]),
    mod('S3.6', 'S', [l('structure-maroczy'), lib('maroczy')]),
    mod('S3.7', 'S', [l('structure-isolated-pawn'), th('isolated_pawn'), lib('isolated_pawn')]),
    mod('S3.10', 'S', [l('strategy-recognise-structures'), tr('structure_quiz'), tr('plan_quiz')]),
    mod('S3.8', 'S', [l('strategy-centralisation'), th('blockade'), th('overprotection'), th('centralization'), th('pawn_chain')]),
    mod('S3.9', 'S', [l('structure-carlsbad'), th('minority_attack'), th('bishop_pair')]),
    mod('O3.1', 'O', [l('opening-closed-breaks'), REPERTOIRE]),
    mod('O3.2', 'O', [l('opening-sicilian-ideas'), games('e2e4 c7c5'), lib('maroczy'), lib('hedgehog'), REPERTOIRE]),
    mod('O3.3', 'O', [l('opening-repertoire-growth'), REPERTOIRE]),
    mod('C3.1', 'C', [l('calc-long-lines'), th('long_calculation')]),
    mod('C3.2', 'C', [l('calc-forcing-variations'), tr('calc_checks'), tr('calc_square')]),
    mod('C3.3', 'C', [l('calc-visualising-lines'), tr('blind_move'), tr('memory_game')]),
    mod('G3.1', 'G', [{kind: 'library'}]),
    mod('X3', 'G', [ex('level3')]),
    // --- Level 4. Class II-I ---
    mod('T4.1', 'T', [l('tactics-forcing-line'), th('combination'), th('long_calculation')]),
    mod('T4.2', 'T', [l('tactics-promotion'), th('promotion'), th('pawn_race')]),
    mod('T4.3', 'T', [l('tactics-defence'), th('defensive_move'), th('blunder_check')]),
    mod('M4.1', 'M', [l('king-center-hunt'), th('exposed_king')]),
    mod('M4.2', 'M', [l('king-kingside-attack'), th('kingside_attack')]),
    mod('M4.3', 'M', [l('king-defence-counterattack'), th('counterattack')]),
    mod('E4.1', 'E', [l('endgame-active-king')]),
    mod('E4.2', 'E', [l('endgame-transition'), th('exchange_choice')]),
    mod('E4.3', 'E', [l('endgame-rook-vs-minor'), e('rook_vs_bishop_def'), e('rook_vs_knight_def'), e('q_vs_rook')]),
    mod('E4.4', 'E', [l('endgame-studies'), ...STUDIES.map(e)]),
    mod('S4.1', 'S', [l('structure-hanging-pawns'), lib('hanging_pawns')]),
    mod('S4.2', 'S', [l('structure-carlsbad'), lib('carlsbad')]),
    mod('S4.3', 'S', [l('structure-stonewall'), lib('stonewall')]),
    mod('S4.4', 'S', [l('structure-kid-chain'), lib('kid_chain')]),
    mod('S4.5', 'S', [l('structure-wedge'), lib('wedge')]),
    mod('S4.6', 'S', [l('structure-modern-benoni'), lib('modern_benoni')]),
    mod('S4.7', 'S', [l('structure-hedgehog'), lib('hedgehog')]),
    mod('S4.8', 'S', [l('strategy-restriction'), th('restriction')]),
    mod('S4.9', 'S', [l('strategy-worst-piece'), th('piece_improvement'), th('prophylaxis')]),
    mod('S4.10', 'S', [l('strategy-exchange-choice'), th('exchange_choice')]),
    mod('S4.11', 'S', [l('strategy-planning'), tr('plan_quiz'), tr('position_plan')]),
    mod('O4.1', 'O', [l('opening-to-middlegame'), tr('plan_quiz'), tr('structure_quiz'), lib('isolated_pawn')]),
    mod('O4.2', 'O', [l('opening-starter-repertoires'), REPERTOIRE]),
    mod('C4.1', 'C', [l('calc-technique'), tr('calc_eval')]),
    mod('C4.2', 'C', [l('calc-compare-moves'), tr('calc_compare')]),
    mod('G4.1', 'G', [{kind: 'library'}]),
    mod('G4.2', 'G', [l('tactics-working-on-mistakes'), {kind: 'workout'}]),
    mod('X4', 'G', [ex('level4')]),
    // --- Level 5. Class I - candidate master ---
    mod('T5.1', 'T', [l('tactics-deep-combination'), th('combination')]),
    mod('T5.2', 'T', [l('tactics-hidden-defence'), th('equality'), th('fortress'), e('fortress_q_vs_rook'), e('fortress_opposite_bishops'), th('save_by_perpetual')]),
    mod('M5.1', 'M', [l('tactics-master-sacrifice'), th('sacrifice')]),
    mod('E5.1', 'E', [l('endgame-rook-forcing'), e('vancura'), e('lucena'), e('philidor'), th('philidor_position'), th('rook_behind_passer')]),
    mod('E5.2', 'E', [l('endgame-masters-technique'), {kind: 'library'}]),
    mod('E5.3', 'E', MUST_KNOW[2].map(e)),
    mod('S5.1', 'S', [l('strategy-critical-position'), th('critical_position')]),
    mod('S5.2', 'S', [l('strategy-development-lead'), th('sacrifice'), th('development_lag'), CLASSICS]),
    mod('S5.3', 'S', [l('strategy-king-sacrifices'), th('greek_gift'), th('double_bishop_sacrifice'), th('sacrifice')]),
    mod('S5.4', 'S', [l('strategy-positional-sacrifice'), CLASSICS, GUESS]),
    mod('O5.1', 'O', [l('opening-preparing-for-opponent'), {kind: 'library'}, REPERTOIRE]),
    mod('O5.2', 'O', [l('opening-new-ideas'), REPERTOIRE]),
    mod('C5.1', 'C', [l('calc-creative'), th('prophylaxis')]),
    mod('C5.2', 'C', [l('calc-time-trouble'), tr('calc_checks'), tr('calc_exchange')]),
    mod('G5.1', 'G', [CLASSICS]),
    mod('G5.2', 'G', [l('strategy-self-analysis'), {kind: 'workout'}, GUESS]),
    mod('X5', 'G', [ex('level5')]),
];

export const LEVEL_COUNT = 6;

// Level exam (task 27.12): module X<n> has its own fixed exam level<n> (12 positions across the course branches,
// src/services/level_exam.py); a level is passed when the latest estimate is not below the level's rank threshold
// (basics - 800, class IV - 1000 ... candidate master - 1800).
export const LEVEL_EXAM_TARGET = [800, 1000, 1200, 1400, 1600, 1800] as const;

export function examSections(level: number): string[] {
    const module = COURSE.find((m) => m.code === `X${level}`);
    return (module?.steps ?? []).flatMap((s) => (s.kind === 'exam' ? [s.id] : []));
}

export function levelExamPassed(level: number, results: Record<string, { estimate: number }>): boolean {
    const sections = examSections(level);
    return sections.length > 0 && sections.every((s) => (results[s]?.estimate ?? 0) >= LEVEL_EXAM_TARGET[level]);
}

/** Module status: ready steps outweigh drafts; a module with neither is empty. */
export function moduleStatus(module: CourseModule): ModuleStatus {
    if (module.steps.length > 0) return 'ready';
    return module.draft?.length ? 'draft' : 'empty';
}

/** Course coverage for the author: level -> branch -> number of modules of each status (branches without modules at a level are zeros). */
export function coverage(course: CourseModule[] = COURSE): Record<ModuleStatus, number>[][] {
    const table = Array.from({length: LEVEL_COUNT}, () =>
        BRANCHES.map(() => ({ready: 0, draft: 0, empty: 0} as Record<ModuleStatus, number>)));
    for (const module of course) table[module.level][BRANCHES.indexOf(module.branch)][moduleStatus(module)] += 1;
    return table;
}

export const moduleTitleKey = (code: string) => `supercourse.modules.${code.replace('.', '_')}`;

export const courseProgressId = (code: string) => `course-${code.toLowerCase().replace('.', '-')}`;
