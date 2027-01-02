// --- FILE: frontend/src/components/chessboard/hooks/useGameSocket.ts ---
// Matchmaking, a PvP game over WebSocket, lobby/spectators and chat. The main game state
// (game/history/viewIndex/gameId/myColor/gameOverResult etc.) stays in Chessboard.tsx as
// plain useState and is passed here as parameters: it is needed equally by this hook and by useBotGame
// (a bot game uses the same game/history/gameOverResult/... fields), and the hook call order
// does not let any one of them be the sole owner without a dependency cycle.
//
// Where the data comes from. WebSocket (services/gameSocket.ts, the server is src/api/websockets.py), events: connected,
// match_found (game start or restore), move_made (a move: position, clocks, state version), game_over (the result
// and rating change), berserk, draw_offered / draw_declined, rematch_offered / rematch_declined, invite_created,
// spectate_started, chat_message, opponent_disconnected / opponent_reconnected (task 41.4: when a claim opens), error (a
// refusal with a code from src/core/errors.py, or a refused move with its position; this tab's own move refused without
// one goes back to the last server position, task 39.185), move_ack (a resent move answered
// with the current position), clock_sync (the clocks after the server compensated an outage, task 42.17),
// server_drain_ended (the end of an update's pause of new games: a search the drain refused joins again, task 39.130;
// a server_draining refusal only pauses the search - DRAIN_REJOIN_MS, DRAIN_PATIENCE), challenge_withdrawn (the server
// took the player's rated challenge down, the fair-play flag: a tab searching on its terms ends the search like a
// cancel, task 39.189; isWithdrawnSearch). An error or
// move_ack reaches every tab of the player: one naming a game touches only the tab with that game, and a position goes
// only onto that tab's own live game, never older than it shows (task 51.3, isOwnGamePosition); spectate_started is
// applied only by the tab that asked for that game (task 39.99); on connected a spectator asks for its game again
// (audit 39.253, watchToRenew), as the server forgets a spectator whose socket was gone. A snapshot of the version shown does not take back
// one's own move that gameSocket still waits an answer for and sends again on the new socket (task 39.67,
// gameSocket.hasUnansweredMove). Actions the hook sends:
// join_queue, leave_queue, accept_challenge, create_invite, accept_invite, spectate_game, leave_spectate,
// chat_message, offer_draw, accept_draw, decline_draw, claim_abandoned, accept_rematch, decline_rematch, berserk (a move, resignation, cancellation
// and a rematch offer are sent by Chessboard itself). HTTP is a safety net in case an event is lost and the source of
// the lists, polled (useServerPoll.ts) every 1.5 s in a live game or a search, every 6 s otherwise, not at all in a hidden tab:
// GET /profile/games/my-active (the player's game in progress), GET /profile/matchmaking/queue
// (lobby challenges), GET /profile/games/live (games in progress), GET /profile/games/{id}/summary (the result of a missed
// game); joining the lobby and accepting a challenge are duplicated by POST /profile/matchmaking/join, /leave and
// /accept-ticket/{ticket} (task 39.214a);
// an own invitation is withdrawn by POST /profile/matchmaking/invite/{code}/cancel (there is no socket action for it).
// The source of truth for position, clocks and result is the server: the hook puts on the board what it sent.
// The pure rules of reading a snapshot (the version step, clocks, player bars, a pending draw offer and the status after
// a move) are chessboard/gameSnapshot.ts (task 48.13), tested on their own; what the opponent's offers and presence do
// (draw_*, rematch_*, opponent_*) is the plan of chessboard/offerEvents.ts (step 100), and what the start of watching
// sets on the board is chessboard/watchStart.ts (step 101), and what a snapshot of one's own game sets beside its position
// (the colour, the marks, the line under the board) is chessboard/matchStart.ts (step 102): the hook only applies them.

import type {OddsChoice} from '../odds';
import {useCallback, useEffect, useRef, useState} from 'react';
import type {NavigateFunction} from 'react-router-dom';
import {newRules, rulesFromServer} from '../rules';
import type {GameVariant} from '../VariantPicker';
import type {BoardRules, RulesMove} from '../rules';
import {gameSocket} from '../../../services/gameSocket';
import {listenAll} from '../../../services/socketListen';
import {ACTION_EXPIRED_EVENT} from '../../../services/connectionState';
import {resolveMoveSound} from '../../../services/soundEngine';
import {alertGameStart} from '../../../services/gameStartAlert';
import {t} from '../../../i18n';
import type {SoundEventType} from '../../../services/soundEngine';
import {apiResponse} from '../../../services/http';
import {cloneChessInstance, otherColor, turnColor} from '../boardUtils';
import {isOwnGamePosition, isResentOfferRefusal, refusalPlan, spectateAnswerStep, watchToRenew} from '../serverRefusal';
import type {ServerPosition} from '../serverRefusal';
import {
    clockSyncClocks, drawStatusAfterMove, drawStatusAfterSnapshot, eventClocks, matchSnapshotStep,
    missedGameResult, moveSoundSan, snapshotArena, snapshotClocks, snapshotPlayers, versionStep,
} from '../gameSnapshot';
import type {SnapshotFields} from '../gameSnapshot';
import {controlFields} from '../../../config/timeControls';
import {appendChat, chatHistoryFrom, chatItemFrom, mergeChat, requestChatHistory, sendChatPreset, sendChatText} from '../gameChat';
import type {LiveGameItem, ChatMessageItem, QueuePlayer, PendingPromotion, ChatPresetId, GamePlayer} from '../types';
import type {BotOpponentId} from '../../../config/champions';
import {describeGameOver, describeNoShow, hasStatusKey, status} from '../status';
import type {GameStatus} from '../status';
import {DRAW_OFFER_INCOMING, offerEventPlan} from '../offerEvents';
import type {OfferEventType, OpponentGone, OpponentGoneFields} from '../offerEvents';
import {serverErrorMessage} from '../../../services/apiErrors';
import {getToken} from '../../../services/authToken';
import {quietFailure} from '../../../services/failures';
import {useLater} from './useLater';
import {useInviteLink} from './useInviteLink';
import {POLL_EVERY_MS, POLL_TIMEOUT_MS, useServerPoll} from './useServerPoll';
import {useSocketFallback} from './useSocketFallback';
// The poll's own rules, kept importable from here for the hook's callers and tests.
export {CLOCK_RECONCILE_MS, IDLE_POLL_EVERY_MS, POLL_TIMEOUT_MS, reconciledClock} from './useServerPoll';
// The claim panel's drop rule, moved to offerEvents.ts (48.13 step 100), kept importable from here for the hook's tests.
export {opponentGoneOnDrop} from '../offerEvents';
import {berserkFrom, eventForOwnGame, eventForShownGame} from '../gameEvents';
import type {BerserkState, GameEvent, RatingChange} from '../gameEvents';
import {matchStart} from '../matchStart';
import {watchStart} from '../watchStart';
import {httpJoinEndsSearch, resumesSearch, searchPublishedStatus} from '../searchRules';
import {isWithdrawnSearch} from './useOwnLobbyChallenge';
import type {RematchStatus} from '../GameControlsPanel';
import type {ColorPref} from '../boardUtils';

// The player's own draw offer: a shared object, as the opponent's are (offerEvents.ts); the board reads its key.
const DRAW_OFFER_OUTGOING = status('status.drawOfferSent');

// After the player cancels a search, a lobby list that still shows the challenge comes from a poll that started before
// the cancel, not a search to resume (resumeSearch, task 41.26): such a poll ends within POLL_TIMEOUT_MS.
export const RESUME_AFTER_CANCEL_MS = POLL_TIMEOUT_MS + POLL_EVERY_MS;
/**
 * How long a lobby search waits to join again after the server refused its join for a drain (server_draining) and no
 * end of the drain (server_drain_ended) came, ms: the arena page's own repeat (ArenaPages, WAIT_POLL_MS).
 */
