// --- FILE: frontend/src/services/openingExplorer.ts ---
// Opening explorer (task 16.2): POST /analysis/opening-explorer — moves from a position with game statistics, the opening
// name and master games from the archive and the library. Under the fair play rule: during a game against a human the server
// answers 409.
// Route — src/api/analysis.py, computation — src/services/opening_explorer.py: statistics come from the position index
// of played games (tables position_stats and position_games), the name — from the open openings table. Library examples
// carry their marks (structure, themes — task 27.5); libraryMarks collects them for links to the library search.
// "What people play" (task 54.6): when the server has the Lichess aggregate (PEOPLE_STATS_PATH,
// src/services/people_stats_store.py), the answer carries `people` - moves of Lichess rated games, filtered by one rating
// band and one speed (PeopleFilter); the band edges and speed names come in the answer, so the client keeps no copy.
// The Chess960 explorer (task 54.7): POST /analysis/chess960-explorer - the same `people` answer from the server's
// aggregate of Lichess Chess960 games (PEOPLE960_STATS_PATH) for a starting setup (0-959) and the moves played from it in
// the server's Chess960 UCI (castling as "the king takes its own rook"); under the same fair play rule.

import {apiRequest} from './http';
import {GAME_THEMES, STRUCTURES} from './library';
import type {StructureCode} from './library';
import type {RatingCategory} from './profile';

type GameThemeCode = typeof GAME_THEMES[number];

/** Opening by the openings table: ECO code and English name (shown translated through i18n/openingNames.ts). */
export interface ExplorerOpening {
    eco: string;
    name: string;
}

/** Move from a position and the results of games in which it occurred. */
export interface ExplorerMove {
    uci: string;
    san: string;
    games: number;
    white_wins: number;
    draws: number;
    black_wins: number;
    /** Opening name after this move, if it is different. */
    opening: ExplorerOpening | null;
}

/**
 * Master game that passed through the position: from the champions' archive (id — site game, view /game/{id}) or from the
 * public library collection (id — library game, /library/game/{id}). A repeat of one game in both places is
 * shown by the server once — as the library game (src/services/opening_explorer.merge_examples).
 */
export interface ExplorerGame {
    id: number;
    white: string;
    black: string;
    year: string | null;
    result: string | null;
    eco: string | null;
    source: 'archive' | 'library';
    /** Only for library games: there are explanations the player can see. */
    annotated?: boolean;
    /** Only for library games: the pawn structure mark (task 27.5), a code from STRUCTURES or null. */
    structure?: string | null;
    /** Only for library games: tactics that paid off (task 27.5), codes from GAME_THEMES. */
    themes?: string[];
}

/** Marks of the library games under a position: each structure and theme once, in the library filter order. */
export interface LibraryMarks {
    structures: StructureCode[];
    themes: GameThemeCode[];
}

/**
 * Distinct marks of the library examples under a position, so the explorer can lead to "library games with this
 * structure / theme" (/library?structure= and ?theme=). Codes the client does not know are skipped: the library filter
 * could not open them either.
 */
export function libraryMarks(games: ExplorerGame[]): LibraryMarks {
    const library = games.filter((g) => g.source === 'library');
    const structures = new Set(library.map((g) => g.structure));
    const themes = new Set(library.flatMap((g) => g.themes ?? []));
    return {
        structures: STRUCTURES.filter((code) => structures.has(code)),
        themes: GAME_THEMES.filter((code) => themes.has(code)),
    };
}

/** A move people played from the position in Lichess rated games (task 54.6), summed over the chosen band and speed. */
export type PeopleMove = Omit<ExplorerMove, 'opening'>;

/** What people play from the position (task 54.6). */
export interface PeopleResult {
    /** Upper edges of the rating bands (the mean rating of both players): [1600, 2000, 2400] - four bands. */
    band_edges: number[];
    /** Speed names the filter accepts, slowest last. */
    speeds: RatingCategory[];
    /** Games of all listed moves. */
    games: number;
    moves: PeopleMove[];
}

/** The "what people play" filter: one band (index into the bands of band_edges) and one speed; null - all. */
export interface PeopleFilter {
    band: number | null;
    speed: RatingCategory | null;
}

export const ALL_PEOPLE: PeopleFilter = {band: null, speed: null};

/** Explorer response for a position after the sent moves. */
export interface ExplorerResult {
    fen: string;
    /** Opening of the current position; null — the position is not in the openings table. */
    opening: ExplorerOpening | null;
    moves: ExplorerMove[];
    games: ExplorerGame[];
    /** What people play; null - the server has no aggregate. */
    people: PeopleResult | null;
}

/**
 * Explorer for a position: moves — moves from the initial position in UCI, people — the "what people play" filter.
 * A server refusal — UiError with text by code.
 */
export function exploreOpening(moves: string[], people: PeopleFilter = ALL_PEOPLE): Promise<ExplorerResult> {
    return apiRequest<ExplorerResult>('/analysis/opening-explorer', {method: 'POST', body: JSON.stringify(withPeople({moves}, people))});
}

/** The request body with the "what people play" filter added (one band and one speed; none - all). */
function withPeople(body: Record<string, unknown>, people: PeopleFilter): Record<string, unknown> {
    const out = {...body};
    if (people.band !== null) out.people_bands = [people.band];
    if (people.speed !== null) out.people_speeds = [people.speed];
    return out;
}

/** Chess960 explorer response: the setup, the position after the sent moves and what people play (null - no aggregate). */
export interface Chess960ExplorerResult {
    number: number;
    fen: string;
    people: PeopleResult | null;
}

/** What people play in a Chess960 position: setup `number` (0-959) and the moves from it in the server's Chess960 UCI. */
export function exploreChess960(number: number, moves: string[], people: PeopleFilter = ALL_PEOPLE): Promise<Chess960ExplorerResult> {
    return apiRequest<Chess960ExplorerResult>('/analysis/chess960-explorer',
        {method: 'POST', body: JSON.stringify(withPeople({number, moves}, people))});
}

/** The rating range of band `index` from the upper edges: "<1600", "1600–1999", "2400+". */
export function bandLabel(edges: number[], index: number): string {
    if (index === 0) return `<${edges[0]}`;
    if (index >= edges.length) return `${edges[edges.length - 1]}+`;
    return `${edges[index - 1]}–${edges[index] - 1}`;
}

/** Shares of White wins, draws and Black wins in percent (the sum is 100: draws get the rounding remainder). */
export function shares(move: Pick<ExplorerMove, 'games' | 'white_wins' | 'draws' | 'black_wins'>): [number, number, number] {
    if (!move.games) return [0, 0, 0];
    const white = Math.round((move.white_wins / move.games) * 100);
    const black = Math.round((move.black_wins / move.games) * 100);
    return [white, 100 - white - black, black];
}
