// --- FILE: frontend/src/components/trainers/trainerGame.ts ---
// Shared by level-based trainer games (BlindGames, BoardPuzzleGames, CalcGames, MemoryGames, VisionGames): what
// a game receives from the trainers page (TrainersPage.tsx), a fresh seed, and loading of the classic games that tasks
// are built from. Games come from content/classics (loadAllClassics): a separate build chunk loaded on demand, not over
// the network from the API. The trainers list deals its previews from one game only (useSampleGame, task 48.31).

import {useEffect, useState} from 'react';
import {CLASSIC_IDS, loadAllClassics, loadClassic} from '../../content/classics';
import type {ClassicGame} from '../../content/classics';
import {quietFailure, showFailure} from '../../services/failures';

/** Seeds run from 0 to SEED_RANGE - 1. */
const SEED_RANGE = 1_000_000;

/** A fresh seed for an attempt or a visit of the trainers list: the clock, within SEED_RANGE. */
export function freshSeed(): number {
    return Date.now() % SEED_RANGE;
}

/**
 * Trainer game props: level (task difficulty), seed (the same seed gives the same attempt - tasks
 * are deterministic) and onFinish - the attempt result: score and mistake count, saved by the trainers page.
 */
export interface TrainerGameProps {
    level: number;
    seed: number;
    onFinish: (score: number, mistakes: number) => void;
}

/** Classic games used for tasks; null - still loading, empty list - loading failed (said with a notice, task 48.12). */
export function useClassics(): ClassicGame[] | null {
    const [games, setGames] = useState<ClassicGame[] | null>(null);
    useEffect(() => {
        let alive = true;
        loadAllClassics().then((list) => alive && setGames(list)).catch((err) => {
            showFailure('common.noConnection')(err);
            if (alive) setGames([]);
        });
        return () => {
            alive = false;
        };
    }, []);
    return games;
}

/**
 * One master game for the trainers list's previews, chosen by the visit's seed: undefined while it loads, null if it did
 * not (the cards keep their emblems - a quiet extra, no notice).
 */
export function useSampleGame(seed: number): ClassicGame | null | undefined {
    const [game, setGame] = useState<ClassicGame | null | undefined>(undefined);
    useEffect(() => {
        let alive = true;
        loadClassic(CLASSIC_IDS[seed % CLASSIC_IDS.length])
            .then((loaded) => alive && setGame(loaded))
            .catch((err) => {
                quietFailure('trainer preview game')(err);
                if (alive) setGame(null);
            });
        return () => {
            alive = false;
        };
    }, [seed]);
    return game;
}
