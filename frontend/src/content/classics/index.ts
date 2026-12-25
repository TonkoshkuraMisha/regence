// --- FILE: frontend/src/content/classics/index.ts ---
// Master games with explanations (task 14.7): the JSON files of this folder are produced by scripts/build_classics.py - moves, engine
// evaluations, coach comments (catalog keys coach.*), "what would you play?" stops. The intro and summary texts are
// authored, in en and uk. Files load on demand: they do not enter the main bundle. Games come from the champions' archive
// or, with --library / --pgn, from the game library or a PGN file (field source).
// A game opens with stops by default; classicLink(id, {demo: true}) opens it as a demonstration - moves with comments, no questions.
// The collection page (task 48.31) shows each game as a position card - the position of its first stop, from the side to move
// there (firstStopPreview) - in parts by century (CLASSIC_ERAS, eraOf).

import {Chess} from 'chess.js';
import type {Language} from '../../i18n';
import type {CoachComment} from '../../services/coach';
import {uciMove} from '../../services/uci';

export interface ClassicStop {
    /** Ply of the game (0 - White's first move): the position before it. */
    ply: number;
    move: string;
    best_cp: number;
    gap_cp: number;
    lines: [string, number][];
}

export interface ClassicGame {
    id: string;
    white: string;
    black: string;
    event: string | null;
    year: string | null;
    result: string;
    moves: string[];
    /** Evaluation after each ply, from White's point of view, in centipawns. */
    evals: number[];
    /** Coach comment on a ply (key - ply number). */
    comments: Record<string, CoachComment>;
    stops: ClassicStop[];
    /** Where a chosen game came from (build_classics.py --library / --pgn): the library moves_hash or the PGN file name. */
    source?: { library?: string; pgn?: string };
    intro: Record<Language, string>;
    summary: Record<Language, string>;
}

const modules = import.meta.glob<ClassicGame>('./*.json', {import: 'default'});

export const CLASSIC_IDS: string[] = Object.keys(modules).map((path) => path.slice(2, -5)).sort();

/**
 * The game by its id; null for an unknown id. The id comes from the page address, so only the folder's own files are
 * looked up (Object.hasOwn) - never a property inherited by the modules object (CodeQL: user-controlled method call).
 */
export async function loadClassic(id: string): Promise<ClassicGame | null> {
    const key = `./${id}.json`;
    if (!Object.hasOwn(modules, key)) return null;
    const load = modules[key];
    return typeof load === 'function' ? load() : null;
}

export async function loadAllClassics(): Promise<ClassicGame[]> {
    const games = await Promise.all(CLASSIC_IDS.map((id) => loadClassic(id)));
    return games
        .filter((game): game is ClassicGame => game !== null)
        .sort((a, b) => Number(a.year ?? 0) - Number(b.year ?? 0) || a.id.localeCompare(b.id));
}

/** Points for an answer at a stop - the same rules as in "Guess the master's move" (src/services/guess.py). */
export function scoreStop(stop: ClassicStop, uci: string): { score: number; loss: number } {
    if (uci === stop.move) return {score: 100, loss: 0};
    const known = new Map(stop.lines.map(([move, cp]) => [move, cp]));
    const loss = Math.max(0, known.has(uci) ? stop.best_cp - known.get(uci)! : stop.gap_cp + 50);
    if (loss <= 30) return {score: 80, loss};
    return {score: Math.max(0, 80 - Math.floor((loss - 30) / 5)), loss};
}

/**
 * Short title of a game by its id "white-black-year" (the file name): "Tolush – Keres, 1947". Used where the game file is
 * not loaded yet (a Big course step label); the course test checks it against the players and year of every game the course links.
 */
export function classicIdTitle(id: string): string {
    const parts = id.split('-');
    const year = /^\d{4}$/.test(parts[parts.length - 1]) ? parts.pop() : undefined;
    const names = parts.map((name) => name.charAt(0).toUpperCase() + name.slice(1)).join(' – ');
    return year ? `${names}, ${year}` : names;
}

/** Query parameter of the game page that switches the stops off: ?stops=off - a demonstration (Big course step "demo"). */
const STOPS_PARAM = 'stops';
const STOPS_OFF = 'off';

/** Link to a game page; demo - without "what would you play?" stops (the toggle on the page still turns them on). */
export function classicLink(id: string, options: { demo?: boolean } = {}): string {
    const path = `/learn/classics/${id}`;
    return options.demo ? `${path}?${STOPS_PARAM}=${STOPS_OFF}` : path;
}

/** Whether the game page starts with stops: yes, unless the link is a demonstration (classicLink with demo). */
export function startsWithStops(params: URLSearchParams): boolean {
    return params.get(STOPS_PARAM) !== STOPS_OFF;
}

export function progressId(id: string): string {
    return `classics-${id}`.slice(0, 64);
}

/**
 * The parts of the collection page by century (task 48.31), in order: a game belongs to the first whose last year is not
 * before the game's year. Centuries count strictly - 1900 is the last year of the 19th - and the part's id is its catalog
 * key (classics.<id>). A game outside them has no part, and the content test refuses it.
 */
export const CLASSIC_ERAS = [
    {id: 'century19', lastYear: 1900},
    {id: 'century20', lastYear: 2000},
    {id: 'century21', lastYear: 2100},
] as const;

export type ClassicEra = (typeof CLASSIC_ERAS)[number]['id'];

/** The part of the collection a game belongs to, by its year; none for a game without a year or outside CLASSIC_ERAS. */
export function eraOf(game: Pick<ClassicGame, 'year'>): ClassicEra | undefined {
    const year = game.year ? Number(game.year) : Number.NaN;
    return Number.isFinite(year) ? CLASSIC_ERAS.find((era) => year <= era.lastYear)?.id : undefined;
}

/** The position on a game's card: before its first stop, from the side to move there - the side whose move the player guesses. */
export interface ClassicPreview {
    fen: string;
    orientation: 'white' | 'black';
}

/** The position before the game's first "what would you play?" stop (task 48.31); none for a game without stops. */
export function firstStopPreview(game: Pick<ClassicGame, 'moves' | 'stops'>): ClassicPreview | undefined {
    const stop = game.stops[0];
    if (!stop) return undefined;
    const chess = new Chess();
    for (const uci of game.moves.slice(0, stop.ply)) chess.move(uciMove(uci));
    return {fen: chess.fen(), orientation: stop.ply % 2 === 0 ? 'white' : 'black'};
}