export const DRAIN_REJOIN_MS = 2000;
/**
 * Drain refusals in a row a lobby search outlasts: a minute at DRAIN_REJOIN_MS, the longest an update's handover drains
 * (scripts/deploy/update.sh, HANDOVER_DRAIN_S). A longer drain is a stop of the whole site: the search ends with its text.
 */
export const DRAIN_PATIENCE = 30;
/**
 * The HTTP status of a refusal of the join itself (src/api/profile.py: MatchmakingError.to_http(409), the body
 * {detail: {code, params, message}}).
 */
const JOIN_REFUSED_STATUS = 409;
/** The terms of a lobby search, as join_queue and POST /profile/matchmaking/join take them. */
export type SearchTerms = {
    base_time_ms: number;
    increment_ms: number;
    rated: boolean;
};

/** How long a passing notice stays (a declined draw, the board's own start message, "link copied") before it clears. */
const NOTICE_SHOW_MS = 3000;

/**
 * What the hook receives from Chessboard: state values, their setters and ref copies. Refs are needed by WebSocket handlers:
 * they subscribe once and must see the current game, not the one at subscription time. The handlers list every setter,
 * callback and ref they use in their hook dependencies (exhaustive-deps is an error, task 44.10), so each of them must
 * keep its identity across renders - a useState setter, a useCallback over stable values, a useRef object; a new one
 * each render would drop and redo the subscriptions on every move (guarded by Chessboard.test.tsx, "live-game subscriptions").
 */
export interface UseGameSocketOptions {
    /** id of one's own game against a human; null means no such game (free board, bot, spectating). */
    gameId: number | null;
    gameIdRef: React.MutableRefObject<number | null>;
    myColorRef: React.MutableRefObject<'white' | 'black'>;
    /** id of someone else's game the player is watching; null means not a spectator. */
    spectatingGameId: number | null;
    /** A correspondence game holds the board (task 48.36): the poll does not put one's live game over it, and a live game
     *  the socket announces (a pairing, an accepted challenge, one in progress) takes the player to the main board, where
     *  it is played - never under the correspondence game's controls. */
    boardHeld?: boolean;
    /** Game state version on the server (grows with every move): stale snapshots are dropped by it. */
    stateVersionRef: React.MutableRefObject<number>;
    gameOverResult: string | null;
    gameOverResultRef: React.MutableRefObject<string | null>;
    activeBot: BotOpponentId | null;
    currentUsernameRef: React.MutableRefObject<string>;
    /** Code from the /challenge/{code} address: the invitation is accepted right after the page opens. */
    inviteCode: string | undefined;
    navigate: NavigateFunction;
    effectiveWhiteBaseMinutes: number;
    effectiveIncSeconds: number;
    inviteColorPref: ColorPref;
    /** Handicap in a game by link (21.1): the server builds the position or time after the colours are assigned. */
    inviteOdds?: OddsChoice;
    /** Variant of a game by link: ordinary chess or Fischer (21.3; played on this board, task 48.35). */
    inviteVariant?: GameVariant;
    /** Type of new games chosen by the player: rated or friendly. */
    ratedChoice: boolean;
    /** Type of the game currently on the board (comes from the server). */
    setIsRatedGame: (rated: boolean) => void;
    /** "Hourglass clock" of the game on the board (21.1, the hourglass field from the server): the waiting side's clock grows while the mover thinks. */
    setHourglass: (on: boolean) => void;

    setGame: (g: BoardRules) => void;
    setHistory: (h: RulesMove[]) => void;
    setViewIndex: (i: number) => void;
    setGameId: (id: number | null) => void;
    setMyColor: (c: 'white' | 'black') => void;
    setSpectatingGameId: (id: number | null) => void;
    setActiveBot: (id: BotOpponentId | null) => void;
    setWhitePlayer: (p: GamePlayer) => void;
    setBlackPlayer: (p: GamePlayer) => void;
    setRatingInfo: (r: RatingChange | null) => void;
    setGameOverResult: (r: string | null) => void;
    setDrawOfferStatus: React.Dispatch<React.SetStateAction<GameStatus | null>>;
    setRematchStatus: (s: RematchStatus) => void;
    isSearching: boolean;
    setIsSearching: (v: boolean) => void;
    setIsManualFlip: (v: boolean) => void;
    setSelectedSquare: (s: string | null) => void;
    setPendingPromotion: (p: PendingPromotion | null) => void;
    /** Clears the premove; used at the start/end of a game and on a server refusal. */
    clearPremove: () => void;
    /** The clock setters of useClock; the my-active reconcile reads the shown time through the updater form. */
    setWhiteTimeMs: React.Dispatch<React.SetStateAction<number>>;
    setBlackTimeMs: React.Dispatch<React.SetStateAction<number>>;
    setLobbyTab: (t: 'lobby' | 'live') => void;
    setShowInvitePanel: (v: boolean) => void;
    moveStartTime: React.MutableRefObject<number>;
    resetLowTimeWarning: () => void;
    exitBotGame: () => void;
    playAudio: (type: SoundEventType) => void;
    playOutcomeSound: (result: string, playerColor?: 'white' | 'black') => void;
    updateSessionStats: (result: string) => void;
}

const NO_BERSERK: BerserkState = {allowed: false, white: false, black: false};

/**
 * The position of a server snapshot (match_found, spectate_started, move_made, a refused move): the PGN with its move
 * history, else the FEN. A Fischer game (task 48.35) is known by its PGN's Variant header or its Shredder-FEN and plays
 * by the Fischer rules (rules.ts) - with its whole history, for a player and a spectator alike. Null when nothing loads:
 * the board keeps its position.
 */
export function loadSnapshot(data: {pgn?: string | null; fen?: string | null}): BoardRules | null {
    return rulesFromServer(data);
}

/**
 * The claim panel data from a snapshot of one's own game (match_found over WebSocket or HTTP): opponent_gone_ms,
 * claim_after_ms, max_wait_ms (src/services/game_state.opponent_gone_fields); null when the snapshot has none - both
 * players are there.
 */
export function opponentGoneFrom(data: OpponentGoneFields | null | undefined): OpponentGone | null {
    const goneMs = Number(data?.opponent_gone_ms);
    if (data?.game_id == null || data.opponent_gone_ms == null || !Number.isFinite(goneMs)) return null;
    return {
        gameId: Number(data.game_id), since: performance.now() - goneMs,
        claimAfterMs: Number(data.claim_after_ms ?? 0), maxWaitMs: goneMs + Number(data.max_wait_ms ?? 0),
    };
}

