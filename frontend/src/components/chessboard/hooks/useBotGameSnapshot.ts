// --- FILE: frontend/src/components/chessboard/hooks/useBotGameSnapshot.ts ---
// A bot game survives a page reload and leaving for another page (task 48.13, step 13 - moved out of Chessboard.tsx
// unchanged). The snapshot (services/botGameSnapshot.ts, localStorage) is written after every move, on a pause, on
// closing the page and on leaving the board; when the board opens it is resumed if the player is the same, the game is
// not over and the board is not taken by another start (the caller decides that and passes resumeFor).
// The snapshot is shared by all tabs and belongs to one of them (services/botGameTabs.ts, task 41.8): only the owner
// resumes, writes and clears it; a tab that plays a bot game without owning it leaves the other tab's game alone.
// One claim at a time serves both the resume and a new game, so a re-run effect never races its own claim.

import {useCallback, useEffect, useRef} from 'react';
import {clearBotGameSnapshot, loadBotGameSnapshot, saveBotGameSnapshot} from '../../../services/botGameSnapshot';
import type {BotGameSnapshot} from '../../../services/botGameSnapshot';
import {claimBotGame, type Release} from '../../../services/botGameTabs';

/** What the board writes: the snapshot without the fields saveBotGameSnapshot stamps itself. */
export type BotGameRecord = Omit<BotGameSnapshot, 'version' | 'savedAt'>;

export interface BotGameSnapshotOptions {
    /** A bot game is being played on this board (not a PvP game, not finished). */
    live: boolean;
    /** The bot of the game: a change re-writes the snapshot. */
    bot: string | null;
    /** The position object of the game (a new chess.js object after every move): a change re-writes the snapshot. */
    position: unknown;
    /** The game is paused: a change re-writes the snapshot. */
    paused: boolean;
    /** The record of the game as it stands now; null when there is nothing to write (no game, no player). */
    record: () => BotGameRecord | null;
    /** The player whose snapshot to resume once when the board opens free; null - do not resume (yet). */
    resumeFor: string | null;
    /** Applies a resumed snapshot to the board; false - the snapshot is damaged and was not applied. */
    onResume: (snapshot: BotGameSnapshot) => boolean;
    /** The snapshot's game is open in another tab: it goes on there only. */
    onOtherTab: () => void;
}

/** Keeps this tab's bot game in the shared snapshot and resumes it when the board opens. */
export function useBotGameSnapshot(options: BotGameSnapshotOptions): void {
    const {live, bot, position, paused, resumeFor} = options;
    const claimRef = useRef<Promise<Release | null> | null>(null);
    const ownerRef = useRef<Release | null>(null);
    const liveRef = useRef(live);
    liveRef.current = live;
    const resumeWaitingRef = useRef(false);
    // Fresh callbacks for effects and page-close handlers that outlive a single render.
    const latest = useRef(options);
    latest.current = options;

    const release = useCallback(() => {
        const owner = ownerRef.current;
        claimRef.current = null;
        ownerRef.current = null;
        owner?.();
    }, []);
    const claim = useCallback((): Promise<Release | null> => {
        if (claimRef.current) return claimRef.current;
        const pending: Promise<Release | null> = claimBotGame().then((granted) => {
            if (claimRef.current === pending) {
                ownerRef.current = granted;
                if (!granted) claimRef.current = null;   // not the owner now: a later game asks again
                // Nobody waits for it any more (a resume overtaken by another start): give it straight back.
                else if (!liveRef.current && !resumeWaitingRef.current) release();
            } else {
                granted?.();   // given back while it was being taken
            }
            return granted;
        });
        claimRef.current = pending;
        return pending;
    }, [release]);
    const write = useCallback(() => {
        if (!ownerRef.current) return;
        const record = latest.current.record();
        if (record) saveBotGameSnapshot(record);
    }, []);

    const wasLiveRef = useRef(false);
    useEffect(() => {
        if (live) {
            wasLiveRef.current = true;
            write();
        } else if (wasLiveRef.current) {
            // The game is over or abandoned: nothing to continue - the owner clears the snapshot and gives it back.
            wasLiveRef.current = false;
            if (ownerRef.current) clearBotGameSnapshot();
            release();
        }
    }, [live, bot, position, paused, write, release]);
    // A bot game started in this tab takes the snapshot if no other tab owns it, and writes it at once when it does.
    useEffect(() => {
        if (!live) return;
        void claim().then((granted) => {
            if (granted && liveRef.current) write();
        });
    }, [live, claim, write]);
    // Ownership without a game to play (a resume overtaken by a PvP or tournament start, a claim that came back after
    // its game ended) is given back at the next render, so other tabs are not told the game is open here.
    useEffect(() => {
        if (!live && !resumeWaitingRef.current && ownerRef.current) release();
    });
    useEffect(() => {
        window.addEventListener('pagehide', write);
        window.addEventListener('beforeunload', write);
        return () => {
            window.removeEventListener('pagehide', write);
            window.removeEventListener('beforeunload', write);
            write();   // leaving for another page: the clocks and the position at this moment
            release();   // another tab (or this board when it comes back) may continue it
        };
    }, [write, release]);

    const resumedRef = useRef(false);
    useEffect(() => {
        if (resumedRef.current || !resumeFor) return;
        resumedRef.current = true;
        const snapshot = loadBotGameSnapshot(resumeFor);
        if (!snapshot) return;
        let cancelled = false;
        let answered = false;
        resumeWaitingRef.current = true;
        // The same game open in another tab goes on there only (task 41.8): two copies could report its result twice.
        void claim().then((granted) => {
            if (cancelled) return;
            answered = true;
            resumeWaitingRef.current = false;
            if (!granted) {
                latest.current.onOtherTab();
                return;
            }
            if (!latest.current.onResume(snapshot)) release();   // a damaged snapshot: nothing to own
        });
        return () => {
            cancelled = true;
            resumeWaitingRef.current = false;   // a re-run sets it again; otherwise the idle check may give it back
            // Cancelled before the answer (a re-render, StrictMode's double effect): the next run asks again.
            if (!answered) resumedRef.current = false;
        };
    }, [resumeFor, claim, release]);
}
