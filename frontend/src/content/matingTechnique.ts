// --- FILE: frontend/src/content/matingTechnique.ts ---
// The mating-technique trainer's catalogue (task 48.26, owner request 19.12.2026): endgame classes (queen against king,
// two knights against a pawn, holding a rook against a knight...), each with a pool of positions from
// matingTechnique.json. Every time a class is opened the player gets another setup of the same material (owner request
// 19.12): pickPosition takes a random position the player has not had among the last RECENT ones.
// The pools were built by random placement and checked one by one against the endgame tablebases (scripts/dev/
// build_mating_pool.py): a win for the side to move in the mating classes, with its distance to mate - the optimum of
// moves; a draw with at least two losing moves for the defender (a trap) in the holding classes. The page -
// components/trainers/MatingTechnique.tsx; the game itself - EndgamePlay (components/learn/EndgameTrainer.tsx).

import data from './matingTechnique.json';
import names from './matingTechniqueNames.json';
import type {EndgameExercise} from '../components/learn/EndgameTrainer';
import type {LocalizedText} from './lessons/format';

/** Sections of the trainer's page, in their order. */
export const MATING_GROUPS = ['basic', 'queen', 'rook', 'beyondFifty', 'hold'] as const;
export type MatingGroup = typeof MATING_GROUPS[number];

/** One endgame class: its section, goal, the player's side and the pool - [FEN, optimum in the player's moves]. */
export interface MatingClass {
    id: string;
    group: MatingGroup;
    goal: 'mate' | 'draw';
    side: 'white' | 'black';
    positions: [string, number][];
}

/**
 * The name of each class in both languages (matingTechniqueNames.json). Content of this lazily loaded section, not the
 * shared catalog, which every page loads first (the first-load budget, task 36.6) - as the classics keep their texts.
 */
export const MATING_CLASS_NAMES = names as Record<string, LocalizedText>;

/** The classes of matingTechnique.json, in the page's order. */
export const MATING_CLASSES = data.classes as MatingClass[];

/** How many moves a holding exercise lasts: survive them without losing and the draw is held. */
export const HOLD_MOVES = 25;
/** The spare moves over the tablebase optimum a mate is allowed: at least MIN_SPARE, or half the optimum when longer. */
export const MIN_SPARE = 6;
/** How many of the player's latest positions of a class are not offered again (while the pool has others). */
export const RECENT = 10;

/** The move limit of a position: the optimum with its spare moves for a mate, HOLD_MOVES for a hold. */
export function moveLimit(cls: MatingClass, optimum: number): number {
    return cls.goal === 'draw' ? HOLD_MOVES : optimum + Math.max(MIN_SPARE, Math.ceil(optimum / 2));
}

/** The position of the class's pool as an exercise of the shared endgame game (EndgamePlay). */
export function exerciseOf(cls: MatingClass, index: number): EndgameExercise {
    const [fen, optimum] = cls.positions[index];
    return {
        id: `mating_${cls.id}`, fen, goal: cls.goal, side: cls.side,
        limit: moveLimit(cls, optimum), optimum: cls.goal === 'mate' ? optimum : null,
    };
}

/** A random position index of the pool that is not among recent (the player's latest); any when all of them are. */
export function pickPosition(cls: MatingClass, recent: readonly number[], random: () => number = Math.random): number {
    const fresh = cls.positions.map((_, index) => index).filter((index) => !recent.includes(index));
    const choices = fresh.length ? fresh : cls.positions.map((_, index) => index);
    return choices[Math.min(choices.length - 1, Math.floor(random() * choices.length))];
}

/** The latest positions with the new one added, the oldest dropped past RECENT. */
export function remember(recent: readonly number[], index: number): number[] {
    return [...recent.filter((seen) => seen !== index), index].slice(-RECENT);
}
