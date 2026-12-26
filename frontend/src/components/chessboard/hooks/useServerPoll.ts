// --- FILE: frontend/src/components/chessboard/hooks/useServerPoll.ts ---
// Polling the server (task 48.13, step 81, from useGameSocket.ts): the WebSocket's safety net for one's own live game
// and the source of the lobby lists. A tick every POLL_EVERY_MS asks GET /profile/games/my-active (what the answer means
// for the board - gameSnapshot.ts, activePollStep; when a tick asks - pollDue) and the lobby lists (services/lobby.ts,
// services/watch.ts). The socket hook owns the state; this hook only reads it through refs and applies the answers with
// the handlers it is given.

import {useEffect} from 'react';
import type {Dispatch, MutableRefObject, SetStateAction} from 'react';
import {gameSocket} from '../../../services/gameSocket';
import {apiResponse, readChecked} from '../../../services/http';
import {isQueuePlayerList, QUEUE_PATH} from '../../../services/lobby';
import {isLiveGameList, LIVE_PATH} from '../../../services/watch';
import {withTimeLimit} from '../../../services/timeLimit';
import {getToken} from '../../../services/authToken';
import {activePollStep, pollDue} from '../gameSnapshot';
import type {GameEvent} from '../gameEvents';
import type {LiveGameItem, QueuePlayer} from '../types';
import type {BotOpponentId} from '../../../config/champions';

/** How many polls in a row the server must answer "no active game" for the game to be considered finished. */
const MISSING_GAME_POLLS = 2;
/**
 * The poll tick (a WebSocket safety net). What is asked on a tick (task 41.24 - production 06.12.2026: tabs left open
 * for hours made ~300 requests per visitor, three every 1.5 s each):
 * - one's own live game (my-active) - every tick while it is on or the player searches (a match_found lost on the way is
 *   caught within a tick, task 39.52), otherwise every IDLE_POLL_EVERY_MS;
 * - the lobby lists - every tick while the player searches, otherwise every IDLE_POLL_EVERY_MS;
 * - nothing at all while the tab is hidden; a tab shown again asks at once.
 */
export const POLL_EVERY_MS = 1500;
/** How often one's own game and the lobby are asked for when nothing urgent waits on them (no live game, no search). */
export const IDLE_POLL_EVERY_MS = 6000;
/** The longest one poll may take, all its requests together; cut off, the next poll starts on its turn (task 39.29). */
export const POLL_TIMEOUT_MS = 5000;
/**
 * How far the clock on screen may drift from the server's before a my-active answer of the same position corrects it
 * (task 39.71, item 2). The answer carries the clocks as they are now on the server, but it is late by the network:
 * applied on every poll (1.5 s) the clock would twitch by the delay. Only a larger drift - an event lost, a clock
 * shift the screen missed - is corrected, and only from an answer that came back faster than this, so its clocks are
 * not older than the drift they correct.
 */
export const CLOCK_RECONCILE_MS = 2000;
/** The clock to show after a same-position my-active answer: the server's when the drift is real, else the shown one. */
export function reconciledClock(shownMs: number, serverMs: number, roundTripMs: number): number {
    return roundTripMs < CLOCK_RECONCILE_MS && Math.abs(shownMs - serverMs) > CLOCK_RECONCILE_MS ? serverMs : shownMs;
}

/** Whether the page is in a background tab (no polling then; visibilitychange asks again when it is shown). */
function pageHidden(): boolean {
    return typeof document !== 'undefined' && document.visibilityState === 'hidden';
}

