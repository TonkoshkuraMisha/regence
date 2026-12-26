// --- FILE: frontend/src/content/glossary.ts ---
// The glossary of chess terms for players (task 53.15): the page /learn/glossary and the "terms of this lesson" box of the
// lesson player. One row per term: its part of the page, where its name and explanation come from, and the places that
// teach it. A term that is a puzzle theme (src/services/themes.py, catalogue themes.*) takes the theme's name and
// explanation, so a term reads the same everywhere on the site; the others have texts of their own in both languages in
// glossaryTexts.json - content of this lazily loaded section, not the shared catalogue every page loads first (the
// first-load budget, as matingTechniqueNames.json and the classics keep theirs). The places are lessons
// (content/lessons/*.json) and sections of the chess basics
// (content/basics/levels.ts); the lesson player finds a lesson's terms in the same rows, so the link goes both ways
// from one place. Not to be confused with i18n/messages/glossary.ts, which fixes the words translators use.

import type {MessageKey} from '../i18n';
import type {Language} from '../i18n/core';
import type {SectionId} from './basics/rules';
import type {LocalizedText} from './lessons/format';
import ownTexts from './glossaryTexts.json';

/** The parts of the glossary page, in this order. */
export const TERM_GROUPS = ['rules', 'tactics', 'strategy', 'endgame'] as const;
export type TermGroup = typeof TERM_GROUPS[number];

export interface ChessTerm {
    /** The term's anchor on the page (#term-<id>) and, for a term with texts of its own, its key in glossaryTexts.json. */
    id: string;
    group: TermGroup;
    /** The puzzle theme whose name and explanation the term takes (catalogue themes.<theme>.name and .explain). */
    theme?: string;
    /** Lessons that teach the term (ids of content/lessons). */
    lessons?: string[];
    /** Sections of the chess basics that teach it. */
    basics?: SectionId[];
}

/** Every term of the glossary. A new term is a row here (and, unless it is a theme, its name and text in glossaryTexts.json). */
export const CHESS_TERMS: ChessTerm[] = [
    {id: 'check', group: 'rules', basics: ['checkMate']},
    {id: 'checkmate', group: 'rules', basics: ['checkMate'], lessons: ['king-mate-in-one-two']},
    {id: 'stalemate', group: 'rules', basics: ['special']},
    {id: 'castling', group: 'rules', basics: ['special']},
    {id: 'en_passant', group: 'rules', basics: ['special']},
    // Promotion and blockade are themes, but their theme texts are puzzle advice, not definitions: they keep texts of their own.
    {id: 'promotion', group: 'rules', basics: ['special'], lessons: ['tactics-promotion']},
    {id: 'perpetual_check', group: 'rules', theme: 'perpetual_check', lessons: ['tactics-save-the-game']},
    {id: 'fork', group: 'tactics', theme: 'fork', lessons: ['tactics-double-attack', 'tactics-false-fork']},
    {id: 'pin', group: 'tactics', theme: 'pin', lessons: ['tactics-pin', 'tactics-false-pin']},
    {id: 'skewer', group: 'tactics', theme: 'skewer', lessons: ['tactics-skewer']},
    {id: 'x_ray', group: 'tactics', theme: 'x_ray', lessons: ['tactics-x-ray']},
    {id: 'discovered_attack', group: 'tactics', theme: 'discovered_attack', lessons: ['tactics-discovered-attack']},
    {id: 'double_check', group: 'tactics', theme: 'double_check', lessons: ['tactics-double-check']},
    {id: 'deflection', group: 'tactics', theme: 'deflection', lessons: ['tactics-deflection']},
    {id: 'decoy', group: 'tactics', theme: 'decoy', lessons: ['tactics-decoy']},
    {id: 'overload', group: 'tactics', theme: 'overload', lessons: ['tactics-remove-defender']},
    {id: 'intermezzo', group: 'tactics', theme: 'intermezzo', lessons: ['tactics-intermezzo']},
    {id: 'hanging_piece', group: 'tactics', theme: 'hanging_piece', lessons: ['tactics-hanging-pieces']},
    {id: 'passed_pawn', group: 'strategy', lessons: ['endgame-passed-pawn']},
    {id: 'doubled_pawns', group: 'strategy'},
    {id: 'isolated_pawn', group: 'strategy', theme: 'isolated_pawn', lessons: ['structure-isolated-pawn']},
    {id: 'outpost', group: 'strategy', theme: 'outpost', lessons: ['strategy-outpost']},
    {id: 'weak_squares', group: 'strategy', theme: 'weak_squares', lessons: ['strategy-weak-squares']},
    {id: 'open_file', group: 'strategy', theme: 'open_file', lessons: ['strategy-open-file']},
    {id: 'seventh_rank', group: 'strategy', theme: 'seventh_rank', lessons: ['tactics-seventh-rank']},
    {id: 'bad_bishop', group: 'strategy', theme: 'bad_bishop', lessons: ['strategy-bad-bishop']},
    {id: 'bishop_pair', group: 'strategy', theme: 'bishop_pair', lessons: ['strategy-bishop-pair']},
    {id: 'fianchetto', group: 'strategy'},
    {id: 'blockade', group: 'strategy', lessons: ['tactics-blockade', 'strategy-blockader']},
    {id: 'prophylaxis', group: 'strategy', theme: 'prophylaxis', lessons: ['strategy-worst-piece']},
    {id: 'tempo', group: 'strategy', lessons: ['tactics-tempo-gain']},
    {id: 'exchange', group: 'strategy', lessons: ['strategy-positional-sacrifice']},
    {id: 'opposition', group: 'endgame', theme: 'opposition', lessons: ['endgame-opposition']},
    {id: 'zugzwang', group: 'endgame', theme: 'zugzwang', lessons: ['endgame-active-king']},
    {id: 'square_rule', group: 'endgame', theme: 'square_rule', lessons: ['endgame-square']},
    {id: 'key_squares', group: 'endgame', theme: 'key_squares', lessons: ['endgame-key-squares']},
    {id: 'triangulation', group: 'endgame', theme: 'triangulation'},
    {id: 'lucena', group: 'endgame', theme: 'lucena', lessons: ['endgame-lucena']},
    {id: 'philidor_position', group: 'endgame', theme: 'philidor_position'},
    {id: 'wrong_bishop', group: 'endgame', theme: 'wrong_bishop', lessons: ['endgame-wrong-bishop']},
    {id: 'fortress', group: 'endgame', theme: 'fortress'},
];

/** The name and text of each term that is not a theme, in both languages (glossaryTexts.json). */
export const OWN_TERM_TEXTS = ownTexts as Record<string, { name: LocalizedText; text: LocalizedText }>;

/** A term's name and explanation in the reader's language: its theme's from the catalogue (`t`), its own otherwise. A test
 * holds that every theme key exists in both catalogues and every other term has its own texts. */
export function termTexts(term: ChessTerm, t: (key: MessageKey) => string, language: Language): { name: string; text: string } {
    if (term.theme) {
        return {name: t(`themes.${term.theme}.name` as MessageKey), text: t(`themes.${term.theme}.explain` as MessageKey)};
    }
    const own = OWN_TERM_TEXTS[term.id];
    return {name: own.name[language], text: own.text[language]};
}

/** The terms a lesson teaches, in the glossary's order: the lesson player shows them under the step. */
export function termsOfLesson(lessonId: string): ChessTerm[] {
    return CHESS_TERMS.filter((term) => term.lessons?.includes(lessonId));
}
