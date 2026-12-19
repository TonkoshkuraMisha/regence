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
// refusal with a code from src/core/errors.py, or a refused move with its position), move_ack (a resent move answered
// with the current position), clock_sync (the clocks after the server compensated an outage, task 42.17). An error or
// move_ack reaches every tab of the player: one naming a game touches only the tab with that game, and a position goes
// only onto that tab's own live game, never older than it shows (task 51.3, isOwnGamePosition); spectate_started is
// applied only by the tab that asked for that game (task 39.99). A snapshot of the version shown does not take back
// one's own move that gameSocket still waits an answer for and sends again on the new socket (task 39.67,
// gameSocket.hasUnansweredMove). Actions the hook sends:
// join_queue, leave_queue, accept_challenge, create_invite, accept_invite, spectate_game, leave_spectate,
// chat_message, offer_draw, accept_draw, decline_draw, claim_abandoned, accept_rematch, decline_rematch, berserk (a move, resignation, cancellation
// and a rematch offer are sent by Chessboard itself). HTTP is a safety net in case an event is lost and the source of
// the lists, polled every 1.5 s in a live game or a search, every 6 s otherwise, not at all in a hidden tab:
// GET /profile/games/my-active (the player's game in progress), GET /profile/matchmaking/queue
// (lobby challenges), GET /profile/games/live (games in progress), GET /profile/games/{id}/summary (the result of a missed
// game); joining the lobby and accepting a challenge are duplicated by POST /profile/matchmaking/join, /leave and /accept/{id};
// an own invitation is withdrawn by POST /profile/matchmaking/invite/{code}/cancel (there is no socket action for it).
// The source of truth for position, clocks and result is the server: the hook puts on the board what it sent.
// The pure rules of reading a snapshot (the version step, clocks, player bars, a pending draw offer and the status after
// a move) are chessboard/gameSnapshot.ts (task 48.13), tested on their own.

import {inviteOddsFields} from '../odds';
import type {OddsChoice} from '../odds';
import {useCallback, useEffect, useRef, useState} from 'react';
import type {NavigateFunction} from 'react-router-dom';
import {Chess} from 'chess.js';
import {gameSocket} from '../../../services/gameSocket';
import {ACTION_EXPIRED_EVENT} from '../../../services/connectionState';
import {resolveMoveSound} from '../../../services/soundEngine';
import type {SoundEventType} from '../../../services/soundEngine';
import {apiResponse, readChecked} from '../../../services/http';
import {isQueuePlayerList, QUEUE_PATH} from '../../../services/lobby';
import {isLiveGameList, LIVE_PATH} from '../../../services/watch';
import {withTimeLimit} from '../../../services/timeLimit';
import {SEARCH_ENDING_CODES} from '../types';
import {
    drawStatusAfterMove, FALLBACK_BASE_TIME_MS, incomingDrawOffer, snapshotArena, snapshotClocks, snapshotPlayers, versionStep,
} from '../gameSnapshot';
import {appendChat, chatHistoryFrom, chatItemFrom, mergeChat, requestChatHistory, sendChatPreset, sendChatText} from '../gameChat';
import type {LiveGameItem, ChatMessageItem, QueuePlayer, PendingPromotion, ChatPresetId, GamePlayer} from '../types';
import type {BotOpponentId} from '../../../config/champions';
import {describeGameOver, describeNoShow, hasStatusKey, messageParam, status} from '../status';
import type {GameStatus} from '../status';
import {serverErrorMessage} from '../../../services/apiErrors';
import {displayFen} from '../../chess960/fen';
import {getToken} from '../../../services/authToken';
import {quietFailure, showFailure} from '../../../services/failures';
import {useLater} from './useLater';
import type {GameEvent, RatingChange} from '../gameEvents';
import type {Move} from 'chess.js';

// Draw statuses are shared objects: Chessboard uses the status key to decide whether to show the "Accept / Decline" buttons.
const DRAW_OFFER_INCOMING = status('status.drawOffered');
const DRAW_OFFER_OUTGOING = status('status.drawOfferSent');
const DRAW_DECLINED = status('status.drawDeclined');

/**
 * The opponent dropped out of one's own game (task 41.4): when it was seen (performance.now(), the monotonic clock - a
 * jump of the device clock neither opens a claim early nor delays it, task 39.100), after how long a claim opens and
 * how long until the automatic win - both from the opponent_disconnected event (game_state.claim_after_ms, abandon_wait_ms).
 */
export interface OpponentGone {
    gameId: number;
    /** performance.now() of this page, not an epoch time: never stored, sent or compared with Date.now(). */
    since: number;
    claimAfterMs: number;
    maxWaitMs: number;
}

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
const POLL_EVERY_MS = 1500;
/** How often one's own game and the lobby are asked for when nothing urgent waits on them (no live game, no search). */
export const IDLE_POLL_EVERY_MS = 6000;
/** The longest one poll may take, all its requests together; cut off, the next poll starts on its turn (task 39.29). */
export const POLL_TIMEOUT_MS = 5000;
// After the player cancels a search, a lobby list that still shows the challenge comes from a poll that started before
// the cancel, not a search to resume (resumeSearch, task 41.26): such a poll ends within POLL_TIMEOUT_MS.
export const RESUME_AFTER_CANCEL_MS = POLL_TIMEOUT_MS + POLL_EVERY_MS;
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
    inviteColorPref: 'white' | 'black' | 'random';
    /** Handicap in a game by link (21.1): the server builds the position or time after the colours are assigned. */
    inviteOdds?: OddsChoice;
    /** Variant of a game by link: ordinary chess or Fischer (21.3; 960 runs on a separate page). */
    inviteVariant?: 'standard' | 'chess960';
    /** Type of new games chosen by the player: rated or friendly. */
    ratedChoice: boolean;
    /** Type of the game currently on the board (comes from the server). */
    setIsRatedGame: (rated: boolean) => void;
    /** "Hourglass clock" of the game on the board (21.1, the hourglass field from the server): the waiting side's clock grows while the mover thinks. */
    setHourglass: (on: boolean) => void;

    setGame: (g: Chess) => void;
    setHistory: (h: Move[]) => void;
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
    setRematchStatus: (s: 'none' | 'offered_by_me' | 'offered_by_opponent' | 'declined') => void;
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