export interface ServerPollOptions {
    /** A bot game or a watched game is on: one's own game is not asked for then. */
    activeBot: BotOpponentId | null;
    spectatingGameId: number | null;
    /** A correspondence game holds the board (task 48.36): one's own live game is not asked for and put over it. */
    boardHeld?: boolean;
    gameIdRef: MutableRefObject<number | null>;
    stateVersionRef: MutableRefObject<number>;
    gameOverResultRef: MutableRefObject<string | null>;
    isSearchingRef: MutableRefObject<boolean>;
    /** Answers in a row with no active game while one runs on screen (owned by the socket hook, reset by it too). */
    missingActivePollsRef: MutableRefObject<number>;
    applyMatchFoundSnapshot: (data: GameEvent) => void;
    applyMoveMadeSnapshot: (data: GameEvent) => void;
    concludeMissedGame: (missedGameId: number, signal?: AbortSignal) => Promise<void>;
    setWhiteTimeMs: Dispatch<SetStateAction<number>>;
    setBlackTimeMs: Dispatch<SetStateAction<number>>;
    setQueuePlayers: Dispatch<SetStateAction<QueuePlayer[]>>;
    setLiveGames: Dispatch<SetStateAction<LiveGameItem[]>>;
}

export function useServerPoll({
    activeBot, spectatingGameId, boardHeld = false, gameIdRef, stateVersionRef, gameOverResultRef, isSearchingRef, missingActivePollsRef,
    applyMatchFoundSnapshot, applyMoveMadeSnapshot, concludeMissedGame, setWhiteTimeMs, setBlackTimeMs,
    setQueuePlayers, setLiveGames,
}: ServerPollOptions): void {
    // Polling the server (a tick every POLL_EVERY_MS; what is asked on a tick - see POLL_EVERY_MS) is a WebSocket safety net and the source of the lobby lists. One's own game in progress (my-active):
    // a new one is put on the board, a fresher version is caught up with, the same version corrects a drifted clock
    // (CLOCK_RECONCILE_MS), a vanished one is finished by summary. While a
    // bot game or spectating is in progress, my-active is not polled. The lobby and Live lists are read when one has no own game against a
    // human or it is over. One poll at a time, each within POLL_TIMEOUT_MS: on a slow network they used to pile up and
    // crowd out the moves' own requests; a my-active answer about the game the board had when it was asked is dropped if
    // the board has moved on since (a late answer put a finished game back after a rematch - task 39.29).
    useEffect(() => {
        let polling = false;
        // When each part was last asked for (IDLE_POLL_EVERY_MS outside a live game and a search).
        // performance.now() of each (task 39.100: a device clock set back used to stop the idle polls for as long);
        // -Infinity - never asked, so the first tick asks at once.
        let lastActiveAt = Number.NEGATIVE_INFINITY;
        let lastLobbyAt = Number.NEGATIVE_INFINITY;
        // Cleaned up (a bot game or spectating started, the board left): the poll in flight is abandoned, not applied.
        const stopped = new AbortController();
        const syncLobbyAndActiveGame = async () => {
            if (polling || pageHidden()) return;
            const now = performance.now();
            const inGame = Boolean(gameIdRef.current) && !gameOverResultRef.current;
            // A search waits on a game that may start any moment: a lost match_found is caught within a tick (39.52).
            const {activeDue, lobbyDue} = pollDue(now, inGame, isSearchingRef.current, lastActiveAt, lastLobbyAt,
                IDLE_POLL_EVERY_MS);
            if (!activeDue && !lobbyDue) return;
            polling = true;
            const token = getToken();
            try {
                await withTimeLimit(POLL_TIMEOUT_MS, 'server poll: no answer in time', async (signal) => {
                    if (activeDue && token && !activeBot && !spectatingGameId && !boardHeld) {
                        lastActiveAt = now;
                        const askedFor = gameIdRef.current;
                        const askedAt = performance.now();
                        const activeRes = await apiResponse(`/profile/games/my-active`, {
                            headers: {'Authorization': `Bearer ${token}`}, signal,
                        });
                        if (activeRes.ok) {
                            const activeData = await activeRes.json();
                            if (signal.aborted || gameIdRef.current !== askedFor) return;   // given up, or the board moved on
                            // What the answer means for the board (gameSnapshot.ts, activePollStep).
                            const step = activePollStep(activeData, gameIdRef.current, stateVersionRef.current,
                                Boolean(gameOverResultRef.current), (id) => gameSocket.hasUnansweredMove(id));
                            if (step !== 'missing') missingActivePollsRef.current = 0;
                            if (step === 'newGame') {
                                applyMatchFoundSnapshot(activeData);
                                return;
                            } else if (step === 'catchUp') {
                                applyMoveMadeSnapshot(activeData);
                            } else if (step === 'reconcileClocks') {
                                // The same position: its clocks correct a drifted screen (CLOCK_RECONCILE_MS). The
                                // updater form leaves useClock's setAt unstamped: a turn change right after may still
                                // charge the last tick (<= 50 ms), and the next move's absolute clocks correct it.
                                const roundTrip = performance.now() - askedAt;
                                if (activeData.white_time_ms != null) {
                                    const serverMs = Number(activeData.white_time_ms);
                                    setWhiteTimeMs(shown => reconciledClock(shown, serverMs, roundTrip));
                                }
                                if (activeData.black_time_ms != null) {
                                    const serverMs = Number(activeData.black_time_ms);
                                    setBlackTimeMs(shown => reconciledClock(shown, serverMs, roundTrip));
                                }
                            } else if (step === 'missing') {
                                // The game is in progress on screen, but the server no longer considers it active:
                                // game_over was lost (a WebSocket drop at the moment of finishing). Two answers in a row,
                                // so as not to confuse it with a request sent before the game started.
                                missingActivePollsRef.current += 1;
                                // askedFor is the shown game here (checked above, nothing awaited since): always set
                                // for 'missing'; the check only tells the type checker so.
                                if (missingActivePollsRef.current >= MISSING_GAME_POLLS && askedFor) {
                                    await concludeMissedGame(askedFor, signal);
                                }
                            }
                        }
                    }

                    // The lobby is needed after a game ends too: its result is still on the board, but the player is already
                    // choosing the next opponent.
                    if (lobbyDue && (!gameIdRef.current || gameOverResultRef.current)) {
                        lastLobbyAt = now;
                        const [qRes, liveRes] = await Promise.all([
                            apiResponse(QUEUE_PATH, {signal}),
                            apiResponse(LIVE_PATH, {signal}),
                        ]);
                        // A broken answer (task 48.16) keeps the lists the lobby showed: the next poll may fix it.
                        const queue = qRes.ok ? await readChecked(qRes, QUEUE_PATH, isQueuePlayerList) : undefined;
                        if (queue) setQueuePlayers(queue);
                        const live = liveRes.ok ? await readChecked(liveRes, LIVE_PATH, isLiveGameList) : undefined;
                        if (live) setLiveGames(live);
                    } else if (gameIdRef.current && !gameOverResultRef.current) {
                        // Keep the same empty array: a fresh [] every poll re-rendered the whole board each 1.5 s.
                        setQueuePlayers((prev) => (prev.length ? [] : prev));
                    }
                }, stopped.signal);
            } catch (e) {
                if (!stopped.signal.aborted) console.error('Failed to sync lobby/active game data', e);
            } finally {
                polling = false;
            }
        };

        void syncLobbyAndActiveGame();
        const interval = setInterval(syncLobbyAndActiveGame, POLL_EVERY_MS);
        // A tab shown again asks for everything at once: it may have missed a game start or a finished game.
        const onVisible = () => {
            if (pageHidden()) return;
            lastActiveAt = Number.NEGATIVE_INFINITY;
            lastLobbyAt = Number.NEGATIVE_INFINITY;
            void syncLobbyAndActiveGame();
        };
        document.addEventListener('visibilitychange', onVisible);
        return () => {
            clearInterval(interval);
            document.removeEventListener('visibilitychange', onVisible);
            stopped.abort();
        };
    }, [activeBot, spectatingGameId, boardHeld, applyMatchFoundSnapshot, applyMoveMadeSnapshot, concludeMissedGame, gameIdRef,
        stateVersionRef, gameOverResultRef, isSearchingRef, missingActivePollsRef, setWhiteTimeMs, setBlackTimeMs,
        setQueuePlayers, setLiveGames]);
}
