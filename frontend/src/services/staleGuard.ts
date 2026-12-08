// --- FILE: frontend/src/services/staleGuard.ts ---
// A guard against late answers (task 45.10, findings E-1, E-7 and E-12 of the second cold pass, 08.12.2026). A screen that
// moves on to another subject - the next puzzle, another game, a new search - while a request about the previous one is
// still in flight must not apply that request's answer to the new subject: a slow "correct!" for puzzle 7 used to mark
// puzzle 8 solved and play 7's solution on 8's board.
//
// How: one counter (the "epoch") per screen. The screen advances it whenever its subject changes; a request remembers the
// epoch it started in and, when its answer arrives, keeps the answer only if the epoch has not moved (keep throws
// StaleResponse otherwise, so one catch drops it). No network here: the caller still makes the request through its
// services/*.ts module.

import {useRef} from 'react';

/** Thrown by RequestEpoch.keep for an answer that belongs to a subject the screen has left. */
export class StaleResponse extends Error {
    constructor() {
        super('stale response');
        this.name = 'StaleResponse';
    }
}

/** Whether an error is only a dropped late answer (nothing to show the player). */
export function isStale(err: unknown): boolean {
    return err instanceof StaleResponse;
}

export interface RequestEpoch {
    /** The subject changes: answers to requests started before are stale from now on. Returns the new epoch. */
    advance(): number;
    /** The epoch a request started now should remember. */
    current(): number;
    /** The answer when its request's epoch is still current; otherwise StaleResponse. */
    keep<T>(epoch: number, value: T): T;
}

/** A new epoch counter (the hook below gives each screen its own). */
export function createRequestEpoch(): RequestEpoch {
    let epoch = 0;
    return {
        advance: () => ++epoch,
        current: () => epoch,
        keep<T>(started: number, value: T): T {
            if (started !== epoch) throw new StaleResponse();
            return value;
        },
    };
}

/** The screen's own epoch counter, stable across renders. */
export function useRequestEpoch(): RequestEpoch {
    const ref = useRef<RequestEpoch | null>(null);
    if (ref.current === null) ref.current = createRequestEpoch();
    return ref.current;
}