/** "Berserk" in an arena game (33.3): whether it is available in the game and who played it. */
export interface BerserkState {
    allowed: boolean;
    white: boolean;
    black: boolean;
}

const NO_BERSERK: BerserkState = {allowed: false, white: false, black: false};

/**
 * The position of a server snapshot (spectate_started, move_made, a refused move) in chess.js: the PGN with its move
 * history, else the FEN. A Chess960 game gives only its pieces (displayFen) - chess.js refuses Shredder-FEN castling,
 * and the spectator's handler used to throw half-way (task 42.16). Null when nothing loads: the board keeps its position.
 */
export function loadSnapshot(data: {pgn?: string; fen?: string | null}, chess960: boolean): Chess | null {
    const attempt = (load: (game: Chess) => void): Chess | null => {
        const game = new Chess();
        try {
            load(game);
            return game;
        } catch {
            return null;
        }
    };
    if (chess960) return data.fen ? attempt((game) => game.load(displayFen(data.fen as string))) : null;
    const fromPgn = data.pgn ? attempt((game) => game.loadPgn(data.pgn as string)) : null;
    return fromPgn ?? (data.fen ? attempt((game) => game.load(data.fen as string)) : null);
}

// Berserk fields from a server event (match_found, spectate_started, berserk): berserk_allowed, white_berserk,
// black_berserk; an absent field means "no".
function berserkFrom(data: GameEvent): BerserkState {
    return {allowed: data.berserk_allowed === true, white: data.white_berserk === true, black: data.black_berserk === true};
}

/** A position as the server sends it in a refusal, a move_ack or a snapshot (only the fields read from it). */
export interface ServerPosition {
    game_id?: number | string | null;
    state_version?: number | string | null;
    fen?: string;
    pgn?: string;
}

/** The "opponent gone" fields of a game snapshot (websockets / GET /profile/games/my-active). */
export interface OpponentGoneFields {
    game_id?: number | string | null;
    opponent_gone_ms?: number | string | null;
    claim_after_ms?: number | string | null;
    max_wait_ms?: number | string | null;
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

/**
 * Whether a position carried by a refusal or a move_ack may go on this tab's board (task 51.3). The server sends both
 * to every tab of the player, and another tab may play a bot, watch someone else's game or show an older game: the
 * position must name this tab's own live game (not a watched one) and must not be older than the version the board
 * already shows - a late answer never takes the board back. A position without a version (an old server) is trusted
 * on the game id alone.
 */
export function isOwnGamePosition(data: ServerPosition | null | undefined, ownGameId: number | null, watchingGameId: number | null,
                                  shownVersion: number): boolean {
    if (ownGameId === null || watchingGameId !== null) return false;
    if (data?.game_id == null || Number(data.game_id) !== ownGameId) return false;
    return data.state_version == null || Number(data.state_version) >= shownVersion;
}

/** Refusals of a request to watch a game (spectate_game): they name the game asked for. */
const SPECTATE_REFUSALS = new Set(['spectate_unavailable', 'spectators_full']);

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
    resumeSearch: (params: { base_time_ms: number; increment_ms: number; rated: boolean }) => void;
    /** Accepts someone else's lobby challenge; the game starts on match_found or on the HTTP response. */
    acceptChallenge: (targetUserId: number) => Promise<void>;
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
    gameId, gameIdRef, myColorRef, spectatingGameId, stateVersionRef,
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
    const [createdInviteCode, setCreatedInviteCode] = useState<string | null>(null);
    const [inviteCopied, setInviteCopied] = useState(false);
    const [berserk, setBerserk] = useState<BerserkState>(NO_BERSERK);
    // The arena's early-draw threshold in half-moves (task 46.6); 0 outside an arena and for a spectator.
    const [earlyDrawPlies, setEarlyDrawPlies] = useState(0);

    // Self-clearing statuses: their timers die with the board (task 42.20).
    const later = useLater();

    // WebSocket handlers outlive a single render, so current values are read from refs.
    const spectatingRef = useRef<number | null>(spectatingGameId);
    // Whether the watched game is a Chess960 one (spectate_started variant): its positions load without castling (42.16).
    const spectatingChess960Ref = useRef(false);
    // The game this tab last asked to watch and has no answer for yet: its refusal is shown here, not in other tabs.
    const spectateAskedRef = useRef<number | null>(null);
    useEffect(() => {
        spectatingRef.current = spectatingGameId;
    }, [spectatingGameId]);
    // This page is a board (task 45.13): while it is shown the server counts the player at the game; leaving it for
    // another page tells the opponent the player left and takes a lobby challenge down.
    useEffect(() => {
        gameSocket.setBoard(true);
        return () => gameSocket.setBoard(false);
    }, []);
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
    // Parameters of the current search, to put the challenge back in the lobby after a WebSocket reconnect.
    const searchParamsRef = useRef<{ base_time_ms: number; increment_ms: number; rated: boolean } | null>(null);
    // When the player last ended a search themselves: a lobby poll already in flight may still list the withdrawn
    // challenge, and resumeSearch must not bring it back. Monotonic (performance.now()), never ended before.
    const searchEndedAtRef = useRef(Number.NEGATIVE_INFINITY);
    // How many polls in a row the server found no active game although one is running on screen (see MISSING_GAME_POLLS).
    const missingActivePollsRef = useRef(0);

    // An invitation link is created for a specific game type: after the type changes it is no longer the right one.
    useEffect(() => {
        setCreatedInviteCode(null);
    }, [ratedChoice]);

    /**
     * The event refers to the game currently on the board (one's own or one being watched).
     * Without this check a late game_over of the previous game would end the new one (a rematch),
     * and moves of a game the player was watching before starting their own would land on their board.
     */
    const isCurrentGameEvent = useCallback((data: GameEvent): boolean => {
        if (data?.game_id === undefined || data?.game_id === null) return true;
        const gid = Number(data.game_id);
        return gid === gameIdRef.current || gid === spectatingRef.current;
    }, [gameIdRef]);