export interface UseGameSocketResult {
    berserk: BerserkState;
    /** Play "berserk": half of one's own time without increment for an extra point for a win. */
    handleBerserk: () => void;
    /** The arena of the player's game, null for any other game (snapshotArena). */
    arenaId: number | null;
    /** Below how many half-moves an agreed draw brings no arena points; 0 - no such rule (earlyDraw.ts). */
    earlyDrawPlies: number;
    /** Chat of the game on the board (the last 50 messages); cleared on a new game and when spectating starts. */
    chatMessages: ChatMessageItem[];
    chatInput: string;
    setChatInput: (v: string) => void;
    /** Games in progress (GET /profile/games/live) and lobby challenges (GET /profile/matchmaking/queue), polled. */
    liveGames: LiveGameItem[];
    queuePlayers: QueuePlayer[];
    /** Code of the invitation link from the invite_created event; reset when the game type changes and when a game starts. */
    createdInviteCode: string | null;
    inviteCopied: boolean;
    /** Puts a whole game on the board from a server snapshot: a match_found event or an HTTP response (my-active, join, accept). */
    applyMatchFoundSnapshot: (data: GameEvent, fromSocket?: boolean) => void;
    /** Updates the game in progress from a move snapshot: a move_made event or a fresher my-active response. */
    applyMoveMadeSnapshot: (data: GameEvent) => void;
    /** Publishes a lobby challenge with the chosen control and game type (WebSocket and, for reliability, HTTP). */
    startMatchmaking: () => Promise<void>;
    cancelMatchmaking: () => Promise<void>;
    /**
     * Shows a search the server still holds (the lobby lists the player's own challenge) after the page lost it - a
     * reload or a tab the browser froze and reloaded (task 41.26). Sends nothing: the challenge is already published.
     */
    resumeSearch: (params: SearchTerms) => void;
    /** Accepts someone else's lobby challenge; the game starts on match_found or on the HTTP response. */
    /** Accepts a lobby challenge by its ticket (task 39.214a). */
    acceptChallenge: (ticket: string) => Promise<void>;
    /** Asks the server to create an invitation link (create_invite); the code arrives in an invite_created event. */
    handleCreatePrivateInvite: () => void;
    handleCopyInviteLink: () => void;
    /**
     * Withdraws the player's own invitation (a link or a direct challenge, owner's report of 11.12.2026): POST
     * /profile/matchmaking/invite/{code}/cancel. ``code`` - the invitation to withdraw (a direct challenge keeps its
     * own: the link in the panel is cleared when the game type changes, the sent challenge is not); without it, the link
     * in the panel. The link is dropped at once; a 404 (accepted or expired meanwhile) is quiet - an accepted one
     * arrives as match_found anyway.
     */
    cancelPrivateInvite: (code?: string | null) => void;
    /** Asks the server to make the player a spectator of a game; the board switches on the spectate_started event. */
    handleSpectateGame: (targetGameId: number) => void;
    handleSendChatMessage: () => void;
    handleSendChatPreset: (preset: ChatPresetId) => void;
    handleAcceptRematch: () => void;
    handleDeclineRematch: () => void;
    handleOfferDraw: () => void;
    acceptDraw: () => void;
    declineDraw: () => void;
    /** The opponent is disconnected from one's own game; null while they are here (task 41.4). */
    opponentGone: OpponentGone | null;
    /** Claims a win or a draw once the opponent has been gone long enough (claim_abandoned). */
    claimAbandoned: (claim: 'win' | 'draw') => void;
}

/**
 * Game against a human, lobby, spectating and chat for the main board (details and data sources are at the start of the file).
 * Works only for a signed-in player: without a token the connection is not opened, only the lobby lists are polled.
 */
