// --- FILE: frontend/src/components/chessboard/hooks/useBoardMoveNavigation.ts ---
// Paging through the game on the play board (task 48.13, step 14): the keys (useMoveNavigationKeys - ← → ↑ ↓ Home End),
// the buttons under the move list and a click on a move in the list. Before, Chessboard.tsx had the keys and the buttons
// as two copies that differed in their sounds; now both go through the pure rules of viewNavigation.ts (boardStep,
// pickedMove): a step lands on a move and plays that move's sound, the start plays the plain move sound, and a step
// that changes nothing (already at that end, no moves) stays silent.
// The handlers read the history and the shown move through a ref updated on every render: a key press right after a
// move must see the new position, not the one of the closure. setViewIndex takes only a ready value, not an updater
// function: React StrictMode in development calls an updater twice, and the sound inside it would play twice.

import {useCallback, useRef} from 'react';
import {resolveMoveSound} from '../../../services/soundEngine';
import type {SoundEventType} from '../../../services/soundEngine';
import {boardStep, pickedMove} from '../viewNavigation';
import type {BoardStep, ViewStep} from '../viewNavigation';
import {useMoveNavigationKeys} from './useMoveNavigationKeys';

/** The SAN of each move, in order. */
const sansOf = (history: readonly {san: string}[]): string[] => history.map((move) => move.san);

interface Options {
    /** The game's moves in order (chess.js verbose history: only the SAN is read). */
    history: readonly {san: string}[];
    /** The shown view index (viewNavigation.ts: LIVE_VIEW, START_VIEW or a move index). */
    viewIndex: number;
    setViewIndex: (index: number) => void;
    playAudio: (sound: SoundEventType) => void;
    /** Called before a move picked in the list is shown (the board clears its selection). */
    onPick?: () => void;
}

/** The handlers of the buttons under the move list and of a click on a move; the keys are wired by the hook itself. */
export interface BoardMoveNavigation {
    first: () => void;
    back: () => void;
    forward: () => void;
    last: () => void;
    pick: (moveIndex: number) => void;
}

export function useBoardMoveNavigation({history, viewIndex, setViewIndex, playAudio, onPick}: Options): BoardMoveNavigation {
    const latest = useRef({history, viewIndex, setViewIndex, playAudio, onPick});
    latest.current = {history, viewIndex, setViewIndex, playAudio, onPick};

    const show = useCallback((target: BoardStep | null) => {
        if (!target) return;
        latest.current.setViewIndex(target.index);
        latest.current.playAudio(target.san ? resolveMoveSound(target.san) : 'move');
    }, []);
    const go = useCallback((step: ViewStep) => {
        show(boardStep(step, latest.current.viewIndex, sansOf(latest.current.history)));
    }, [show]);

    useMoveNavigationKeys({prev: () => go('prev'), next: () => go('next'), first: () => go('first'), last: () => go('last')});

    return {
        first: () => go('first'),
        back: () => go('prev'),
        forward: () => go('next'),
        last: () => go('last'),
        pick: (moveIndex: number) => {
            latest.current.onPick?.();
            show(pickedMove(moveIndex, latest.current.viewIndex, sansOf(latest.current.history)));
        },
    };
}