    /** The event refers to one's own game, not a watched one: draw and rematch offers are not needed by a spectator. */
    const isOwnGameEvent = useCallback((data: GameEvent): boolean => {
        if (gameIdRef.current === null) return false;
        if (data?.game_id === undefined || data?.game_id === null) return true;
        return Number(data.game_id) === gameIdRef.current;
    }, [gameIdRef]);

    /** Ends the game on screen: result, sound and statistics, once per game. */
    const concludeGame = useCallback((data: GameEvent) => {
        clearPremove();
        setPendingPromotion(null);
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
    }, [clearPremove, setPendingPromotion, gameOverResultRef, setGameOverResult, setRatingInfo, gameIdRef,
        playOutcomeSound, updateSessionStats, playAudio]);

    // A whole-game snapshot: a new game (start, rematch, accepted challenge) or restoring one's own game in progress
    // after a page reload. The position is taken from the server PGN (with move history), and from the FEN if parsing fails.
    // fromSocket: the snapshot is the WebSocket match_found (fresh, in order with the other events), not an HTTP answer.
    const applyMatchFoundSnapshot = useCallback((data: GameEvent, fromSocket = false) => {
        if (!data || !data.game_id) return;
        // Fischer Random game (21.3): chess.js cannot replay 960 castling, so the game runs on its own page.
        if (data.variant === 'chess960') {
            navigate('/play/960/live', {state: {match: data}});
            return;
        }
        const incomingGid = Number(data.game_id);
        const assignedColor: 'white' | 'black' = data.color === 'black' ? 'black' : 'white';
        const ver = Number(data.state_version || 0);
        const isNewMatch = gameIdRef.current !== incomingGid;
        // An older snapshot of the game already on the board (task 43.13, P2-08: a reconnect's snapshot arriving after a
        // newer move_made) must not take the board back; the same or a newer one is applied. Accepted risk (review of
        // #828): a game recovered from the database after a Redis loss may carry a lower version than the screen; its
        // moves then come back through the polls once the version passes the shown one.
        if (!isNewMatch && data.state_version !== undefined && ver < stateVersionRef.current) return;
        // One's own move sent from this version and not answered yet (task 39.67): gameSocket sends it again on the new
        // socket, so a snapshot of the same version - the reconnect's, read before the resent move - does not have it yet.
        // The board keeps the move instead of taking it back and redoing it a moment later; the rest applies.
        const keepBoard = !isNewMatch && ver === stateVersionRef.current && gameSocket.hasUnansweredMove(incomingGid);

        if (spectatingRef.current) {
            gameSocket.send('leave_spectate', {game_id: spectatingRef.current});
            spectatingRef.current = null;
        }
        searchParamsRef.current = null;
        isSearchingRef.current = false;
        missingActivePollsRef.current = 0;

        setIsSearching(false);
        setSpectatingGameId(null);
        setCreatedInviteCode(null);
        setShowInvitePanel(false);
        exitBotGame();

        if (isNewMatch) {
            resetLowTimeWarning();
            setChatMessages([]);
            setIsManualFlip(false);
            setRatingInfo(null);
            gameOverResultRef.current = null;
            setGameOverResult(null);
            setRematchStatus('none');
            setSelectedSquare(null);
            setPendingPromotion(null);
            clearPremove();
        }

        gameIdRef.current = incomingGid;
        setGameId(incomingGid);
        // The chat so far (task 44.8): after a reload or a reconnect the dialogue comes back from the server.
        requestChatHistory(incomingGid);
        setIsRatedGame(data.is_rated !== false);
        // A snapshot of the same game without berserk fields (an HTTP poll) does not erase what is already known.
        if (isNewMatch || data.berserk_allowed !== undefined) setBerserk(berserkFrom(data));
        if (isNewMatch || data.early_draw_plies !== undefined) setEarlyDrawPlies(Number(data.early_draw_plies ?? 0));
        if (isNewMatch || data.hourglass !== undefined) setHourglass(data.hourglass === true);
        setArenaId((shown) => snapshotArena(data, shown, isNewMatch));
        // The opponent dropped out before this snapshot (task 41.4): the claim panel comes back - from a reconnect's
        // match_found and from an HTTP snapshot alike (task 51.3). Only the socket's match_found (or a new game) clears
        // it: an HTTP answer computed before an opponent_disconnected event may arrive after it (review of #863), so a
        // poll only ever sets the panel; its clearing stays with the socket events.
        const gone = opponentGoneFrom(data);
        if (gone || fromSocket || isNewMatch) setOpponentGone(gone);
        myColorRef.current = assignedColor;
        setMyColor(assignedColor);
        stateVersionRef.current = ver;

        const clocks = snapshotClocks(data);
        setWhiteTimeMs(clocks.white);
        setBlackTimeMs(clocks.black);

        const players = snapshotPlayers(data);
        if (players.white) setWhitePlayer(players.white);
        if (players.black) setBlackPlayer(players.black);

        const restoredGame = new Chess();
        if (keepBoard) {
            // the shown position stays: the move on it is on its way to the server
        } else if (data.pgn) {
            try {
                restoredGame.loadPgn(data.pgn);
            } catch {
                if (data.fen) restoredGame.load(data.fen);
            }
        } else if (data.fen) {
            restoredGame.load(data.fen);
        }

        if (!keepBoard) {
            setGame(restoredGame);
            setHistory(restoredGame.history({verbose: true}));
            setViewIndex(-1);
        }
        moveStartTime.current = performance.now();

        // A draw offer made before a page reload or a connection drop is still in force.
        const hasIncomingDrawOffer = incomingDrawOffer(data);

        // "Game started" - its sound and status - only for a game with no move yet (task 39.60, owner report 09.12): after a
        // page reload a game in progress is new to this page too, and it used to sound like a fresh start mid-game.
        if (isNewMatch && restoredGame.history().length === 0) {
            const startMessage = status(assignedColor === 'white' ? 'status.gameStartedWhite' : 'status.gameStartedBlack');
            setDrawOfferStatus(hasIncomingDrawOffer ? DRAW_OFFER_INCOMING : startMessage);
            playAudio('start');
            // We remove only our own message: within 3 s another status could have taken its place.
            later(() => setDrawOfferStatus(prev => (prev === startMessage ? null : prev)), 3000);
        } else if (hasIncomingDrawOffer) {
            setDrawOfferStatus(DRAW_OFFER_INCOMING);
        } else {
            setDrawOfferStatus(prev => (hasStatusKey(prev, 'status.drawOffered') ? null : prev));
        }
    }, [playAudio, navigate, later, gameIdRef, myColorRef, stateVersionRef, gameOverResultRef, moveStartTime,
        exitBotGame, clearPremove, resetLowTimeWarning, setGame, setHistory, setViewIndex, setGameId, setMyColor,
        setSpectatingGameId, setWhitePlayer, setBlackPlayer, setRatingInfo, setGameOverResult, setDrawOfferStatus,
        setRematchStatus, setHourglass, setIsRatedGame, setIsManualFlip, setIsSearching, setSelectedSquare,
        setPendingPromotion, setShowInvitePanel, setWhiteTimeMs, setBlackTimeMs]);