export function useGameSocket({
    gameId, gameIdRef, myColorRef, spectatingGameId, boardHeld = false, stateVersionRef,
    gameOverResult, gameOverResultRef, activeBot, currentUsernameRef, inviteCode, navigate,
    effectiveWhiteBaseMinutes, effectiveIncSeconds, inviteColorPref, inviteOdds, inviteVariant = 'standard',
    ratedChoice, setIsRatedGame, setHourglass,
    setGame, setHistory, setViewIndex, setGameId, setMyColor, setSpectatingGameId,
    setWhitePlayer, setBlackPlayer, setRatingInfo, setGameOverResult,
    setDrawOfferStatus, setRematchStatus, isSearching, setIsSearching, setIsManualFlip, setSelectedSquare,
    setPendingPromotion, clearPremove, setWhiteTimeMs, setBlackTimeMs,
    setLobbyTab, setShowInvitePanel, moveStartTime, resetLowTimeWarning,
    exitBotGame, playAudio, playOutcomeSound, updateSessionStats,
}: UseGameSocketOptions): UseGameSocketResult {
    const [chatMessages, setChatMessages] = useState<ChatMessageItem[]>([]);
    const [opponentGone, setOpponentGone] = useState<OpponentGone | null>(null);
    // The arena of the player's game (snapshotArena): after the game a big button leads back to its table.
    const [arenaId, setArenaId] = useState<number | null>(null);
    const [chatInput, setChatInput] = useState('');
    const [liveGames, setLiveGames] = useState<LiveGameItem[]>([]);
    const [queuePlayers, setQueuePlayers] = useState<QueuePlayer[]>([]);
    // The player's own invitation link: its code, the "copied" mark and the create / copy / withdraw actions (step 82).
    const {
        createdInviteCode, setCreatedInviteCode, inviteCopied, copyInviteLink,
        handleCreatePrivateInvite, handleCopyInviteLink, cancelPrivateInvite,
    } = useInviteLink({
        baseMinutes: effectiveWhiteBaseMinutes, incSeconds: effectiveIncSeconds, colorPref: inviteColorPref,
        rated: ratedChoice, odds: inviteOdds, variant: inviteVariant,
    });
    const [berserk, setBerserk] = useState<BerserkState>(NO_BERSERK);
    // The arena's early-draw threshold in half-moves (task 46.6); 0 outside an arena and for a spectator.
    const [earlyDrawPlies, setEarlyDrawPlies] = useState(0);

    // Self-clearing statuses: their timers die with the board (task 42.20).
    const later = useLater();

    // WebSocket handlers outlive a single render, so current values are read from refs.
    const spectatingRef = useRef<number | null>(spectatingGameId);
    // The game this tab last asked to watch and has no answer for yet: its refusal is shown here, not in other tabs.
    const spectateAskedRef = useRef<number | null>(null);
    useEffect(() => {
        spectatingRef.current = spectatingGameId;
    }, [spectatingGameId]);
    // This page is a board (task 45.13): while it is shown the server counts the player at the game; leaving it for
    // another page tells the opponent the player left and takes a lobby challenge down. A correspondence game or a simul
    // board holding it is not the live game's board (cold audit 27.12, task 39.199): the live opponent may claim then.
    useEffect(() => {
        if (boardHeld) return undefined;
        gameSocket.setBoard(true);
        return () => gameSocket.setBoard(false);
    }, [boardHeld]);
    // A live game of this player is on the board (not a bot game, not spectating, not over): the server pings, and the
    // socket's watchdog replaces a silent, half-open connection (task 43.13, P2-09).
    const liveGame = Boolean(gameId) && !gameOverResult && !spectatingGameId && !activeBot;
    useEffect(() => {
        gameSocket.setLiveGame(liveGame);
        return () => gameSocket.setLiveGame(false);
    }, [liveGame]);
    const isSearchingRef = useRef(isSearching);
    useEffect(() => {
        isSearchingRef.current = isSearching;
    }, [isSearching]);
    // Each choice of what the board shows next - a search of one's own, accepting a challenge or an invitation, watching
    // a game - takes the next number: the delayed HTTP repeat of an accept acts only while that accept is still the
    // latest such choice (task 39.128). A bot game started since is one too, read from activeBotRef.
    const lobbyActionRef = useRef(0);
    const activeBotRef = useRef(activeBot);
    useEffect(() => {
        activeBotRef.current = activeBot;
    }, [activeBot]);
    // Parameters of the current search, to put the challenge back in the lobby after a WebSocket reconnect.
    const searchParamsRef = useRef<SearchTerms | null>(null);
    // The search starts and ends here only: its terms, the ref the socket handlers read and the screen change together,
    // so no handler sees a search the screen already ended (the effect above only follows the state after a render).
    // A search the server refused for a drain (task 39.130): the refusals in a row (0 - not paused) and the number of the
    // pending repeat; anything that settles the search (an ack, a new search, the end of the drain) moves the number on,
    // so a repeat already scheduled finds it changed and sends nothing. A search that ended needs neither: rejoinSearch
    // sends nothing without a search, and the next search starts from zero.
    const drainRefusalsRef = useRef(0);
    const drainRepeatRef = useRef(0);
    // This tab's join_queue went over the socket and has no answer yet (TabGames.joinPending, serverRefusal.ts).
    const joinPendingRef = useRef(false);
    const settleDrainPause = () => {
        drainRefusalsRef.current = 0;
        drainRepeatRef.current += 1;
    };
    const startSearching = useCallback((terms: SearchTerms) => {
        settleDrainPause();
        searchParamsRef.current = terms;
        isSearchingRef.current = true;
        setIsSearching(true);
        setLobbyTab('lobby');
    }, [setIsSearching, setLobbyTab]);
    const stopSearching = useCallback(() => {
        joinPendingRef.current = false;
        searchParamsRef.current = null;
        isSearchingRef.current = false;
        setIsSearching(false);
    }, [setIsSearching]);
    // When the player last ended a search themselves (or a drain outlasted DRAIN_PATIENCE): a lobby poll already in flight
    // may still list the withdrawn challenge, and resumeSearch must not bring it back. Monotonic (performance.now()),
    // never ended before.
    const searchEndedAtRef = useRef(Number.NEGATIVE_INFINITY);
    // Puts this very search back in the queue (a reconnect, the end of a drain); nothing once it ended or a game started.
    const rejoinSearch = useCallback(() => {
        const params = searchParamsRef.current;
        if (!params || !isSearchingRef.current || gameIdRef.current) return;
        joinPendingRef.current = true;
        gameSocket.send('join_queue', params);
    }, [gameIdRef]);
    // The server refused this tab's join for a drain (SEARCH_PAUSING_CODES, task 39.130): the search stays on and joins
    // again DRAIN_REJOIN_MS later unless the end of the drain (server_drain_ended) re-joined it first. Past DRAIN_PATIENCE
    // refusals in a row the whole site is stopping: the search ends like a cancel - the server is told to drop any
    // challenge it still holds, and a lobby poll still listing it does not bring it back (resumeSearch) - with the
    // refusal's text left on the status line.
    const pauseSearchForDrain = useCallback(() => {
        if (!searchParamsRef.current || !isSearchingRef.current || gameIdRef.current) return;
        drainRefusalsRef.current += 1;
        if (drainRefusalsRef.current > DRAIN_PATIENCE) {
            stopSearching();
            searchEndedAtRef.current = performance.now();
            gameSocket.send('leave_queue', {});
            return;
        }
        const repeat = ++drainRepeatRef.current;
        later(() => {
            if (drainRepeatRef.current === repeat) rejoinSearch();
        }, DRAIN_REJOIN_MS);
    }, [gameIdRef, later, rejoinSearch, stopSearching]);
    const endDrainPause = useCallback(() => {
        if (drainRefusalsRef.current === 0) return;  // a search the queue holds is left as it is: no re-join
        settleDrainPause();
        rejoinSearch();
    }, [rejoinSearch]);
    // How many polls in a row the server found no active game although one is running on screen (see MISSING_GAME_POLLS).
    const missingActivePollsRef = useRef(0);

    /**
     * The event refers to the game currently on the board (one's own or one being watched).
     * Without this check a late game_over of the previous game would end the new one (a rematch),
     * and moves of a game the player was watching before starting their own would land on their board.
     */
    // Which game an event is about, read at the moment it arrives (gameEvents.ts: the shown game, the player's own).
    const isCurrentGameEvent = useCallback((data: GameEvent): boolean =>
        eventForShownGame(data, gameIdRef.current, spectatingRef.current), [gameIdRef]);
    const isOwnGameEvent = useCallback((data: GameEvent): boolean => eventForOwnGame(data, gameIdRef.current), [gameIdRef]);

    // The move in hand is dropped - an open promotion choice and the premoves - when the game on the board ends or another
    // one takes its place (as Chessboard's own dropMoveInHand does for the player's actions).
    const dropMoveInHand = useCallback(() => {
        setPendingPromotion(null);
        clearPremove();
    }, [setPendingPromotion, clearPremove]);

    // Another game takes the board (a new match, the start of watching): nothing of the previous one is inherited - its
    // result, rating change, chat, rematch state, a manual flip, a selected square, a promotion choice or a premove.
    const forgetPreviousGame = useCallback(() => {
        setChatMessages([]);
        setIsManualFlip(false);
        setRatingInfo(null);
        gameOverResultRef.current = null;
        setGameOverResult(null);
        setRematchStatus('none');
        setSelectedSquare(null);
        dropMoveInHand();
    }, [setIsManualFlip, setRatingInfo, gameOverResultRef, setGameOverResult, setRematchStatus, setSelectedSquare, dropMoveInHand]);

    // The last position the server gave the board - every server position goes through showLivePosition. A refused move
    // without a position goes back to it (task 39.185); the board's own moves never change it (tryMove plays on a copy).
    const lastServerGameRef = useRef<BoardRules | null>(null);
    // A server position becomes the live one on the board: the position, its move list and the view at the last move.
    // A caller that already has the move list passes it, so it is not computed twice on every move.
    const showLivePosition = useCallback((position: BoardRules, moves: RulesMove[] = position.history({verbose: true})) => {
        lastServerGameRef.current = position;
        setGame(position);
        setHistory(moves);
        setViewIndex(-1);
    }, [setGame, setHistory, setViewIndex]);

    // The watched game leaves the board (the server refused it, or the player starts a search): no game is watched, and
    // the board is empty.
    const clearWatchedGame = useCallback(() => {
        spectatingRef.current = null;
        setSpectatingGameId(null);
        showLivePosition(newRules(false));
    }, [setSpectatingGameId, showLivePosition]);

    /** Ends the game on screen: result, sound and statistics, once per game. */
    const concludeGame = useCallback((data: GameEvent) => {
        dropMoveInHand();
        // The result may have already arrived (move_made with game_over, then game_over): we do not announce or
        // count it a second time. The ref is updated immediately: the component's effect fires later.
        const alreadyOver = Boolean(gameOverResultRef.current);
        gameOverResultRef.current = data.result;
        setGameOverResult(data.result);
        setRatingInfo(data);
        if (alreadyOver) return;
        if (gameIdRef.current !== null) {
            playOutcomeSound(data.result);
            updateSessionStats(data.result);
        } else {
            // Spectator: someone else's game does not go into their statistics and does not sound like a win/loss.
            playAudio('draw');
        }
    }, [gameOverResultRef, setGameOverResult, setRatingInfo, gameIdRef,
        playOutcomeSound, updateSessionStats, playAudio, dropMoveInHand]);

    // A whole-game snapshot: a new game (start, rematch, accepted challenge) or restoring one's own game in progress
    // after a page reload. The position is taken from the server PGN (with move history), and from the FEN if parsing fails.
    // fromSocket: the snapshot is the WebSocket match_found (fresh, in order with the other events), not an HTTP answer.
    // Read by the socket handler, which subscribes once.
    const boardHeldRef = useRef(boardHeld);
    boardHeldRef.current = boardHeld;

    const applyMatchFoundSnapshot = useCallback((data: GameEvent, fromSocket = false) => {
        if (!data) return;
        // Whether the snapshot applies, the game is new to the board or the shown move stays (gameSnapshot.ts,
        // matchSnapshotStep). A Fischer Random game is played here too, by its own rules (loadSnapshot, task 48.35).
        const step = matchSnapshotStep(data, gameIdRef.current, stateVersionRef.current, (id) => gameSocket.hasUnansweredMove(id));
        if (step.kind === 'ignore') return;
        const {gameId: incomingGid, version: ver, isNewMatch, keepBoard} = step;
        // The position: the PGN with its moves, else the FEN (loadSnapshot, the rule of the other snapshots); one that does not
        // load gives the starting position instead of throwing half-way through this handler (48.13 step 92). keepBoard:
        // the shown position stays - the move on it is on its way to the server.
        const restoredGame = keepBoard ? newRules(false) : (loadSnapshot(data) ?? newRules(data.variant === 'chess960'));
        // The colour, the marks and the line under the board are matchStart's (matchStart.ts, 48.13 step 102).
        const start = matchStart(data, isNewMatch, restoredGame.history().length);

        if (spectatingRef.current) {
            gameSocket.send('leave_spectate', {game_id: spectatingRef.current});
            spectatingRef.current = null;
        }
        stopSearching();
        missingActivePollsRef.current = 0;

        setSpectatingGameId(null);
        setCreatedInviteCode(null);
        setShowInvitePanel(false);
        exitBotGame();

        if (isNewMatch) {
            resetLowTimeWarning();
            forgetPreviousGame();
        }

        gameIdRef.current = incomingGid;
        setGameId(incomingGid);
        // The chat so far (task 44.8): after a reload or a reconnect the dialogue comes back from the server.
        requestChatHistory(incomingGid);
        setIsRatedGame(start.rated);
        // A snapshot of the same game without these marks (an HTTP poll) does not erase what is already known.
        if (start.berserk) setBerserk(start.berserk);
        if (start.earlyDrawPlies !== undefined) setEarlyDrawPlies(start.earlyDrawPlies);
        if (start.hourglass !== undefined) setHourglass(start.hourglass);
        setArenaId((shown) => snapshotArena(data, shown, isNewMatch));
        // The opponent dropped out before this snapshot (task 41.4): the claim panel comes back - from a reconnect's
        // match_found and from an HTTP snapshot alike (task 51.3). Only the socket's match_found (or a new game) clears
        // it: an HTTP answer computed before an opponent_disconnected event may arrive after it (review of #863), so a
        // poll only ever sets the panel; its clearing stays with the socket events.
        const gone = opponentGoneFrom(data);
        if (gone || fromSocket || isNewMatch) setOpponentGone(gone);
        myColorRef.current = start.color;
        setMyColor(start.color);
        stateVersionRef.current = ver;

        const clocks = snapshotClocks(data);
        setWhiteTimeMs(clocks.white);
        setBlackTimeMs(clocks.black);

        const players = snapshotPlayers(data);
        if (players.white) setWhitePlayer(players.white);
        if (players.black) setBlackPlayer(players.black);

        if (!keepBoard) {
            showLivePosition(restoredGame);
        }
        moveStartTime.current = performance.now();

        // "Game started" - its sound and status - only for a game with no move yet (task 39.60, owner report 09.12); a draw
        // offer made before a page reload or a connection drop is still in force (matchStart).
        const line = start.status;
        if (line.kind === 'started') {
            const {startMessage} = line;
            setDrawOfferStatus(line.status);
            // A player in another tab or program gets a louder signal, a notification and a blinking title (44.15).
            if (!alertGameStart({title: t('gameStartAlert.title'), body: t('gameStartAlert.body')})) playAudio('start');
            // We remove only our own message: within 3 s another status could have taken its place.
            later(() => setDrawOfferStatus(prev => (prev === startMessage ? null : prev)), NOTICE_SHOW_MS);
        } else if (line.kind === 'drawOffered') {
            setDrawOfferStatus(DRAW_OFFER_INCOMING);
        } else if (fromSocket) {
            // The reconnect snapshot, built before this socket's actions (task 39.188): an own offer it does not show and the
            // socket no longer has on its way is gone - lost with a dead socket, declined or erased by a move meanwhile.
            const offerOnItsWay = gameSocket.hasKeptAction(incomingGid, 'offer_draw');
            setDrawOfferStatus(prev => drawStatusAfterSnapshot(prev, data, offerOnItsWay));
        } else {
            setDrawOfferStatus(prev => (hasStatusKey(prev, 'status.drawOffered') ? null : prev));
        }
    }, [playAudio, later, gameIdRef, myColorRef, stateVersionRef, moveStartTime, forgetPreviousGame,
        exitBotGame, resetLowTimeWarning, setGameId, setMyColor,
        setSpectatingGameId, setWhitePlayer, setBlackPlayer, setDrawOfferStatus, setHourglass, setIsRatedGame,
        setShowInvitePanel, setWhiteTimeMs, setBlackTimeMs, setCreatedInviteCode, showLivePosition, stopSearching]);

    // The clocks an event carries (a move, the end, berserk), each side only when the event names it (step 68).
    const applyEventClocks = useCallback((data: Pick<SnapshotFields, 'white_time_ms' | 'black_time_ms'>) => {
        const clocks = eventClocks(data);
        if (clocks.white !== undefined) setWhiteTimeMs(clocks.white);
        if (clocks.black !== undefined) setBlackTimeMs(clocks.black);
    }, [setWhiteTimeMs, setBlackTimeMs]);

    // Snapshot after a move (one's own or the opponent's): the state version, both sides' clocks and the position all come from the server.
    // One's own move is already shown on the board in advance; this snapshot confirms it and sets exact clocks.
    const applyMoveMadeSnapshot = useCallback((data: GameEvent) => {
        // A late or repeated event (a resend, a second channel) must not take the board back or replay a sound.
        const step = versionStep(data, stateVersionRef.current);
        if (!step.apply) return;
        stateVersionRef.current = step.version;
        applyEventClocks(data);
        moveStartTime.current = performance.now();

        const nextGame = loadSnapshot(data);

        if (nextGame) {
            const newHistory = nextGame.history({verbose: true});
            showLivePosition(nextGame, newHistory);
            // Not on the final move: only the outcome is played then (gameSnapshot.moveSoundSan).
            const soundSan = moveSoundSan(data, newHistory);
            if (soundSan !== null) playAudio(resolveMoveSound(soundSan));

            // A move answers a draw offer with a refusal (the server withdraws it): the move of the one to whom
            // the offer was made. The offerer's own move does not cancel the offer.
            const moverIsMe = otherColor(turnColor(nextGame)) === myColorRef.current;
            setDrawOfferStatus(prev => drawStatusAfterMove(prev, moverIsMe));
        }

        if (data.game_over) {
            concludeGame(data);
        }
    }, [playAudio, concludeGame, myColorRef, stateVersionRef, moveStartTime,
        setDrawOfferStatus, applyEventClocks, showLivePosition]);

    // Connecting to the WebSocket and subscribing to server events; when the board unmounts the subscriptions are removed, but
    // the connection itself stays (there is one per tab and notifications need it too).
    useEffect(() => {
        const token = getToken();
        if (!token) return;

        gameSocket.connect(token);

        const handleMatchFound = (data: GameEvent) => {
            if (boardHeldRef.current) {
                navigate('/');   // the main board there reads the game again (my-active, the socket's next snapshot)
                return;
            }
            applyMatchFoundSnapshot(data, true);
        };

        // The opponent's offers and presence (task 41.4; task 48.13, step 100): offerEventPlan (offerEvents.ts) decides
        // from the event and where the game stands; the hook applies the plan to the board's state, plays the sound and
        // keeps the timer of a passing notice. A spectator does not get these events.
        const handleOfferEvent = (type: OfferEventType) => (data: GameEvent) => {
            const plan = offerEventPlan(type, data, {
                ownGame: isOwnGameEvent(data), gameOver: Boolean(gameOverResultRef.current), now: performance.now(),
            });
            if (!plan) return;
            if (plan.drawStatus) setDrawOfferStatus(plan.drawStatus);
            if (plan.rematch) setRematchStatus(plan.rematch);
            if (plan.opponentGone !== undefined) setOpponentGone(plan.opponentGone);
            if (plan.sound) playAudio(plan.sound);
            const {drawStatusLater} = plan;
            if (drawStatusLater) later(() => setDrawOfferStatus(drawStatusLater), NOTICE_SHOW_MS);
        };

        const handleMoveMade = (data: GameEvent) => {
            if (!isCurrentGameEvent(data)) return;
            applyMoveMadeSnapshot(data);
        };

        const handleGameOver = (data: GameEvent) => {
            if (!isCurrentGameEvent(data)) return;
            setOpponentGone(null);
            concludeGame(data);
            applyEventClocks(data);
            // An arena no-show is a win for the other side (task 46.5): said as such, not as "aborted".
            const summary = describeNoShow(data.no_show, isOwnGameEvent(data) ? myColorRef.current : null)
                ?? describeGameOver(data.result, data.reason);
            if (summary) setDrawOfferStatus(summary);
        };

        // Berserk (one's own or the opponent's): new clocks and a mark on the player.
        const handleBerserkEvent = (data: GameEvent) => {
            if (!isCurrentGameEvent(data) || gameOverResultRef.current) return;
            applyEventClocks(data);
            setBerserk(berserkFrom(data));
        };

        // The clocks after the server compensated an outage (task 42.17): this screen kept counting down while the server
        // could not. Only for the position shown (the same state_version) - a newer move brings its own clocks. An own
        // move still on its way keeps the old version, so the sync applies: its clocks are right for the position the
        // server has, and the move's snapshot replaces them a moment later.
        const handleClockSync = (data: {game_id?: number; state_version?: number; white_time_ms?: number; black_time_ms?: number}) => {
            if (!isCurrentGameEvent(data) || gameOverResultRef.current) return;
            const clocks = clockSyncClocks(data, stateVersionRef.current);
            if (!clocks) return;
            setWhiteTimeMs(clocks.white);
            setBlackTimeMs(clocks.black);
        };

        // The server sends connected on every (re)connection. On a drop it removes the player's challenge
        // from the lobby, while the screen would keep showing "searching": we put the challenge back. A spectator asks
        // for its game again (watchToRenew, audit 39.253): spectate_started brings the fresh state, spectate_unavailable
        // takes a game that ended meanwhile off the board.
        const handleConnected = () => {
            rejoinSearch();
            const renew = watchToRenew(spectatingRef.current, spectateAskedRef.current, gameIdRef.current,
                Boolean(gameOverResultRef.current));
            if (renew === null) return;
            spectateAskedRef.current = renew;
            gameSocket.send('spectate_game', {game_id: renew});
        };

        // The server created an invitation: the link is copied to the clipboard at once (if the browser allows).
        const handleInviteCreated = (data: GameEvent) => {
            if (data.code) {
                setCreatedInviteCode(data.code);
                copyInviteLink(data.code, NOTICE_SHOW_MS);
                playAudio('offer');
            }
        };

        const handleQueueJoined = () => {
            queueAckRef.current = true;  // the socket delivered the join: no HTTP fallback (startMatchmaking)
            joinPendingRef.current = false;
            settleDrainPause();          // the queue holds the challenge: a drain's pending repeat is not needed
        };

        // The server took the player's rated challenge down on its own (task 39.189: the fair-play flag; the reason
        // reaches the player as the fair-play notice). A tab searching on those terms ends the search like a cancel: a
        // lobby poll in flight does not bring it back (resumeSearch), and a reconnect does not re-join it. A join of
        // this tab still on its way would publish the challenge again after the withdrawal, so it is left at once (the
        // socket keeps the order: the leave arrives after that join).
        const handleChallengeWithdrawn = (data: GameEvent & {rated?: boolean}) => {
            const search = searchParamsRef.current;
            if (!search || !isSearchingRef.current || gameIdRef.current || !isWithdrawnSearch(search, data)) return;
            if (joinPendingRef.current) gameSocket.send('leave_queue', {});
            stopSearching();
            searchEndedAtRef.current = performance.now();
        };

        // The server made the player a spectator and sent a snapshot of someone else's game: players, clocks, position.
        const handleSpectateStarted = (data: GameEvent) => {
            // Only the tab that asked for this game applies the answer, once; a tab whose own game started meanwhile
            // gives the watch back (serverRefusal.ts, spectateAnswerStep).
            const step = spectateAnswerStep(Number(data.game_id), spectateAskedRef.current, gameIdRef.current,
                Boolean(gameOverResultRef.current));
            if (step === 'ignore') return;
            spectateAskedRef.current = null;
            if (step === 'leave') {
                gameSocket.send('leave_spectate', {game_id: data.game_id});
                return;
            }
            // What the watched game sets on the board is watchStart's (watchStart.ts, task 48.13, step 101); what a
            // spectator never inherits is the hook's own, in the order it always had.
            const start = watchStart(data);
            if (start.gameId === spectatingRef.current) {
                // The same game again: the watch renewed after a reconnect (audit 39.253). The board follows the server
                // - players, clocks and a newer position - but keeps what the spectator had: the chat (a spectator
                // cannot ask for its history), the flip, the move in view. A snapshot older than a move already shown
                // (a move_made sent after the server's join overtook it) changes nothing.
                if (start.stateVersion < stateVersionRef.current) return;
                setWhitePlayer(start.white);
                setBlackPlayer(start.black);
                setWhiteTimeMs(start.whiteTimeMs);
                setBlackTimeMs(start.blackTimeMs);
                if (start.stateVersion === stateVersionRef.current) return;
                stateVersionRef.current = start.stateVersion;
                const renewed = loadSnapshot(data);
                if (renewed) showLivePosition(renewed);
                return;
            }
            exitBotGame();
            gameIdRef.current = null;
            setGameId(null);
            spectatingRef.current = start.gameId;
            setSpectatingGameId(start.gameId);
            // The watched game's own version: move events older than it are ignored (applyMoveMadeSnapshot).
            stateVersionRef.current = start.stateVersion;
            setIsRatedGame(start.rated);
            setBerserk(start.berserk);
            setEarlyDrawPlies(0);  // a spectator offers no draw
            setHourglass(start.hourglass);
            setArenaId(null);      // a watched game leads nowhere back: the button is the players' own
            // A spectator always watches from White's side and does not inherit the state of a previous game.
            myColorRef.current = 'white';
            setMyColor('white');
            forgetPreviousGame();
            setWhitePlayer(start.white);
            setBlackPlayer(start.black);
            setWhiteTimeMs(start.whiteTimeMs);
            setBlackTimeMs(start.blackTimeMs);

            const restored = loadSnapshot(data) ?? newRules(start.chess960);
            showLivePosition(restored);
            setDrawOfferStatus(start.status);
            playAudio('start');
        };

        // The chat so far, asked for when a game opens (task 44.8): merged with what arrived live, each message once.
        const handleChatHistory = (data: GameEvent) => {
            if (!isCurrentGameEvent(data)) return;
            setChatMessages(prev => mergeChat(prev, chatHistoryFrom(data)));
        };

        // Chat message (one's own also comes back as an echo from the server). The last 50 are kept in memory; a quick phrase is stored as a code.
        const handleChatMessage = (data: GameEvent) => {
            if (!isCurrentGameEvent(data)) return;
            const item = chatItemFrom(data);
            if (item) {
                setChatMessages(prev => appendChat(prev, item));
                if (item.sender !== currentUsernameRef.current) {
                    playAudio('chat');
                }
            }
        };

        // A position of one's own game from outside move_made - a refused move or a move_ack - checked by the caller
        // with isOwnGamePosition: the board, its history and the version the next move is sent with.
        const putServerPosition = (data: ServerPosition) => {
            const synced = loadSnapshot(data);
            if (synced) showLivePosition(synced);
            if (data.state_version != null) {
                const ver = Number(data.state_version);
                stateVersionRef.current = ver;
            }
        };

        // The answer to a resent move (the same command_id, applied once - websockets._move_ack): its position is the
        // server's current one, so the board shows it at once instead of waiting for the poll. Only a newer position of
        // this tab's own game, and only the pieces: the ack carries no clocks, san or game_over, so the version is NOT
        // advanced - the move_made of that version (if it still comes) or the next poll applies in full, with clocks,
        // sound, the draw-offer reset and the result (review of #863). A sound was already played for the move.
        const handleMoveAck = (data: ServerPosition) => {
            if (!isOwnGamePosition(data, gameIdRef.current, spectatingRef.current, stateVersionRef.current)) return;
            if (data.state_version == null || Number(data.state_version) <= stateVersionRef.current) return;
            const synced = loadSnapshot(data);
            if (!synced) return;
            showLivePosition(synced);
        };

        // A lobby action that waited too long for the connection was not sent (gameSocket, task 39.71). Each undoes what
        // it had started on this board - the seek ends the search (before the server's "connected" could re-join it),
        // a rematch offer stops waiting, a watch request is forgotten - and the board says why; an accept of a rematch,
        // a challenge or an invitation only says it, so the player can try again.
        const handleActionExpired = (data: {action?: unknown}) => {
            if (data.action === 'join_queue') {
                stopSearching();
            } else if (data.action === 'offer_rematch') {
                setRematchStatus('none');
            } else if (data.action === 'spectate_game') {
                spectateAskedRef.current = null;
            }
            setDrawOfferStatus({key: 'board.connection.actionExpired'});
        };

        // A refusal (the "error" event): the rules of what this tab does with it are serverRefusal.ts (refusalPlan); here
        // they are applied to the board, the watching and the search.
        const handleServerError = (data: GameEvent) => {
            console.warn('Server rejected the action:', data);
            if (isResentOfferRefusal(data, gameIdRef.current, (id) => gameSocket.wasResentDrawOffer(id))) {
                setDrawOfferStatus(prev => (hasStatusKey(prev, 'status.drawOfferSent') ? null : prev));
                return;
            }
            // Asked only for a refused move of this tab (gameSocket forgot it before this listener ran, task 39.185).
            const refusedOwnMove = typeof data.command_id === 'string' && gameSocket.wasRefused(data.command_id);
            const plan = refusalPlan(data, {
                ownGame: gameIdRef.current, ownFinished: Boolean(gameOverResultRef.current), watching: spectatingRef.current,
                askedToWatch: spectateAskedRef.current, shownVersion: stateVersionRef.current,
                joinPending: joinPendingRef.current,
                refusedOwnMove,
                moveOnItsWay: refusedOwnMove && gameIdRef.current !== null && gameSocket.hasUnansweredMove(gameIdRef.current),
            });
            if (!plan) return;
            if (plan.showMessage && data.code) {
                // The text comes from the catalog by code; the server's English text only for an unknown code.
                const message = serverErrorMessage(data.code, data.params, data.message);
                if (message) setDrawOfferStatus(message);
            }
            if (plan.forgetWatchRequest) spectateAskedRef.current = null;
            if (plan.leaveWatchedGame) clearWatchedGame();
            if (plan.endSearch) stopSearching();
            if (plan.pauseSearch) {
                joinPendingRef.current = false;  // the refusal answered this tab's join
                pauseSearchForDrain();
            }
            if (plan.takeBackMove) {
                clearPremove();
                playAudio('illegal');
                putServerPosition(data);
            }
            // A move refused without a position (task 39.185): the board leaves the move it showed at once and shows the
            // last position the server gave it, a copy; the version stays, so the next move goes from it. If the move did
            // go in after all, the next my-active poll finds a newer version and catches up (activePollStep).
            if (plan.restoreLastPosition && lastServerGameRef.current) {
                clearPremove();
                playAudio('illegal');
                showLivePosition(cloneChessInstance(lastServerGameRef.current));
            }
        };

        return listenAll({
            'connected': handleConnected,
            'match_found': handleMatchFound,
            'move_made': handleMoveMade,
            'game_over': handleGameOver,
            'berserk': handleBerserkEvent,
            'draw_offered': handleOfferEvent('draw_offered'),
            'draw_declined': handleOfferEvent('draw_declined'),
            'rematch_offered': handleOfferEvent('rematch_offered'),
            'rematch_declined': handleOfferEvent('rematch_declined'),
            'invite_created': handleInviteCreated,
            'spectate_started': handleSpectateStarted,
            'queue_joined': handleQueueJoined,
            'challenge_withdrawn': handleChallengeWithdrawn,
            'server_drain_ended': endDrainPause,
            'chat_message': handleChatMessage,
            'chat_history': handleChatHistory,
            'opponent_disconnected': handleOfferEvent('opponent_disconnected'),
            'opponent_reconnected': handleOfferEvent('opponent_reconnected'),
            'error': handleServerError,
            'move_ack': handleMoveAck,
            'clock_sync': handleClockSync,
            [ACTION_EXPIRED_EVENT]: handleActionExpired,
        });
    }, [applyMatchFoundSnapshot, applyMoveMadeSnapshot, applyEventClocks, copyInviteLink, concludeGame,
        isCurrentGameEvent, isOwnGameEvent, forgetPreviousGame, clearWatchedGame, showLivePosition, stopSearching,
        rejoinSearch, pauseSearchForDrain, endDrainPause,
        exitBotGame, playAudio, later, gameIdRef, myColorRef, stateVersionRef, gameOverResultRef, currentUsernameRef,
        clearPremove, setGameId, setMyColor, setSpectatingGameId, setWhitePlayer,
        setBlackPlayer, setDrawOfferStatus, setRematchStatus, setHourglass, setIsRatedGame,
        setWhiteTimeMs, setBlackTimeMs, setCreatedInviteCode, navigate]);

    // The page was opened by an invitation link /challenge/{code}: we accept the invitation (accept_invite) and remove
    // the code from the address. The action is sent 450 ms after the page opens; leaving the page earlier cancels it.
    // A guest signs in first (the sign-in window is opened by App.tsx); after sign-in the board is recreated and the effect fires.
    useEffect(() => {
        if (!inviteCode || !getToken()) return;
        const timer = setTimeout(() => {
            lobbyActionRef.current += 1;  // an earlier accept is left behind (acceptChallenge)
            gameSocket.send('accept_invite', {code: inviteCode});
            navigate('/', {replace: true});
        }, 450);
        return () => clearTimeout(timer);
    }, [inviteCode, navigate]);

    /**
     * The game ended on the server, but game_over did not reach the client: we take the result over HTTP.
     * While the result is not recorded in the DB (status IN_PROGRESS), we do nothing and ask again.
     */
    const concludeMissedGame = useCallback(async (missedGameId: number, signal?: AbortSignal) => {
        const res = await apiResponse(`/profile/games/${missedGameId}/summary`, {signal});
        if (!res.ok) return;
        const summary = await res.json();
        const result = missedGameResult(summary);
        if (result === null) return;
        if (gameIdRef.current !== missedGameId || gameOverResultRef.current) return;

        missingActivePollsRef.current = 0;
        concludeGame({...summary, result});
        setDrawOfferStatus(describeGameOver(result, summary.termination));
    }, [gameIdRef, gameOverResultRef, concludeGame, setDrawOfferStatus]);

    // Polling the server: the WebSocket's safety net and the source of the lobby lists (useServerPoll.ts, step 81).
    useServerPoll({
        activeBot, spectatingGameId, boardHeld, gameIdRef, stateVersionRef, gameOverResultRef, isSearchingRef, missingActivePollsRef,
        applyMatchFoundSnapshot, applyMoveMadeSnapshot, concludeMissedGame, setWhiteTimeMs, setBlackTimeMs,
        setQueuePlayers, setLiveGames,
    });

    // The delayed HTTP repeat of a socket action that had no effect (useSocketFallback.ts, step 89).
    const fallbackLater = useSocketFallback();
    // The server answered join_queue with queue_joined: the socket did deliver it, no HTTP repeat is needed.
    const queueAckRef = useRef(false);

    /**
     * The queue join over HTTP (no socket, or the socket did not deliver); a snapshot of an active game is applied.
     * apiResponse adds the session token and the JSON content type itself (services/http.ts).
     */
    const joinOverHttp = useCallback(async (terms: SearchTerms) => {
        if (getToken()) {
            try {
                const res = await apiResponse(`/profile/matchmaking/join`, {method: 'POST', body: JSON.stringify(terms)});
                if (res.ok) {
                    const data = await res.json();
                    if (data && data.active && data.game_id) {
                        applyMatchFoundSnapshot(data);
                    }
                } else if (res.status === JOIN_REFUSED_STATUS) {
                    // The join's own refusal, this tab's answer (task 39.132, review): a search-ending code ends this
                    // search with its text, as over the socket - while it is still the search this join was for (a
                    // cancel or a newer search meanwhile is left alone, task 39.123). Any other code, a drain's included,
                    // leaves the search on: the socket's reconnect joins again.
                    const detail = (await res.json().catch(quietFailure('read the refusal of the HTTP join')))?.detail;
                    const code = typeof detail?.code === 'string' ? detail.code : null;
                    if (httpJoinEndsSearch(code, {searching: isSearchingRef.current, sameSearch: searchParamsRef.current === terms})) {
                        const message = serverErrorMessage(code, detail.params, detail.message);
                        if (message) setDrawOfferStatus(message);
                        stopSearching();
                    }
                }
            } catch {
                // A failed HTTP join leaves the search on: the socket's reconnect sends the queue again
            }
        }
    }, [applyMatchFoundSnapshot, setDrawOfferStatus, stopSearching]);

    const startMatchmaking = useCallback(async () => {
        lobbyActionRef.current += 1;  // an accept made before this search is left behind (acceptChallenge)
        if (spectatingRef.current) {
            // Searching for an opponent ends spectating of someone else's game: the board is needed for one's own.
            gameSocket.send('leave_spectate', {game_id: spectatingRef.current});
            clearWatchedGame();
        }
        gameIdRef.current = null;
        setGameId(null);
        exitBotGame();
        resetLowTimeWarning();
        dropMoveInHand();
        gameOverResultRef.current = null;
        setGameOverResult(null);
        setRatingInfo(null);
        // The terms are built once: the socket join, its HTTP repeat and the reconnect re-join all send these.
        const terms: SearchTerms = {...controlFields(effectiveWhiteBaseMinutes, effectiveIncSeconds), rated: ratedChoice};
        startSearching(terms);
        setDrawOfferStatus(searchPublishedStatus(ratedChoice, effectiveWhiteBaseMinutes, effectiveIncSeconds));

        // One channel at a time (review 03.12.2026, C-15): the socket when it is open, otherwise HTTP - a queued socket
        // message would be sent again on reconnect and race the HTTP request. A socket can look open while the network
        // is gone (a sleeping laptop): if no game started and the search is still on after SOCKET_FALLBACK_MS, the join
        // goes over HTTP once (the server keeps one queue entry per player).
        if (gameSocket.isOnline()) {
            joinPendingRef.current = true;
            gameSocket.send('join_queue', {...terms});
            queueAckRef.current = false;
            // Only while this very search is on (task 39.123): after a cancel, or a newer search - over HTTP too, which
            // sets no timer of its own - a late repeat with these terms would replace that search on the server (one
            // queue entry per player). startSearching keeps the current search's own terms object in searchParamsRef.
            fallbackLater('join_queue', () => !gameIdRef.current && isSearchingRef.current
                && searchParamsRef.current === terms && !queueAckRef.current, () => joinOverHttp(terms));
            return;
        }
        await joinOverHttp(terms);
    }, [
        gameIdRef, setGameId, exitBotGame, resetLowTimeWarning,
        setGameOverResult, setRatingInfo, startSearching,
        setDrawOfferStatus, effectiveWhiteBaseMinutes, effectiveIncSeconds, clearWatchedGame,
        ratedChoice, fallbackLater, joinOverHttp, gameOverResultRef, dropMoveInHand,
    ]);



    const cancelMatchmaking = useCallback(async () => {
        stopSearching();
        searchEndedAtRef.current = performance.now();
        setDrawOfferStatus(null);
        gameSocket.send('leave_queue', {});
        if (getToken()) {
            apiResponse(`/profile/matchmaking/leave`, {method: 'POST'}).catch(quietFailure('leave the matchmaking queue'));  // the socket message above already left it
        }
    }, [stopSearching, setDrawOfferStatus]);

    const resumeSearch = useCallback((params: SearchTerms) => {
        if (!resumesSearch({searching: isSearchingRef.current, ownGame: Boolean(gameIdRef.current),
            sinceSearchEndedMs: performance.now() - searchEndedAtRef.current}, RESUME_AFTER_CANCEL_MS)) return;
        // The reconnect re-join (on "connected") uses these, so the challenge keeps its terms.
        startSearching(params);
    }, [gameIdRef, startSearching]);

    /** Accepting a challenge over HTTP (no socket, or the socket did not deliver); the answer's game is applied. */
    const acceptOverHttp = useCallback(async (ticket: string) => {
        if (!getToken()) return;

        try {
            const res = await apiResponse(`/profile/matchmaking/accept-ticket/${encodeURIComponent(ticket)}`, {
                method: 'POST',
                headers: {'Accept': 'application/json'},
            });
            if (res.ok) {
                const data = await res.json();
                if (data && data.game_id) {
                    applyMatchFoundSnapshot(data);
                }
            }
        } catch (err) {
            console.error('Failed to accept the challenge over HTTP:', err);
        }
    }, [applyMatchFoundSnapshot]);

    const acceptChallenge = useCallback(async (ticket: string) => {
        exitBotGame();
        dropMoveInHand();
        lobbyActionRef.current += 1;
        const action = lobbyActionRef.current;

        if (gameSocket.isOnline()) {  // one channel at a time, with the same delayed HTTP fallback as startMatchmaking
            gameSocket.send('accept_challenge', {ticket});
            // "No game started yet": gameIdRef keeps a finished game's id, so a finished game counts as none (task 39.100,
            // as in the poll) - otherwise the fallback never ran after any game. And only while this accept is the
            // player's latest choice of what the board shows (task 39.128): another accept or an invitation, a search
            // of their own - over HTTP too, which sets no timer of its own - a watched game or a bot game since left it
            // behind.
            fallbackLater('accept_challenge', () => lobbyActionRef.current === action && !activeBotRef.current
                && (!gameIdRef.current || !!gameOverResultRef.current), () => acceptOverHttp(ticket));
            return;
        }
        await acceptOverHttp(ticket);
    }, [exitBotGame, dropMoveInHand, fallbackLater, acceptOverHttp, gameIdRef, gameOverResultRef]);

    const handleSpectateGame = useCallback((targetGameId: number) => {
        lobbyActionRef.current += 1;                 // an earlier accept is left behind (acceptChallenge)
        spectateAskedRef.current = targetGameId;     // its refusal is shown in this tab (handleServerError)
        gameSocket.send('spectate_game', {game_id: targetGameId});
    }, []);

    const handleSendChatMessage = useCallback(() => {
        const activeGid = gameId || spectatingGameId;
        if (activeGid && sendChatText(activeGid, chatInput)) setChatInput('');
    }, [gameId, spectatingGameId, chatInput]);

    /** A quick phrase is sent as a code: each participant sees it in their own language. */
    const handleSendChatPreset = useCallback((preset: ChatPresetId) => {
        const activeGid = gameId || spectatingGameId;
        if (activeGid) sendChatPreset(activeGid, preset);
    }, [gameId, spectatingGameId]);

    const handleAcceptRematch = useCallback(() => {
        if (!gameId) return;
        gameSocket.send('accept_rematch', {game_id: gameId});
    }, [gameId]);

    const handleDeclineRematch = useCallback(() => {
        if (!gameId) return;
        gameSocket.send('decline_rematch', {game_id: gameId});
        setRematchStatus('none');
        playAudio('decline');
    }, [gameId, setRematchStatus, playAudio]);

    const handleOfferDraw = useCallback(() => {
        if (!gameId || gameOverResult) return;
        gameSocket.send('offer_draw', {game_id: gameId});
        setDrawOfferStatus(DRAW_OFFER_OUTGOING);
        playAudio('premove');
    }, [gameId, gameOverResult, setDrawOfferStatus, playAudio]);

    const handleBerserk = useCallback(() => {
        if (!gameId || gameOverResult) return;
        gameSocket.send('berserk', {game_id: gameId});
    }, [gameId, gameOverResult]);

    const acceptDraw = useCallback(() => {
        if (!gameId) return;
        gameSocket.send('accept_draw', {game_id: gameId});
        setDrawOfferStatus(null);
    }, [gameId, setDrawOfferStatus]);

    const claimAbandoned = useCallback((claim: 'win' | 'draw') => {
        if (!gameId || gameOverResult) return;
        gameSocket.send('claim_abandoned', {game_id: gameId, claim});
    }, [gameId, gameOverResult]);

    const declineDraw = useCallback(() => {
        if (!gameId) return;
        gameSocket.send('decline_draw', {game_id: gameId});
        setDrawOfferStatus(null);
        playAudio('decline');
    }, [gameId, setDrawOfferStatus, playAudio]);

    return {
        arenaId, earlyDrawPlies, chatMessages, chatInput, setChatInput, liveGames, queuePlayers, createdInviteCode, inviteCopied,
        applyMatchFoundSnapshot, applyMoveMadeSnapshot, startMatchmaking, cancelMatchmaking, resumeSearch, acceptChallenge,
        handleCreatePrivateInvite, handleCopyInviteLink, cancelPrivateInvite, handleSpectateGame, handleSendChatMessage, handleSendChatPreset,
        handleAcceptRematch, handleDeclineRematch, handleOfferDraw, acceptDraw, declineDraw,
        berserk, handleBerserk,
        opponentGone: opponentGone && opponentGone.gameId === gameId && !gameOverResult ? opponentGone : null,
        claimAbandoned,
    };
}