    // Snapshot after a move (one's own or the opponent's): the state version, both sides' clocks and the position all come from the server.
    // One's own move is already shown on the board in advance; this snapshot confirms it and sets exact clocks.
    const applyMoveMadeSnapshot = useCallback((data: GameEvent) => {
        // A late or repeated event (a resend, a second channel) must not take the board back or replay a sound.
        const step = versionStep(data, stateVersionRef.current);
        if (!step.apply) return;
        stateVersionRef.current = step.version;
        if (data.white_time_ms !== undefined) setWhiteTimeMs(Number(data.white_time_ms));
        if (data.black_time_ms !== undefined) setBlackTimeMs(Number(data.black_time_ms));
        moveStartTime.current = performance.now();

        // One's own Chess960 game runs on its own page, so a 960 position here is a watched game (task 42.16).
        const nextGame = loadSnapshot(data, spectatingRef.current !== null && spectatingChess960Ref.current);

        if (nextGame) {
            const newHistory = nextGame.history({verbose: true});
            const lastSan = data.san || (newHistory.length > 0 ? newHistory[newHistory.length - 1].san : '');
            setGame(nextGame);
            setHistory(newHistory);
            setViewIndex(-1);
            // On the final move only the outcome (victory/defeat/draw) is played: the sound of the
            // move itself (for example, "check" on mate) would be a redundant duplicate before the fanfare.
            if (!data.game_over) {
                playAudio(resolveMoveSound(lastSan));
            }

            // A move answers a draw offer with a refusal (the server withdraws it): the move of the one to whom
            // the offer was made. The offerer's own move does not cancel the offer.
            const moverColor = nextGame.turn() === 'w' ? 'black' : 'white';
            const moverIsMe = moverColor === myColorRef.current;
            setDrawOfferStatus(prev => drawStatusAfterMove(prev, moverIsMe));
        }

        if (data.game_over) {
            concludeGame(data);
        }
    }, [playAudio, concludeGame, myColorRef, stateVersionRef, moveStartTime, setGame, setHistory, setViewIndex,
        setDrawOfferStatus, setWhiteTimeMs, setBlackTimeMs]);

    // Connecting to the WebSocket and subscribing to server events; when the board unmounts the subscriptions are removed, but
    // the connection itself stays (there is one per tab and notifications need it too).
    useEffect(() => {
        const token = getToken();
        if (!token) return;

        gameSocket.connect(token);

        const handleMatchFound = (data: GameEvent) => {
            applyMatchFoundSnapshot(data, true);
        };

        // The opponent dropped out of one's own game / came back (task 41.4); a spectator does not get these events.
        const handleOpponentDisconnected = (data: GameEvent) => {
            if (!isOwnGameEvent(data) || gameOverResultRef.current) return;
            setOpponentGone({
                gameId: Number(data.game_id), since: performance.now(),
                claimAfterMs: Number(data.claim_after_ms ?? 0), maxWaitMs: Number(data.max_wait_ms ?? 0),
            });
        };
        const handleOpponentReconnected = (data: GameEvent) => {
            if (isOwnGameEvent(data)) setOpponentGone(null);
        };

        const handleMoveMade = (data: GameEvent) => {
            if (!isCurrentGameEvent(data)) return;
            applyMoveMadeSnapshot(data);
        };

        const handleGameOver = (data: GameEvent) => {
            if (!isCurrentGameEvent(data)) return;
            setOpponentGone(null);
            concludeGame(data);
            if (data.white_time_ms !== undefined) setWhiteTimeMs(Number(data.white_time_ms));
            if (data.black_time_ms !== undefined) setBlackTimeMs(Number(data.black_time_ms));
            // An arena no-show is a win for the other side (task 46.5): said as such, not as "aborted".
            const summary = describeNoShow(data.no_show, isOwnGameEvent(data) ? myColorRef.current : null)
                ?? describeGameOver(data.result, data.reason);
            if (summary) setDrawOfferStatus(summary);
        };

        // Berserk (one's own or the opponent's): new clocks and a mark on the player.
        const handleBerserkEvent = (data: GameEvent) => {
            if (!isCurrentGameEvent(data) || gameOverResultRef.current) return;
            if (data.white_time_ms !== undefined) setWhiteTimeMs(Number(data.white_time_ms));
            if (data.black_time_ms !== undefined) setBlackTimeMs(Number(data.black_time_ms));
            setBerserk(berserkFrom(data));
        };

        // The clocks after the server compensated an outage (task 42.17): this screen kept counting down while the server
        // could not. Only for the position shown (the same state_version) - a newer move brings its own clocks. An own
        // move still on its way keeps the old version, so the sync applies: its clocks are right for the position the
        // server has, and the move's snapshot replaces them a moment later.
        const handleClockSync = (data: {game_id?: number; state_version?: number; white_time_ms?: number; black_time_ms?: number}) => {
            if (!isCurrentGameEvent(data) || gameOverResultRef.current) return;
            if (Number(data.state_version) !== stateVersionRef.current) return;
            setWhiteTimeMs(Number(data.white_time_ms));
            setBlackTimeMs(Number(data.black_time_ms));
        };

        const handleDrawOffered = (data: GameEvent) => {
            if (!isOwnGameEvent(data) || gameOverResultRef.current) return;
            setDrawOfferStatus(DRAW_OFFER_INCOMING);
            playAudio('offer');
        };

        const handleDrawDeclined = (data: GameEvent) => {
            if (!isOwnGameEvent(data) || gameOverResultRef.current) return;
            setDrawOfferStatus(DRAW_DECLINED);
            playAudio('decline');
            later(() => setDrawOfferStatus(prev => (hasStatusKey(prev, 'status.drawDeclined') ? null : prev)), 3000);
        };

        const handleRematchOffered = (data: GameEvent) => {
            if (!isOwnGameEvent(data)) return;
            setRematchStatus('offered_by_opponent');
            playAudio('offer');
        };

        const handleRematchDeclined = (data: GameEvent) => {
            if (!isOwnGameEvent(data)) return;
            setRematchStatus('declined');
            playAudio('decline');
        };

        // The server sends connected on every (re)connection. On a drop it removes the player's challenge
        // from the lobby, while the screen would keep showing "searching": we put the challenge back.
        const handleConnected = () => {
            const params = searchParamsRef.current;
            if (params && isSearchingRef.current && !gameIdRef.current) {
                gameSocket.send('join_queue', params);
            }
        };

        // The server created an invitation: the link is copied to the clipboard at once (if the browser allows).
        const handleInviteCreated = (data: GameEvent) => {
            if (data.code) {
                setCreatedInviteCode(data.code);
                const url = `${window.location.origin}/challenge/${data.code}`;
                if (navigator.clipboard && navigator.clipboard.writeText) {
                    navigator.clipboard.writeText(url).catch(showFailure('common.copyFailed'));
                }
                setInviteCopied(true);
                playAudio('offer');
                later(() => setInviteCopied(false), 3000);
            }
        };

        const handleQueueJoined = () => {
            queueAckRef.current = true;  // the socket delivered the join: no HTTP fallback (startMatchmaking)
        };

        // The server made the player a spectator and sent a snapshot of someone else's game: players, clocks, position.
        const handleSpectateStarted = (data: GameEvent) => {
            // The server sends the answer to every tab of the player (task 39.99). Only the tab that asked for this game
            // applies it: another one would drop its bot game, or send leave_spectate, which the server applies by user
            // and so stops the asking tab's moves. The request is answered once.
            if (Number(data.game_id) !== spectateAskedRef.current) return;
            spectateAskedRef.current = null;
            if (gameIdRef.current && !gameOverResultRef.current) {
                // While the response was pending, one's own game started: we do not become a spectator.
                gameSocket.send('leave_spectate', {game_id: data.game_id});
                return;
            }
            exitBotGame();
            gameIdRef.current = null;
            setGameId(null);
            spectatingRef.current = Number(data.game_id);
            setSpectatingGameId(Number(data.game_id));
            // The watched game's own version: move events older than it are ignored (applyMoveMadeSnapshot).
            const watchedVersion = Number(data.state_version ?? 0);
            stateVersionRef.current = watchedVersion;
            setIsRatedGame(data.is_rated !== false);
            setBerserk(berserkFrom(data));
            setEarlyDrawPlies(0);  // a spectator offers no draw
            setHourglass(data.hourglass === true);
            setArenaId(null);      // a watched game leads nowhere back: the button is the players' own
            // A spectator always watches from White's side and does not inherit the state of a previous game.
            myColorRef.current = 'white';
            setMyColor('white');
            setIsManualFlip(false);
            setRatingInfo(null);
            setRematchStatus('none');
            setSelectedSquare(null);
            setPendingPromotion(null);
            clearPremove();
            setWhitePlayer({username: data.white_username || '', rating: String(data.white_rating || 1200), sponsor: Boolean(data.white_sponsor), podium: data.white_podium ?? null, bot: Boolean(data.white_bot), ...(data.white_provisional ? {provisional: true} : {})});
            setBlackPlayer({username: data.black_username || '', rating: String(data.black_rating || 1200), sponsor: Boolean(data.black_sponsor), podium: data.black_podium ?? null, bot: Boolean(data.black_bot), ...(data.black_provisional ? {provisional: true} : {})});
            setWhiteTimeMs(Number(data.white_time_ms ?? data.base_time_ms ?? FALLBACK_BASE_TIME_MS));
            setBlackTimeMs(Number(data.black_time_ms ?? data.base_time_ms ?? FALLBACK_BASE_TIME_MS));

            spectatingChess960Ref.current = data.variant === 'chess960';
            const restored = loadSnapshot(data, spectatingChess960Ref.current) ?? new Chess();
            setGame(restored);
            setHistory(restored.history({verbose: true}));
            setViewIndex(-1);
            gameOverResultRef.current = null;
            setGameOverResult(null);
            setChatMessages([]);
            setDrawOfferStatus(status('status.spectating', {
                white: data.white_username || messageParam('common.white'),
                black: data.black_username || messageParam('common.black'),
            }));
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
            const synced = loadSnapshot(data, false);
            if (synced) {
                setGame(synced);
                setHistory(synced.history({verbose: true}));
                setViewIndex(-1);
            }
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
            const synced = loadSnapshot(data, false);
            if (!synced) return;
            setGame(synced);
            setHistory(synced.history({verbose: true}));
            setViewIndex(-1);
        };

        // A lobby action that waited too long for the connection was not sent (gameSocket, task 39.71). Each undoes what
        // it had started on this board - the seek ends the search (before the server's "connected" could re-join it),
        // a rematch offer stops waiting, a watch request is forgotten - and the board says why; an accept of a rematch,
        // a challenge or an invitation only says it, so the player can try again.
        const handleActionExpired = (data: {action?: unknown}) => {
            if (data.action === 'join_queue') {
                searchParamsRef.current = null;
                isSearchingRef.current = false;
                setIsSearching(false);
            } else if (data.action === 'offer_rematch') {
                setRematchStatus('none');
            } else if (data.action === 'spectate_game') {
                spectateAskedRef.current = null;
            }
            setDrawOfferStatus({key: 'board.connection.actionExpired'});
        };

        const handleServerError = (data: GameEvent) => {
            console.warn('Server rejected the action:', data);
            // An error reaches every tab of the player (task 51.3). One that names a game concerns only the tab with
            // that game: its own, the one it watches or the one it has just asked to watch. Any other tab - a bot game,
            // another game, someone else's game watched - leaves its board, sound and status alone.
            const namedGame = data.game_id == null ? null : Number(data.game_id);
            if (namedGame !== null && namedGame !== gameIdRef.current && namedGame !== spectatingRef.current
                && namedGame !== spectateAskedRef.current) return;
            // The action was duplicated (WS + HTTP, a retry after reconnect), and the game has already
            // started from the first of the requests: "you are already playing" is not an error here.
            if (data.code === 'self_in_game' && gameIdRef.current && !gameOverResultRef.current) return;
            if (data.code) {
                // The text comes from the catalog by code; the server's English text only for an unknown code.
                const message = serverErrorMessage(data.code, data.params, data.message);
                if (message) setDrawOfferStatus(message);
                if (SPECTATE_REFUSALS.has(data.code)) {
                    if (namedGame !== null && namedGame === spectateAskedRef.current) spectateAskedRef.current = null;
                    // Watching ended from the server's side (the game is over or gone, or a child the viewer may not
                    // see joined - src/services/kid_watchers.py): the board leaves the watched game instead of freezing
                    // on it with the error text (task 45.19, A-6). Only a refusal naming the watched game does it - a
                    // click on a finished game B never kicks the spectator of game A (task 51.3). The text stays shown.
                    if (data.code === 'spectate_unavailable' && namedGame !== null
                        && namedGame === spectatingRef.current) {
                        spectatingRef.current = null;
                        spectatingChess960Ref.current = false;
                        setSpectatingGameId(null);
                        setGame(new Chess());
                        setHistory([]);
                        setViewIndex(-1);
                    }
                    return;
                }
                // Only a refusal of the player's own challenge ends the search (task 41.26); any other error -
                // a chat line, an offer, a rate limit, an internal error - leaves the challenge in the lobby.
                if (SEARCH_ENDING_CODES.has(data.code)) {
                    searchParamsRef.current = null;
                    setIsSearching(false);
                }
            }
            // A refusal that carries the position - reject_move's (no code) or a coded one of a move (rate-limited,
            // malformed): the move this tab showed at once is taken back. Only onto the board of that very game, never
            // older than what it shows (task 51.3). A refusal without a position - coded, or reject_move's game_inactive
            // (task 39.71: it carries a reason, not a code) - moves nothing: no "illegal move" sound, premoves kept.
            if (!data.fen && !data.pgn) return;
            if (!isOwnGamePosition(data, gameIdRef.current, spectatingRef.current, stateVersionRef.current)) return;
            clearPremove();
            playAudio('illegal');
            putServerPosition(data);
        };

        gameSocket.on('connected', handleConnected);
        gameSocket.on('match_found', handleMatchFound);
        gameSocket.on('move_made', handleMoveMade);
        gameSocket.on('game_over', handleGameOver);
        gameSocket.on('berserk', handleBerserkEvent);
        gameSocket.on('draw_offered', handleDrawOffered);
        gameSocket.on('draw_declined', handleDrawDeclined);
        gameSocket.on('rematch_offered', handleRematchOffered);
        gameSocket.on('rematch_declined', handleRematchDeclined);
        gameSocket.on('invite_created', handleInviteCreated);
        gameSocket.on('spectate_started', handleSpectateStarted);
        gameSocket.on('queue_joined', handleQueueJoined);
        gameSocket.on('chat_message', handleChatMessage);
        gameSocket.on('chat_history', handleChatHistory);
        gameSocket.on('opponent_disconnected', handleOpponentDisconnected);
        gameSocket.on('opponent_reconnected', handleOpponentReconnected);
        gameSocket.on('error', handleServerError);
        gameSocket.on('move_ack', handleMoveAck);
        gameSocket.on('clock_sync', handleClockSync);
        gameSocket.on(ACTION_EXPIRED_EVENT, handleActionExpired);

        return () => {
            gameSocket.off('connected', handleConnected);
            gameSocket.off('match_found', handleMatchFound);
            gameSocket.off('move_made', handleMoveMade);
            gameSocket.off('game_over', handleGameOver);
            gameSocket.off('berserk', handleBerserkEvent);
            gameSocket.off('draw_offered', handleDrawOffered);
            gameSocket.off('draw_declined', handleDrawDeclined);
            gameSocket.off('rematch_offered', handleRematchOffered);
            gameSocket.off('rematch_declined', handleRematchDeclined);
            gameSocket.off('invite_created', handleInviteCreated);
            gameSocket.off('spectate_started', handleSpectateStarted);
            gameSocket.off('queue_joined', handleQueueJoined);
            gameSocket.off('chat_message', handleChatMessage);
            gameSocket.off('chat_history', handleChatHistory);
            gameSocket.off('opponent_disconnected', handleOpponentDisconnected);
            gameSocket.off('opponent_reconnected', handleOpponentReconnected);
            gameSocket.off('error', handleServerError);
            gameSocket.off('move_ack', handleMoveAck);
            gameSocket.off('clock_sync', handleClockSync);
            gameSocket.off(ACTION_EXPIRED_EVENT, handleActionExpired);
        };
    }, [applyMatchFoundSnapshot, applyMoveMadeSnapshot, concludeGame, isCurrentGameEvent, isOwnGameEvent,
        exitBotGame, playAudio, later, gameIdRef, myColorRef, stateVersionRef, gameOverResultRef, currentUsernameRef,
        clearPremove, setGame, setHistory, setViewIndex, setGameId, setMyColor, setSpectatingGameId, setWhitePlayer,
        setBlackPlayer, setRatingInfo, setGameOverResult, setDrawOfferStatus, setRematchStatus, setHourglass,
        setIsRatedGame, setIsManualFlip, setIsSearching, setSelectedSquare, setPendingPromotion, setWhiteTimeMs,
        setBlackTimeMs]);

    // The page was opened by an invitation link /challenge/{code}: we accept the invitation (accept_invite) and remove
    // the code from the address. The action is sent 450 ms after the page opens; leaving the page earlier cancels it.
    // A guest signs in first (the sign-in window is opened by App.tsx); after sign-in the board is recreated and the effect fires.
    useEffect(() => {
        if (!inviteCode || !getToken()) return;
        const timer = setTimeout(() => {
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
        if (summary.status !== 'COMPLETED' && summary.status !== 'ABORTED') return;
        if (gameIdRef.current !== missedGameId || gameOverResultRef.current) return;

        missingActivePollsRef.current = 0;
        const result: string = summary.status === 'ABORTED' ? '*' : (summary.result || '*');
        concludeGame({...summary, result});
        setDrawOfferStatus(describeGameOver(result, summary.termination));
    }, [gameIdRef, gameOverResultRef, concludeGame, setDrawOfferStatus]);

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
            const activeDue = inGame || isSearchingRef.current || now - lastActiveAt >= IDLE_POLL_EVERY_MS;
            const lobbyDue = isSearchingRef.current || now - lastLobbyAt >= IDLE_POLL_EVERY_MS;
            if (!activeDue && !lobbyDue) return;
            polling = true;
            const token = getToken();
            try {
                await withTimeLimit(POLL_TIMEOUT_MS, 'server poll: no answer in time', async (signal) => {
                    if (activeDue && token && !activeBot && !spectatingGameId) {
                        lastActiveAt = now;
                        const askedFor = gameIdRef.current;
                        const askedAt = performance.now();
                        const activeRes = await apiResponse(`/profile/games/my-active`, {
                            headers: {'Authorization': `Bearer ${token}`}, signal,
                        });
                        if (activeRes.ok) {
                            const activeData = await activeRes.json();
                            if (signal.aborted || gameIdRef.current !== askedFor) return;   // given up, or the board moved on
                            if (activeData && activeData.active && activeData.game_id) {
                                missingActivePollsRef.current = 0;
                                if (gameIdRef.current !== Number(activeData.game_id)) {
                                    applyMatchFoundSnapshot(activeData);
                                    return;
                                } else if (Number(activeData.state_version || 0) > stateVersionRef.current) {
                                    applyMoveMadeSnapshot(activeData);
                                } else if (Number(activeData.state_version || 0) === stateVersionRef.current
                                    && !gameOverResultRef.current && !gameSocket.hasUnansweredMove(askedFor ?? 0)) {
                                    // The same position: its clocks correct a drifted screen (CLOCK_RECONCILE_MS). Not
                                    // while an own move is on its way - the server still counts the mover's time. The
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
                                }
                            } else if (gameIdRef.current && !gameOverResultRef.current) {
                                // The game is in progress on screen, but the server no longer considers it active: game_over
                                // was lost (a WebSocket drop at the moment of finishing). Two answers in a row,
                                // so as not to confuse it with a request sent before the game started.
                                missingActivePollsRef.current += 1;
                                if (missingActivePollsRef.current >= MISSING_GAME_POLLS) {
                                    await concludeMissedGame(gameIdRef.current, signal);
                                }
                            } else {
                                missingActivePollsRef.current = 0;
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
    }, [activeBot, spectatingGameId, applyMatchFoundSnapshot, applyMoveMadeSnapshot, concludeMissedGame, gameIdRef,
        stateVersionRef, gameOverResultRef, setWhiteTimeMs, setBlackTimeMs]);

    // A socket can look open while the network is gone; an action sent through it is then repeated over HTTP once if
    // it had no effect after this long (review 03.12.2026, independent review of C-15).
    const SOCKET_FALLBACK_MS = 5000;
    // One pending fallback per action, so a queue join and an accept do not cancel each other's.
    const fallbackTimersRef = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
    // The server answered join_queue with queue_joined: the socket did deliver it, no HTTP repeat is needed.
    const queueAckRef = useRef(false);
    useEffect(() => () => {
        Object.values(fallbackTimersRef.current).forEach(clearTimeout);
    }, []);
    /** run once after SOCKET_FALLBACK_MS if stillNeeded() then - the socket message did not get through. */
    const fallbackLater = useCallback((action: string, stillNeeded: () => boolean, run: () => Promise<void>) => {
        const timers = fallbackTimersRef.current;
        if (timers[action]) clearTimeout(timers[action]);
        timers[action] = setTimeout(() => {
            delete timers[action];
            if (stillNeeded()) void run();
        }, SOCKET_FALLBACK_MS);
    }, []);

    /** The queue join over HTTP (no socket, or the socket did not deliver); a snapshot of an active game is applied. */
    const joinOverHttp = useCallback(async (baseMs: number, incMs: number) => {
        const token = getToken();
        if (token) {
            try {
                const res = await apiResponse(`/profile/matchmaking/join`, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'Authorization': `Bearer ${token}`
                    },
                    body: JSON.stringify({base_time_ms: baseMs, increment_ms: incMs, rated: ratedChoice})
                });
                if (res.ok) {
                    const data = await res.json();
                    if (data && data.active && data.game_id) {
                        applyMatchFoundSnapshot(data);
                    }
                }
            } catch {
                // A failed HTTP join leaves the search on: the socket's reconnect sends the queue again
            }
        }
    }, [ratedChoice, applyMatchFoundSnapshot]);

    const startMatchmaking = useCallback(async () => {
        if (spectatingRef.current) {
            // Searching for an opponent ends spectating of someone else's game: the board is needed for one's own.
            gameSocket.send('leave_spectate', {game_id: spectatingRef.current});
            spectatingRef.current = null;
            setSpectatingGameId(null);
            setGame(new Chess());
            setHistory([]);
            setViewIndex(-1);
        }
        gameIdRef.current = null;
        setGameId(null);
        exitBotGame();
        resetLowTimeWarning();
        setPendingPromotion(null);
        clearPremove();
        gameOverResultRef.current = null;
        setGameOverResult(null);
        setRatingInfo(null);
        isSearchingRef.current = true;
        setIsSearching(true);
        setLobbyTab('lobby');
        setDrawOfferStatus(status(ratedChoice ? 'status.challengePublishedRated' : 'status.challengePublishedCasual', {
            timeControl: effectiveIncSeconds > 0
                ? messageParam('timeControl.minutesIncrement', {base: effectiveWhiteBaseMinutes, inc: effectiveIncSeconds})
                : messageParam('timeControl.minutes', {base: effectiveWhiteBaseMinutes}),
        }));

        const baseMs = Math.round(effectiveWhiteBaseMinutes * 60 * 1000);
        const incMs = Math.round(effectiveIncSeconds * 1000);

        searchParamsRef.current = {base_time_ms: baseMs, increment_ms: incMs, rated: ratedChoice};
        // One channel at a time (review 03.12.2026, C-15): the socket when it is open, otherwise HTTP - a queued socket
        // message would be sent again on reconnect and race the HTTP request. A socket can look open while the network
        // is gone (a sleeping laptop): if no game started and the search is still on after SOCKET_FALLBACK_MS, the join
        // goes over HTTP once (the server keeps one queue entry per player).
        if (gameSocket.isOnline()) {
            gameSocket.send('join_queue', {
                base_time_ms: baseMs,
                increment_ms: incMs,
                rated: ratedChoice
            });
            queueAckRef.current = false;
            fallbackLater('join_queue', () => !gameIdRef.current && isSearchingRef.current && !queueAckRef.current,
                () => joinOverHttp(baseMs, incMs));
            return;
        }
        await joinOverHttp(baseMs, incMs);
    }, [
        gameIdRef, setGameId, exitBotGame, resetLowTimeWarning, setPendingPromotion, clearPremove,
        setGameOverResult, setRatingInfo, setIsSearching, setLobbyTab,
        setDrawOfferStatus, effectiveWhiteBaseMinutes,
        effectiveIncSeconds, setSpectatingGameId, setGame,
        setHistory, setViewIndex, ratedChoice, fallbackLater, joinOverHttp, gameOverResultRef,
    ]);



    const cancelMatchmaking = useCallback(async () => {
        searchParamsRef.current = null;
        searchEndedAtRef.current = performance.now();
        isSearchingRef.current = false;
        setIsSearching(false);
        setDrawOfferStatus(null);
        gameSocket.send('leave_queue', {});
        const token = getToken();
        if (token) {
            apiResponse(`/profile/matchmaking/leave`, {
                method: 'POST',
                headers: {'Authorization': `Bearer ${token}`}
            }).catch(quietFailure('leave the matchmaking queue'));  // the socket message above already left it
        }
    }, [setIsSearching, setDrawOfferStatus]);

    const resumeSearch = useCallback((params: { base_time_ms: number; increment_ms: number; rated: boolean }) => {
        if (isSearchingRef.current || gameIdRef.current) return;
        if (performance.now() - searchEndedAtRef.current < RESUME_AFTER_CANCEL_MS) return;
        // The reconnect re-join (on "connected") uses these, so the challenge keeps its terms.
        searchParamsRef.current = params;
        isSearchingRef.current = true;
        setIsSearching(true);
        setLobbyTab('lobby');
    }, [gameIdRef, setIsSearching, setLobbyTab]);

    /** Accepting a challenge over HTTP (no socket, or the socket did not deliver); the answer's game is applied. */
    const acceptOverHttp = useCallback(async (targetUserId: number) => {
        const token = getToken();
        if (!token) return;

        try {
            const res = await apiResponse(`/profile/matchmaking/accept/${targetUserId}`, {
                method: 'POST',
                headers: {
                    'Authorization': `Bearer ${token}`,
                    'Accept': 'application/json'
                }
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

    const acceptChallenge = useCallback(async (targetUserId: number) => {
        exitBotGame();
        setPendingPromotion(null);
        clearPremove();

        if (gameSocket.isOnline()) {  // one channel at a time, with the same delayed HTTP fallback as startMatchmaking
            gameSocket.send('accept_challenge', {target_user_id: targetUserId});
            // "No game started yet": gameIdRef keeps a finished game's id, so a finished game counts as none (task 39.100,
            // as in the poll) - otherwise the fallback never ran after any game.
            fallbackLater('accept_challenge', () => !gameIdRef.current || !!gameOverResultRef.current,
                () => acceptOverHttp(targetUserId));
            return;
        }
        await acceptOverHttp(targetUserId);
    }, [exitBotGame, setPendingPromotion, clearPremove, fallbackLater, acceptOverHttp, gameIdRef, gameOverResultRef]);

    const handleCreatePrivateInvite = useCallback(() => {
        gameSocket.send('create_invite', {
            base_time_ms: Math.round(effectiveWhiteBaseMinutes * 60 * 1000),
            increment_ms: Math.round(effectiveIncSeconds * 1000),
            color_pref: inviteColorPref,
            rated: ratedChoice,
            ...(inviteVariant === 'chess960' ? {variant: 'chess960'} : (inviteOdds ? inviteOddsFields(inviteOdds) : {})),
        });
    }, [effectiveWhiteBaseMinutes, effectiveIncSeconds, inviteColorPref, ratedChoice, inviteOdds, inviteVariant]);

    const handleCopyInviteLink = useCallback(() => {
        if (!createdInviteCode) return;
        const url = `${window.location.origin}/challenge/${createdInviteCode}`;
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(url).catch(showFailure('common.copyFailed'));
        }
        setInviteCopied(true);
        later(() => setInviteCopied(false), 2500);
    }, [createdInviteCode, later]);

    const cancelPrivateInvite = useCallback((code?: string | null) => {
        const withdrawn = code ?? createdInviteCode;
        if (!withdrawn) return;
        if (withdrawn === createdInviteCode) setCreatedInviteCode(null);
        apiResponse(`/profile/matchmaking/invite/${encodeURIComponent(withdrawn)}/cancel`, {method: 'POST'})
            .catch(quietFailure('withdraw the invitation'));
    }, [createdInviteCode]);

    const handleSpectateGame = useCallback((targetGameId: number) => {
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
