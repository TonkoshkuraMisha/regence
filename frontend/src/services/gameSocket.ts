// --- FILE: frontend/src/services/gameSocket.ts ---
// WebSocket connection to the server (/api/v1/ws/matchmaking) — one per tab: games, lobby, notifications. Login is by a
// one-time ticket (POST /auth/ws-ticket); the token never appears in the URL. On a drop the connection is restored
// automatically (a pause from RECONNECT_DELAY_MS doubling up to MAX_RECONNECT_DELAY_MS, with a random spread; longer after
// a "too often" refusal; quick after the server's own restart close 1012, whose successor already serves, and after any
// drop during a live game - for QUICK_WINDOW_MS a failed attempt is retried within half a second, each kind at most once
// a QUICK_WINDOW_EVERY_MS - tasks 39.131, 39.137) with the newest access token - a 401 on the ticket refreshes the session once before it means
// logout, and a refreshed token of the same player never reopens the socket (review 03.12.2026, C-03); a ticket request
// unanswered in WS_TICKET_TIMEOUT_MS is cut off and retried, so a hung request never blocks reconnecting (39.28), a socket
// that does not open in WS_OPEN_TIMEOUT_MS is given up the same way (39.186), and an answer without a ticket (a proxy
// page) is a failed attempt, retried after the pause (48.16); messages sent while offline are flushed
// once connected (chat and probes bounded by MAX_PENDING_MESSAGES and PENDING_MAX_AGE_MS; game actions always wait - 39.31). Components subscribe to events by name (on / off; a SocketListener declares the fields it reads,
// never `any` - 48.16) and send actions via send(name,
// data). Server — src/api/websockets.py: the action name is looked up in ACTION_HANDLERS, replies and broadcasts arrive
// as messages {event: name, ...data}; a subscription to '*' receives all events. Each listener gets the event on its
// own: one that throws is logged with the event name and does not keep it from the others (39.30).
// The connection state (task 36.7: online / reconnecting / offline) is a local event connection_state that the client
// raises itself whenever it changes - the game shows it (chessboard/ConnectionBadge.tsx), so a dropped connection is
// never silent. The browser's offline/online events are listened to: back online, the reconnect starts at once.
// The server's "ping" (task 35.9a, src/services/lag_probe.py) is answered with "pong" here, at once.
// Boards (task 45.13): a page where a game is played says so with setBoard(true) while it is shown (a count - two board
// components at once count once); the socket tells the server with the "board" action, and says it again first thing
// on every (re)connection. Leaving the last board, not closing the last tab, is what the opponent hears as "left".
// Half-open sockets (task 43.13, P2-09): a dead TCP connection still reads OPEN, so the badge said "online" and moves went
// nowhere. While a live game is on (setLiveGame), the server pings every 5 s; no frame for HALF_OPEN_MS means the
// connection is dead - it is dropped and a reconnect starts (the game snapshot comes back with it).
// Moves without an answer (task 39.67, cold audit 12.12): a make_move written to a socket that died - closed, or half-open
// and still reading OPEN - was gone, the board took it back with the next snapshot and the player's clock ran on. Every
// make_move is kept until the server answers it (its move_made, move_ack or refusal by command_id, a newer position of
// that game, game_over) and goes out again on every new socket before anything queued since; the
// server applies a command_id once (websockets._make_move). While a move waits for its answer and no frame came since,
// the socket counts as dead after MOVE_ANSWER_SILENCE_MS instead of HALF_OPEN_MS. A refusal that answers one of this
// tab's waiting moves is remembered by its command id (wasRefused, task 39.185): a refusal reaches every tab of the
// player, and only the tab that showed the move has a move to take back.
// Game actions without an answer (task 39.188, cold audit 26.12): a resignation, an abort, a claim or a draw offer or answer
// written to a half-open socket was gone too - the screen had moved on (an accepted offer cleared) and only the 16 s
// watchdog noticed the dead socket. Each of KEPT_GAME_ACTIONS goes out with a command id and is kept like a move until
// the server's action_ack or refusal with that id, game_over of its game, or (a 'position' one) a newer position of its
// game (cold audit 27.12, task 39.195: some have no reply of their own, and a frame that merely crossed one - the
// opponent's move, a chat line - used to count as its answer, so an action lost with a dying socket was never resent);
// it makes a silent socket count as dead after MOVE_ANSWER_SILENCE_MS. On the next socket a
// 'standing' one (resign, abort_game, claim_abandoned) goes out again at once, in order with the moves: the server
// re-checks it and ignores it once the game is over (claim_game_end has one claimant). A 'position' one (the draw
// actions) answers the position it was made at, so it waits for that socket's snapshot of its game and goes out again
// only if the position is the same and the offer still fits; otherwise it is dropped and the snapshot shows the game. An
// offer sent again whose first copy did arrive (declined meanwhile, its draw_declined lost with the dead socket) is
// refused draw_offer_too_soon: wasResentDrawOffer tells the game hook so, and it shows no error.
// Every age and silence here is measured with the monotonic performance.now() (task 39.73, class 7): with Date.now() a
// jump of the system clock (NTP, a manual change) during a game replaced a healthy socket, or spotted a dead one late.

import {WS_BASE_URL} from '../config/api';
import {apiResponse} from './http';
import {withTimeLimit} from './timeLimit';
import {clearToken, getToken, onTokenChange, refreshOutcome, tokenSubject} from './authToken';
import {addBreadcrumb} from './breadcrumbs';
import {ACTION_EXPIRED_EVENT, CONNECTION_STATE_EVENT} from './connectionState';
import {PROTOCOL_VERSION} from './wsProtocol';
import {randomUuid} from './randomId';
import {isRecord} from './responseShape';
import type {ConnectionState} from './connectionState';

/** Milliseconds on a monotonic clock: ages and silences, never the wall-clock time (task 39.73). */
const monotonicNow = (): number => performance.now();

/**
 * A listener of one server event (task 48.16). The frame reaching it is already a checked object (see dispatch); the
 * listener declares the fields it reads, every one optional, and still checks their values - so a listener without a
 * declared shape gets Record<string, unknown>, never an unchecked `any`. The shapes follow the server's events
 * (src/api/websockets.py; the protocol version is pinned by wsProtocol.ts).
 */
export type SocketListener<T extends object = Record<string, unknown>> = (data: T) => void;
/** How listeners of any shape are kept: dispatch hands each the checked frame (one narrowing, in one place). */
type StoredListener = (data: Record<string, unknown>) => void;

/** Pause before reconnecting after a drop or a failed ticket issue; it doubles with every failure in a row. */
const RECONNECT_DELAY_MS = 1500;
/**
 * The close code of the server's own restart (WS_CLOSE_SERVICE_RESTART, src/services/connection_manager.py close_all_local):
 * an API process that stops closes its sockets so, and an update (scripts/deploy/update.sh) stops the old API only after
 * the new one is healthy and known to nginx.
 */
const SERVICE_RESTART_CLOSE = 1012;
/**
 * The first reconnect after a drop worth hurrying, spread evenly between these two, ms (tasks 39.131, 39.137): the
 * server's own restart close SERVICE_RESTART_CLOSE, whose successor already serves, and any other drop while a live game
 * is on the board - an update's new nginx replaces the old one, which drops every socket without a close frame
 * (scripts/deploy/update.sh). Every second without a socket is a second off the clock of a player to move, and the server
 * does not give it back: RECONNECT_DELAY_MS took 0.75-1.5 s of it at every update, and 2.25-4.5 s when its first attempt
 * came before the new nginx listened. Spread over half a second, so the sockets of a whole server do not arrive at once.
 */
const QUICK_RECONNECT_FROM_MS = 100;
const QUICK_RECONNECT_TO_MS = 600;
/**
 * For this long after such a drop, ms, a failed attempt is retried after QUICK_RETRY_FROM_MS-QUICK_RETRY_TO_MS instead of
 * the doubling RECONNECT_DELAY_MS (task 39.137): the new nginx listens again 0.5-1 s after the old one dropped the
 * sockets (CI's production stack check, 23.12.2026), so a first attempt may well come too early. Past the window the
 * outage is something else, and the usual pause - doubled once for the whole window - spares the server. The server's
 * first answer closes the window.
 */
const QUICK_WINDOW_MS = 3_000;
const QUICK_RETRY_FROM_MS = 250;
const QUICK_RETRY_TO_MS = 500;
/**
 * A quick window opens at most once in this long for each of its two causes, ms: an update closes a socket with 1012
 * once and then drops it once more as nginx restarts, while a server (or a proxy) that keeps closing after each answer
 * would otherwise be asked again every half second without end - the backoff starts over with every frame - until the
 * ticket limit stops all of the player's tabs.
 */
const QUICK_WINDOW_EVERY_MS = 60_000;
/** Why a quick window opened: the server's restart close, or another drop during a live game. */
type QuickCause = 'restart' | 'drop';
/** A pause spread evenly between two bounds, ms. */
const spread = (fromMs: number, toMs: number) => fromMs + Math.random() * (toMs - fromMs);
/** No frame for this long during a live game (the server pings every 5 s): the socket is half-open and is replaced. */
export const HALF_OPEN_MS = 16_000;
/** How often the half-open watchdog looks. */
const WATCHDOG_TICK_MS = 2_000;
/**
 * Replacements in a row after which the watchdog stops while no ping arrives (the review of #828): a game the server no
 * longer counts as live (its link gone, game_over lost) is not pinged, and replacing the socket every 18 s would never
 * end - the game hooks conclude such a game by their poll.
 */
const MAX_SILENT_REPLACEMENTS = 2;
/** The longest pause between reconnects, however many failed in a row. */
const MAX_RECONNECT_DELAY_MS = 30_000;
/** Pause after a 429 refusal on ticket issue: frequent attempts only extend the block. */
const RATE_LIMITED_RECONNECT_DELAY_MS = 15000;
/**
 * The longest wait for a ticket. A request lost in a dropped or half-open network could hang for minutes, and while it
 * hangs connect() does nothing (task 39.28); cut off, it counts as a failed attempt and a reconnect is scheduled.
 */
export const WS_TICKET_TIMEOUT_MS = 10_000;
/**
 * The longest wait for the socket to open after its ticket (the handshake). A handshake lost in a network switch (Wi-Fi to
 * mobile right after the ticket) could hang for minutes, and while it hangs connect() does nothing, a queued move waits
 * and the half-open watchdog sees no open socket (task 39.186); given up, it counts as a failed attempt.
 */
export const WS_OPEN_TIMEOUT_MS = 10_000;
/**
 * Actions whose loss harms nothing - chat lines and the delay probe - may be dropped while they wait for a connection
 * (task 39.31): typed long ago, they arrived in a burst into the server's flood limit. Every other action - a move,
 * a resignation, a draw or rematch answer, a lobby action - has no other way to the server, so while it waits for a
 * connection it is never dropped (an independent review caught a lost move in the first version). Once written to a
 * socket, only a move and KEPT_GAME_ACTIONS are kept until answered (tasks 39.67, 39.188).
 */
export const DROPPABLE_WHILE_WAITING: ReadonlySet<string> = new Set(['chat', 'chat_message', 'ping', 'pong']);
/**
 * A move sent with no frame from the server since, for this long, during a live game: the socket is dead (task 39.67).
 * The server pings every 5 s and answers a move at once, so a living socket always speaks within it.
 */
export const MOVE_ANSWER_SILENCE_MS = 6_000;
/** At most this many moves and game actions wait for their answer (one per game in practice); a newer one pushes the oldest out. */
export const MAX_UNANSWERED_MOVES = 8;
/** The action of a move: kept by its command id (task 39.67). */
const MOVE_ACTION = 'make_move';
/**
 * How a kept game action goes out again on the next socket (task 39.188): 'standing' at once, in order with the moves -
 * the server re-checks it (websockets._resign, _abort_game, _claim_abandoned) and ignores one for a finished game;
 * 'position' only after that socket's snapshot shows the position it was made at with the offer still fitting.
 */
type KeptKind = 'standing' | 'position';
/**
 * The game actions kept until answered, like a move (task 39.188), with how each goes out again. A new in-game action
 * whose loss would harm the player is an entry here.
 */
export const KEPT_GAME_ACTIONS: ReadonlyMap<string, KeptKind> = new Map<string, KeptKind>([
    ['resign', 'standing'], ['abort_game', 'standing'], ['claim_abandoned', 'standing'],
    ['offer_draw', 'position'], ['accept_draw', 'position'], ['decline_draw', 'position'],
]);
/** The latest position (state_version) of at most this many games is remembered, to bind a draw action to its position. */
const MAX_KNOWN_POSITIONS = 16;
/**
 * An unanswered move older than this is not sent again: after so long the board has been resynced by the snapshot and
 * the polls, and the server would refuse a move for a position that moved on anyway (state_version, ply).
 */
export const UNANSWERED_MOVE_MAX_AGE_MS = 10 * 60_000;

/**
 * A make_move (task 39.67) or a game action (task 39.188) kept until the server answers it: action - its name, commandId -
 * the id its answer names (task 39.195), sentVersion - the position it was made at (a move's own state_version; for a game
 * action the latest one this socket saw, null if none), at - when the player made it (its age), sentAt - when it last went
 * out, socket - the one it last went out on (null: still queued).
 */
interface UnansweredMove {
    action: string;
    commandId: string | null;
    gameId: number;
    sentVersion: number | null;
    text: string;
    at: number;
    sentAt: number;
    socket: WebSocket | null;
}

/** At most this many droppable actions wait; a newer one pushes the oldest droppable out. */
export const MAX_PENDING_MESSAGES = 50;
/** A droppable action that waited longer than this is not sent on reconnect. */
export const PENDING_MAX_AGE_MS = 30_000;
/**
 * Lobby actions that start something new - a seek, a challenge, an invitation, a rematch, watching a game (task 39.71).
 * Queued while offline, one used to go out whenever the network came back, an hour later too: the player was suddenly
 * in a game they had forgotten. Past LOBBY_ACTION_MAX_AGE_MS one is not sent; listeners of ACTION_EXPIRED_EVENT hear
 * which, so the board stops "searching" and says so. In-game actions (a move, a resignation, a draw answer) are never
 * dropped: the server refuses them itself once the game moved on.
 */
export const EXPIRING_WHILE_WAITING: ReadonlySet<string> = new Set([
    'join_queue', 'create_invite', 'accept_invite', 'accept_challenge', 'offer_rematch', 'accept_rematch', 'spectate_game',
]);
/** How long a lobby action may wait for the connection: a short drop keeps it, a long absence does not. */
export const LOBBY_ACTION_MAX_AGE_MS = 120_000;

/** The server answered 401 to the ticket request: the token expired or was revoked. */
class AuthExpiredError extends Error {}

/** The server answered 429 to the ticket request: too many connections. */
class RateLimitedError extends Error {}

/**
 * One-time ticket for WebSocket. The JWT is not put into the WebSocket URL: URLs end up in the logs of the
 * server and proxies. The ticket is obtained over HTTP with the token in a header; it is valid ~30 s and only once.
 */
async function fetchWsTicket(token: string): Promise<string> {
    // The body is read under the same time limit: it can stall too.
    return withTimeLimit(WS_TICKET_TIMEOUT_MS, 'ws-ticket: no answer in time', async (signal) => {
        const res = await apiResponse(`/auth/ws-ticket`, {
            method: 'POST',
            headers: {Authorization: `Bearer ${token}`},
            signal,
        });
        if (res.status === 401) throw new AuthExpiredError('Session expired');
        if (res.status === 429) throw new RateLimitedError('Too many reconnects');
        if (!res.ok) throw new Error(`ws-ticket: HTTP ${res.status}`);
        const data: unknown = await res.json();
        // An answer without a ticket would open a socket the server refuses: fail here, and the reconnect pause applies.
        if (!isRecord(data) || typeof data.ticket !== 'string' || !data.ticket) {
            throw new Error('ws-ticket: unexpected answer');
        }
        return data.ticket;
    });
}

class GameWebSocketService {
    private ws: WebSocket | null = null;
    // The latest access token of the connected player (refreshed tokens replace it) and whose it is (the JWT sub):
    // the connection belongs to the player, not to one 15-minute token (review 03.12.2026, C-03).
    private currentToken: string | null = null;
    private currentUser: string | null = null;
    // Reconnects failed in a row since the last open connection: the pause grows with it.
    private failures = 0;
    // When a quick window last opened for each cause (monotonic, ms; QUICK_WINDOW_EVERY_MS), and until when the open one
    // lasts (QUICK_WINDOW_MS): the server's answer, a disconnect or another player closes it sooner.
    private quickWindowAt: Record<QuickCause, number> = {restart: -Infinity, drop: -Infinity};
    private quickUntil = -Infinity;
    private listeners: { [event: string]: StoredListener[] } = {};
    private pendingMessages: {text: string; action: string; at: number; droppable: boolean}[] = [];
    // Moves and game actions sent and not yet answered, oldest first (tasks 39.67, 39.188).
    private unanswered: UnansweredMove[] = [];
    /**
     * Whether the server acknowledges kept game actions (task 39.195). A server from before (a rolled-back API) refuses
     * their command_id as invalid_message: the refused one goes out again without it, quietly, and later ones go plain,
     * unkept, as before 39.188 - until the page reloads or the player signs out.
     */
    private acks = true;
    // The latest position (state_version) seen for each game, oldest first, at most MAX_KNOWN_POSITIONS (task 39.188).
    private knownVersions = new Map<number, number>();
    // Games whose draw offer went out again after a snapshot, with that position (wasResentDrawOffer, task 39.188).
    private resentOffers = new Map<number, number>();
    // Command ids of this tab's waiting moves a refusal answered, newest last, at most MAX_UNANSWERED_MOVES (task 39.185).
    private refusedMoves: string[] = [];
    // How many board components of this tab are shown (setBoard); above zero the socket is a board for the server.
    private boards = 0;
    // A live game is on (setLiveGame): the server pings, so silence means a dead connection (task 43.13, P2-09).
    private liveGame = false;
    private lastFrameAt = 0;
    // Watchdog replacements since the server last pinged (MAX_SILENT_REPLACEMENTS).
    private silentReplacements = 0;
    private watchdog: ReturnType<typeof setInterval> | null = null;
    private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    // The reconnect waits out a 429 of the ticket (RATE_LIMITED_RECONNECT_DELAY_MS): a message sent meanwhile only joins
    // the queue, as a new ticket request would extend the block (audit 39.256). The scheduled reconnect ends the pause.
    private rateLimitPause = false;
    // A ticket request is in flight; the attempt number discards stale ones (after disconnect or a token change).
    private connecting = false;
    private attempt = 0;
    private state: ConnectionState = 'reconnecting';

    constructor() {
        // A refreshed token of the same player only replaces the one used for the next ticket - the open game socket
        // is not touched.
        onTokenChange((token) => {
            const subject = tokenSubject(token);
            if (token && subject !== null && subject === this.currentUser) this.currentToken = token;
        });
        if (typeof window === 'undefined') return;
        window.addEventListener('offline', () => this.setState('offline'));
        window.addEventListener('online', () => {
            if (!this.currentToken) return;
            // A short loss may leave the socket open: then the connection is simply back.
            if (this.ws && this.ws.readyState === WebSocket.OPEN) {
                this.setState('online');
                return;
            }
            this.setState('reconnecting');
            if (this.reconnectTimer) {
                clearTimeout(this.reconnectTimer);
                this.reconnectTimer = null;
            }
            this.connect(this.currentToken);
        });
    }

    /** Changes the state and tells the subscribers of CONNECTION_STATE_EVENT; an unchanged state is not repeated. */
    private setState(next: ConnectionState) {
        if (this.state === next) return;
        this.state = next;
        this.dispatch(this.listeners[CONNECTION_STATE_EVENT], {event: CONNECTION_STATE_EVENT, state: next});
    }

    /**
     * Hands an event to each listener on its own: one that throws is logged with the event's name and the others still
     * get it (task 39.30 - one throwing listener used to cut the rest off, logged as a JSON error).
     */
    private dispatch(callbacks: StoredListener[] | undefined, data: Record<string, unknown>) {
        for (const callback of [...(callbacks ?? [])]) {
            try {
                callback(data);
            } catch (e) {
                // The event name comes from the server: an argument, never part of the format string.
                console.error('WebSocket listener failed for event', String(data.event), e);
            }
        }
    }

    /** The socket is open right now: an action sent through it arrives without waiting for a reconnect. */
    isOnline(): boolean {
        return this.ws !== null && this.ws.readyState === WebSocket.OPEN;
    }

    /** The state while a reconnect is pending: offline when the device itself has no network. */
    private lostState(): ConnectionState {
        return typeof navigator !== 'undefined' && navigator.onLine === false ? 'offline' : 'reconnecting';
    }

    /**
     * Open a connection (or keep the already open one). Only another player (logout and login as someone else) reopens
     * it; a refreshed token of the same player is just kept for the next ticket.
     */
    connect(token: string) {
        if (!token) return;
        const user = tokenSubject(token) ?? token;

        if (this.currentUser && this.currentUser !== user) {
            this.rateLimitPause = false;      // another player's block is not this one's
            this.closeSocket();
            // Another player's moves and queued actions are not theirs to send (review of #911).
            this.unanswered = [];
            this.refusedMoves = [];
            this.knownVersions.clear();
            this.resentOffers.clear();
            this.pendingMessages = [];
            this.attempt += 1;
            this.connecting = false;
            this.failures = 0;
            this.resetQuickWindows();
        }

        this.currentUser = user;
        this.currentToken = token;

        if (this.isOpenOrOpening()) return;

        if (this.reconnectTimer) {
            clearTimeout(this.reconnectTimer);
            this.reconnectTimer = null;
        }

        void this.openSocket(token);
    }

    /**
     * Get a ticket and open the socket. A 401 first refreshes the session once (the access token lives 15 minutes, a
     * game longer) and only then means logout; 429 and other errors retry after a growing pause.
     */
    private async openSocket(token: string) {
        this.connecting = true;
        this.rateLimitPause = false;          // an attempt has started (the timer's, or a connect() that cut it short)
        const attempt = ++this.attempt;
        const user = this.currentUser;

        let ticket: string;
        try {
            try {
                ticket = await fetchWsTicket(getToken() ?? token);
            } catch (err) {
                if (!(err instanceof AuthExpiredError)) throw err;
                const outcome = await refreshOutcome();
                if (outcome.kind === 'unavailable') throw new Error('session refresh unanswered');  // retried, no logout
                if (outcome.kind === 'none' || attempt !== this.attempt) throw err;
                ticket = await fetchWsTicket(outcome.token);
            }
        } catch (err) {
            if (attempt !== this.attempt) return;
            this.connecting = false;
            if (err instanceof AuthExpiredError) {
                this.handleAuthExpired();
            } else {
                console.warn('Failed to get a WebSocket ticket:', err);
                this.setState(this.lostState());
                // A 429 is never hurried, inside a quick window or not: frequent attempts only extend the block.
                if (err instanceof RateLimitedError) {
                    this.rateLimitPause = true;
                    this.scheduleReconnect(RATE_LIMITED_RECONNECT_DELAY_MS);
                } else {
                    this.reconnectSoon(null);
                }
            }
            return;
        }

        if (attempt !== this.attempt || this.currentUser !== user) return;  // disconnected or another player meanwhile
        this.connecting = false;

        // boards=1: this client announces its boards (setBoard, task 45.13), so the server takes only a board as "back".
        const wsUrl = `${WS_BASE_URL}/api/v1/ws/matchmaking?ticket=${encodeURIComponent(ticket)}&boards=1`;
        // Handlers are bound to their own socket: a previously closed socket (token change, reconnect)
        // reports the close with a delay, and without a check its onclose would reset
        // the reference to the already new socket — that one would stay alive, and the next send() would open
        // a second connection, and every event would arrive twice.
        const socket = new WebSocket(wsUrl);
        this.ws = socket;
        // Whether the server has spoken on this socket: a close before that is a failed attempt, not a dropped connection.
        let heard = false;
        // A handshake that never ends is given up (task 39.186); opening or closing first stops the wait.
        const openTimer = setTimeout(() => this.giveUpOpening(socket), WS_OPEN_TIMEOUT_MS);

        socket.onopen = () => {
            clearTimeout(openTimer);
            if (this.ws !== socket) return;
            addBreadcrumb('socket', 'open');
            this.setState('online');
            // The role first, so a join_queue or a move queued while offline already comes from a board (task 45.13).
            if (this.boards > 0) socket.send(this.encode('board', {on: true}));
            this.lastFrameAt = monotonicNow();
            this.resendUnanswered(socket);
            const oldest = monotonicNow() - PENDING_MAX_AGE_MS;
            const oldestLobby = monotonicNow() - LOBBY_ACTION_MAX_AGE_MS;
            let stale = 0;
            const expired: string[] = [];
            while (this.pendingMessages.length > 0 && socket.readyState === WebSocket.OPEN) {
                const msg = this.pendingMessages.shift();
                if (!msg) continue;
                if (msg.droppable && msg.at < oldest) stale += 1;
                else if (EXPIRING_WHILE_WAITING.has(msg.action) && msg.at < oldestLobby) expired.push(msg.action);
                else socket.send(msg.text);
            }
            if (stale) console.warn(`Dropped ${stale} chat line(s) or probe(s) that waited too long for the connection`);
            for (const action of expired) {
                addBreadcrumb('socket', `dropped a stale ${action}`);
                this.dispatch(this.listeners[ACTION_EXPIRED_EVENT], {event: ACTION_EXPIRED_EVENT, action});
            }
            for (const move of this.unanswered) {
                if (move.socket !== null) continue;
                move.socket = socket;                                          // the queued ones went out just now
                move.sentAt = monotonicNow();
            }
        };

        socket.onmessage = (event) => {
            if (this.ws !== socket) return;
            this.lastFrameAt = monotonicNow();
            // The server spoke: the connection really works. Reset the backoff here, not on open - a server that
            // accepts and closes at once must still meet a growing pause (independent review of C-03). A quick window
            // ends here too: the socket is back.
            heard = true;
            this.failures = 0;
            this.quickUntil = -Infinity;
            let parsed: unknown;
            try {
                parsed = JSON.parse(event.data);
            } catch (e) {
                console.error('Failed to parse WebSocket JSON:', e);
                return;
            }
            // Every server frame is an object with an event name (src/api/websockets.py); anything else is dropped here,
            // before a listener reads fields of it (task 48.16).
            if (!isRecord(parsed)) {
                console.error('WebSocket frame is not an object');
                return;
            }
            const data = parsed;
            const eventType = String(data.event);
            if (this.noteAnswer(data, socket)) return;
            // The server measures the network delay itself (task 35.9a): a ping is answered at once, before any
            // listener, so the round trip is not stretched by the page's own work.
            if (eventType === 'ping') {
                this.silentReplacements = 0;         // the server pings: the watchdog may act again
                this.send('pong', {n: data.n});
                return;
            }
            addBreadcrumb('socket', `event ${eventType}`);
            this.dispatch(this.listeners[eventType], data);
            this.dispatch(this.listeners['*'], data);
        };

        socket.onclose = (event) => {
            clearTimeout(openTimer);
            if (this.ws !== socket) return;
            addBreadcrumb('socket', `close ${event.code}`);
            this.ws = null;
            if (event.code === 1008) {
                // 1008: the tokens were revoked (password change, logout everywhere) - or only this ticket was refused (too
                // old after a slow connect, lost in a Redis restart). The refresh cookie tells which: a refused session logs
                // out, a working one reconnects, no answer retries (independent review of C-03). The socket is gone already:
                // the board shows it at once, not after the refresh answers (task 42.20).
                if (this.currentToken) this.setState(this.lostState());
                void this.recheckSession();
                return;
            }
            // 1000 — normal close (the client itself closes the socket this way in closeSocket): no need to reconnect.
            if (this.currentToken && event.code !== 1000) {
                this.setState(this.lostState());
                if (heard) {
                    this.reconnectSoon(event.code === SERVICE_RESTART_CLOSE ? 'restart' : this.liveGame ? 'drop' : null);
                } else {
                    // A ticket was issued and the socket still refused (the per-player socket cap, a server not taking
                    // sockets yet): hurrying would only spend the ticket budget all of the player's tabs share
                    // (RATE_LIMIT_WS_TICKETS), so a quick window ends here and none opens (review of 39.137).
                    this.quickUntil = -Infinity;
                    this.scheduleReconnect(RECONNECT_DELAY_MS);
                }
            }
        };

        socket.onerror = (error) => {
            console.error('WebSocket error:', error);
        };
    }

    /**
     * A live game is on the board (true) or ended / left (false): while it is, the server pings every 5 s and the
     * watchdog replaces a socket silent for HALF_OPEN_MS (task 43.13, P2-09).
     */
    setLiveGame(on: boolean) {
        if (on && !this.liveGame) this.silentReplacements = 0;      // a new live game: the watchdog may act again
        this.liveGame = on;
        if (on) {
            this.lastFrameAt = monotonicNow();
            if (!this.watchdog) this.watchdog = setInterval(() => this.checkHalfOpen(), WATCHDOG_TICK_MS);
        } else if (this.watchdog) {
            clearInterval(this.watchdog);
            this.watchdog = null;
        }
    }

    /**
     * A socket still connecting WS_OPEN_TIMEOUT_MS after it was created is given up (task 39.186): forgotten first, so
     * its late events are ignored (every handler checks its socket), closed, and replaced like a socket refused before
     * the server spoke - the lost state, the usual growing pause. No quick window can be open here: one opens only when a
     * socket the server spoke on closes, and it lasts QUICK_WINDOW_MS, far shorter than this wait for the next socket. A
     * queued move goes out on the socket that opens.
     */
    private giveUpOpening(socket: WebSocket) {
        // Not the socket any more (signed out and in, replaced), or open already: the browser changes readyState before
        // its open event runs, so a socket that opened at the deadline is kept.
        if (this.ws !== socket || socket.readyState !== WebSocket.CONNECTING) return;
        addBreadcrumb('socket', 'open timed out: replaced');
        console.warn(`The WebSocket did not open in ${WS_OPEN_TIMEOUT_MS} ms: reconnecting`);
        this.ws = null;
        try {
            socket.close();
        } catch {
            // a handshake this stuck may refuse even the close - the socket is already forgotten
        }
        this.setState(this.lostState());
        this.scheduleReconnect(RECONNECT_DELAY_MS);
    }

    private checkHalfOpen() {
        const socket = this.ws;
        if (!this.liveGame || !socket || socket.readyState !== WebSocket.OPEN) return;
        // A move or a game action waiting for its answer with no frame since it went out (tasks 39.67, 39.188): dead sooner
        // than plain silence.
        const waiting = this.unanswered.find((move) => move.socket === socket && move.sentAt >= this.lastFrameAt);
        const moveSilent = waiting !== undefined && monotonicNow() - waiting.sentAt > MOVE_ANSWER_SILENCE_MS;
        if (!moveSilent && monotonicNow() - this.lastFrameAt <= HALF_OPEN_MS) return;
        if (this.silentReplacements >= MAX_SILENT_REPLACEMENTS) return;      // the server is not pinging this game
        this.silentReplacements += 1;
        addBreadcrumb('socket', moveSilent ? `half-open: ${waiting.action} unanswered, replaced` : 'half-open: replaced');
        console.warn(moveSilent
            ? `No frame from the server for ${MOVE_ANSWER_SILENCE_MS} ms after ${waiting.action}: reconnecting`
            : `No frame from the server for ${HALF_OPEN_MS} ms during a game: reconnecting`);
        this.ws = null;                       // its late close event is ignored (onclose checks the socket)
        try {
            socket.close(4000);
        } catch {
            // a socket this dead may refuse even the close - it is already forgotten
        }
        this.setState(this.lostState());
        this.scheduleReconnect(RECONNECT_DELAY_MS);
    }

    /**
     * A reconnect after delayMs, doubled with every failure in a row up to MAX_RECONNECT_DELAY_MS, with a random spread
     * of up to a half - so many tabs after a server restart do not all come back in the same instant. The newest token is
     * used.
     */
    private scheduleReconnect(delayMs: number) {
        const grown = Math.min(MAX_RECONNECT_DELAY_MS, delayMs * 2 ** this.failures);
        this.reconnectAfter(grown * (0.5 + Math.random() / 2));
    }

    /**
     * The reconnect after a drop or a failed attempt (tasks 39.131, 39.137). Inside an open quick window it comes after
     * QUICK_RETRY_FROM_MS-QUICK_RETRY_TO_MS; a drop worth hurrying (cause) opens a window, if its cause has not opened one
     * within QUICK_WINDOW_EVERY_MS, and reconnects after QUICK_RECONNECT_FROM_MS-QUICK_RECONNECT_TO_MS; anything else
     * waits the usual doubling pause. A failed attempt carries no cause - a ticket that fails here, a socket refused before
     * the server spoke in onclose, which also ends the window, a socket that never opened (giveUpOpening) - so it opens
     * no window, and one update's drop never uses
     * up the window of the next. A cause comes only from a socket the server spoke on, and its first frame closed any
     * window, so a cause never meets an open one.
     */
    private reconnectSoon(cause: QuickCause | null) {
        const now = monotonicNow();
        if (now < this.quickUntil) {
            this.reconnectAfter(spread(QUICK_RETRY_FROM_MS, QUICK_RETRY_TO_MS), false);
        } else if (cause && now - this.quickWindowAt[cause] >= QUICK_WINDOW_EVERY_MS) {
            this.quickWindowAt[cause] = now;
            this.quickUntil = now + QUICK_WINDOW_MS;
            this.reconnectAfter(spread(QUICK_RECONNECT_FROM_MS, QUICK_RECONNECT_TO_MS));
        } else {
            this.scheduleReconnect(RECONNECT_DELAY_MS);
        }
    }

    /** Forget the quick windows: a new player, or the end of the session, starts with both causes free and none open. */
    private resetQuickWindows() {
        this.quickWindowAt = {restart: -Infinity, drop: -Infinity};
        this.quickUntil = -Infinity;
    }

    /**
     * A reconnect after exactly waitMs. It counts as a failure in a row until the server answers (onmessage resets it),
     * except a quick retry inside a window (counted false): a window counts once, so the pause after it is doubled once.
     */
    private reconnectAfter(waitMs: number, counted = true) {
        if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
        if (counted) this.failures += 1;
        this.reconnectTimer = setTimeout(() => {
            this.reconnectTimer = null;
            this.rateLimitPause = false;
            const token = getToken() ?? this.currentToken;
            if (token && this.currentToken) {
                this.connect(token);
            }
        }, waitMs);
    }

    /** A socket is open or on its way (a ticket is being fetched, or the socket is connecting). */
    private isOpenOrOpening(): boolean {
        if (this.connecting) return true;
        return Boolean(this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING));
    }

    /**
     * After a 1008 close: log out only if the session itself is gone; otherwise reconnect - unless a move sent or the
     * network coming back opened a new socket while the refresh was answering (audit 39.255: the state said
     * "reconnecting" over an open socket, and the scheduled reconnect did nothing).
     */
    private async recheckSession() {
        const user = this.currentUser;
        const outcome = await refreshOutcome();
        if (this.currentUser !== user || user === null) return;  // logged out or another player meanwhile: not ours
        if (outcome.kind === 'none') {
            this.handleAuthExpired();
            return;
        }
        if (this.isOpenOrOpening()) return;
        this.setState(this.lostState());
        this.scheduleReconnect(RECONNECT_DELAY_MS);
    }

    private handleAuthExpired() {
        // The session could not be refreshed or was revoked — clear it and notify the app. The UI logs out via clearToken()
        // (onTokenChange subscription in App.tsx); the regence-auth-expired event is listened to only by tests.
        this.currentToken = null;
        this.currentUser = null;
        this.pendingMessages = [];
        // A ticket request still in flight is dropped, and it no longer counts as connecting: it would return on the
        // changed player without clearing the flag, and connect() after the next sign-in would open nothing (39.257).
        this.attempt += 1;
        this.connecting = false;
        this.resetQuickWindows();             // whoever signs in next starts with both causes free
        clearToken();
        window.dispatchEvent(new Event('regence-auth-expired'));
    }

    private closeSocket() {
        if (this.ws) {
            try {
                this.ws.close(1000);
            } catch {
                // ignore
            }
            this.ws = null;
        }
    }

    /**
     * Subscribe to a server event by name ('*' — to all); subscribing again with the same function is not duplicated.
     * T is the shape the listener reads (SocketListener): the one place a checked frame is handed over as that shape.
     */
    on<T extends object = Record<string, unknown>>(event: string, callback: SocketListener<T>) {
        const stored = callback as StoredListener;
        if (!this.listeners[event]) {
            this.listeners[event] = [];
        }
        if (!this.listeners[event].includes(stored)) {
            this.listeners[event].push(stored);
        }
    }

    off<T extends object = Record<string, unknown>>(event: string, callback: SocketListener<T>) {
        if (!this.listeners[event]) return;
        const stored = callback as StoredListener;
        this.listeners[event] = this.listeners[event].filter(cb => cb !== stored);
    }

    /** Whether a move of this game was sent and has no answer yet (task 39.67): the game hook keeps it on the board. */
    hasUnansweredMove(gameId: number): boolean {
        return this.unanswered.some((move) => move.action === MOVE_ACTION && move.gameId === gameId);
    }

    /**
     * Whether a game action of this game is kept, unanswered (task 39.188): the game hook keeps showing a draw offer that
     * is still on its way after the reconnect snapshot, which does not show it yet.
     */
    hasKeptAction(gameId: number, action: string): boolean {
        return this.unanswered.some((kept) => kept.action === action && kept.gameId === gameId);
    }

    /**
     * Whether this game's draw offer went out again after the reconnect snapshot at the position the game is still at
     * (task 39.188). A draw_offer_too_soon refusal then means the first copy did arrive and was declined while the socket
     * was dead: the game hook shows no error and takes the offer away.
     */
    wasResentDrawOffer(gameId: number): boolean {
        const at = this.resentOffers.get(gameId);
        return at !== undefined && at === this.knownVersions.get(gameId);
    }

    /**
     * Whether a refusal answered a move this tab sent with this command id while it waited for its answer (task 39.185).
     * Known before any listener runs: the game hook takes such a move back. Another tab's move, or one move_made had
     * already answered (a late refusal of a copy), is not this tab's refused move; nor is a move never kept (no command
     * id) or one dropped by age or by the bound - its refusal takes nothing back, as before.
     */
    wasRefused(commandId: unknown): boolean {
        return typeof commandId === 'string' && this.refusedMoves.includes(commandId);
    }

    /**
     * Keeps a make_move (task 39.67) or a game action of KEPT_GAME_ACTIONS (task 39.188) until its answer. A move without a
     * command id cannot be told apart, and an action without a game id answers nothing: neither is kept.
     */
    private keepUntilAnswered(action: string, payload: Record<string, unknown>, text: string, socket: WebSocket | null) {
        const gameId = Number(payload.game_id);
        let commandId: string | null = null;
        let sentVersion: number | null;
        if (typeof payload.command_id !== 'string' || !payload.command_id) return;
        commandId = payload.command_id;
        if (action === MOVE_ACTION) {
            sentVersion = Number(payload.state_version ?? 0);
        } else {
            if (!KEPT_GAME_ACTIONS.has(action) || !Number.isFinite(gameId)) return;
            sentVersion = this.knownVersions.get(gameId) ?? null;
            // A repeated click keeps one copy, the newest: copies would push waiting moves out of the bound.
            this.unanswered = this.unanswered.filter((kept) => kept.action !== action || kept.gameId !== gameId);
            // The player offers again: a refusal of this offer is a real one, shown as usual (wasResentDrawOffer).
            if (action === 'offer_draw') this.resentOffers.delete(gameId);
        }
        this.unanswered.push({
            action, commandId, gameId, sentVersion, text, at: monotonicNow(), sentAt: monotonicNow(), socket,
        });
        if (this.unanswered.length > MAX_UNANSWERED_MOVES) this.unanswered.shift();
    }

    /** Remembers the latest position of a game an event names (task 39.188), at most MAX_KNOWN_POSITIONS games. */
    private noteVersion(gameId: number | null, version: number | null) {
        if (gameId === null || version === null || !Number.isFinite(gameId) || !Number.isFinite(version)) return;
        const known = this.knownVersions.get(gameId);
        this.knownVersions.delete(gameId);                       // re-inserted: the newest last
        this.knownVersions.set(gameId, known === undefined ? version : Math.max(known, version));
        if (this.knownVersions.size > MAX_KNOWN_POSITIONS) {
            const oldest = this.knownVersions.keys().next();
            if (!oldest.done) this.knownVersions.delete(oldest.value);
        }
    }

    /**
     * Forgets the moves and game actions a server event on this socket answers. A move (task 39.67): move_made, move_ack or
     * a refusal (error) with its command_id - the server echoes it in every refusal of a move (reject_move, _reject,
     * ctx.error); a position of that game newer than the one the move was sent from (it went in, or the game moved past
     * it); game_over of that game. A refusal without a command id (a server before 39.67) answers every waiting move of the
     * game it names. A game action (task 39.188): its action_ack or refusal by command id (task 39.195); game_over of its
     * game; for a 'position' one, a newer position of its game. Then a snapshot of a game sends its waiting 'position'
     * actions again or drops them (resendOnSnapshot).
     */
    private noteAnswer(data: Record<string, unknown>, socket: WebSocket): boolean {
        const event = data.event;
        if (data.code === 'invalid_message' && isRecord(data.params) && data.params.field === 'command_id') {
            this.acks = false;
            this.unanswered = this.unanswered.filter((kept) => {
                if (kept.action !== data.action) return true;
                socket.send(kept.text.replace(`,"command_id":"${kept.commandId}"`, ''));
                return false;
            });
            return true;
        }
        const gameId = data.game_id == null ? null : Number(data.game_id);
        const version = data.state_version == null ? null : Number(data.state_version);
        this.noteVersion(gameId, version);
        if (this.unanswered.length === 0) return false;
        const named = typeof data.command_id === 'string';
        const legacyRefusal = event === 'error' && !named && gameId !== null
            && (data.action === MOVE_ACTION || (data.action === undefined && data.reason !== undefined));
        this.unanswered = this.unanswered.filter((kept) => {
            if (data.command_id === kept.commandId && /^(move_made|move_ack|action_ack|error)$/.test(String(event))) {
                if (event === 'error' && kept.action === MOVE_ACTION) this.noteRefused(String(kept.commandId));
                return false;
            }
            if (kept.action !== MOVE_ACTION) {
                if (gameId !== kept.gameId) return true;
                if (event === 'game_over') return false;
                return !(KEPT_GAME_ACTIONS.get(kept.action) === 'position' && version !== null
                    && (kept.sentVersion === null || version > kept.sentVersion));
            }
            if (gameId !== kept.gameId) return true;
            if (legacyRefusal || event === 'game_over') return false;
            return !(version !== null && kept.sentVersion !== null && version > kept.sentVersion
                && (event === 'move_made' || event === 'move_ack' || event === 'match_found'));
        });
        if (event === 'match_found' && gameId !== null && version !== null) {
            this.resendOnSnapshot(data, gameId, version, socket);
        }
        return false;
    }

    /**
     * The snapshot of a game on a new socket (websockets._active_game_snapshot, task 39.188): a 'position' action of that
     * game that went out on an earlier socket goes out again once if the snapshot shows the position it was made at and
     * the offer still fits - an offer only with no offer standing (this player's own standing offer means the first copy
     * arrived), an answer only to the opponent's standing offer. Otherwise it is dropped: the snapshot shows the game.
     */
    private resendOnSnapshot(data: Record<string, unknown>, gameId: number, version: number, socket: WebSocket) {
        const offerFrom = data.draw_offer_from == null ? null : Number(data.draw_offer_from);
        const opponentOffers = offerFrom !== null && offerFrom === Number(data.opponent_id);
        let resent = 0;
        this.unanswered = this.unanswered.filter((kept) => {
            if (kept.gameId !== gameId || kept.socket === null || kept.socket === socket
                || KEPT_GAME_ACTIONS.get(kept.action) !== 'position') return true;
            const fits = kept.action === 'offer_draw' ? offerFrom === null : opponentOffers;
            if (kept.sentVersion !== version || !fits) return false;
            socket.send(kept.text);
            kept.socket = socket;
            kept.sentAt = monotonicNow();
            resent += 1;
            if (kept.action === 'offer_draw') this.noteResentOffer(gameId, version);
            return true;
        });
        if (resent) addBreadcrumb('socket', `resent ${resent} draw action(s) after the snapshot`);
    }

    /** Remembers a draw offer sent again after a snapshot at that position (wasResentDrawOffer), at most MAX_KNOWN_POSITIONS games. */
    private noteResentOffer(gameId: number, version: number) {
        this.resentOffers.delete(gameId);
        this.resentOffers.set(gameId, version);
        if (this.resentOffers.size > MAX_KNOWN_POSITIONS) {
            const oldest = this.resentOffers.keys().next();
            if (!oldest.done) this.resentOffers.delete(oldest.value);
        }
    }

    /** Remembers a refused waiting move of this tab (wasRefused), keeping the newest MAX_UNANSWERED_MOVES. */
    private noteRefused(commandId: string) {
        this.refusedMoves.push(commandId);
        if (this.refusedMoves.length > MAX_UNANSWERED_MOVES) this.refusedMoves.shift();
    }

    /**
     * Sends again, on a new socket, the moves (task 39.67) and the 'standing' game actions (task 39.188) that went out on an
     * earlier one and got no answer, in the order they were made; a 'position' action waits for the snapshot
     * (resendOnSnapshot).
     */
    private resendUnanswered(socket: WebSocket) {
        const oldest = monotonicNow() - UNANSWERED_MOVE_MAX_AGE_MS;
        this.unanswered = this.unanswered.filter((move) => move.at >= oldest);
        let resent = 0;
        for (const move of this.unanswered) {
            if (move.socket === null || move.socket === socket) continue;      // queued: the flush sends it
            if (KEPT_GAME_ACTIONS.get(move.action) === 'position') continue;  // after the snapshot
            socket.send(move.text);
            move.socket = socket;
            move.sentAt = monotonicNow();
            resent += 1;
        }
        if (resent) addBreadcrumb('socket', `resent ${resent} unanswered move(s) or action(s)`);
    }

    /**
     * Send an action {action, v, ...payload} (v - the protocol version, services/wsProtocol.ts). Without an open connection the message waits in the queue and is sent after
     * connecting (the connection is started right here); only chat and probes (DROPPABLE_WHILE_WAITING) are bounded
     * by MAX_PENDING_MESSAGES and PENDING_MAX_AGE_MS, and lobby actions (EXPIRING_WHILE_WAITING) by LOBBY_ACTION_MAX_AGE_MS. If the player is not logged in, the message is lost with a console entry.
     */
    private encode(action: string, payload: Record<string, unknown> = {}): string {
        return JSON.stringify({action, v: PROTOCOL_VERSION, ...payload});
    }

    /**
     * A board where a game is played is shown (true) or hidden (false) in this tab (task 45.13). Counted: the socket is a
     * board while any is shown. Sent only on an open socket - a reconnection says it again (onopen), so nothing is queued.
     */
    setBoard(on: boolean) {
        const before = this.boards > 0;
        this.boards = Math.max(0, this.boards + (on ? 1 : -1));
        const now = this.boards > 0;
        if (before !== now && this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(this.encode('board', {on: now}));
        }
    }

    send(action: string, payload: Record<string, unknown> = {}) {
        if (this.acks && KEPT_GAME_ACTIONS.has(action)) payload = {command_id: randomUuid(), ...payload};  // its ack names it
        const serialized = this.encode(action, payload);
        const open = this.ws !== null && this.ws.readyState === WebSocket.OPEN;
        this.keepUntilAnswered(action, payload, serialized, open ? this.ws : null);

        if (open && this.ws) {
            this.ws.send(serialized);
            return;
        }

        const fallbackToken = this.currentToken || getToken();
        if (fallbackToken) {
            const droppable = DROPPABLE_WHILE_WAITING.has(action);
            // A newer lobby action of the same kind replaces a waiting one (a second "Play" while offline): the old copy
            // would otherwise expire on reconnect and its report end the search the new one has just started.
            if (EXPIRING_WHILE_WAITING.has(action)) {
                this.pendingMessages = this.pendingMessages.filter((m) => m.action !== action);
            }
            this.pendingMessages.push({text: serialized, action, at: monotonicNow(), droppable});
            if (droppable && this.pendingMessages.filter((m) => m.droppable).length > MAX_PENDING_MESSAGES) {
                this.pendingMessages.splice(this.pendingMessages.findIndex((m) => m.droppable), 1);
                console.warn('Dropped the oldest chat line waiting for the connection: too many are waiting');
            }
            if (!this.rateLimitPause) this.connect(fallbackToken);
        } else {
            console.error('Cannot send a message: the user is not logged in');
        }
    }

    /** Close the connection for good (player logout): the message queue and the scheduled reconnect are dropped. */
    disconnect() {
        this.setLiveGame(false);
        this.currentToken = null;
        this.currentUser = null;
        this.failures = 0;
        this.rateLimitPause = false;
        this.acks = true;
        this.resetQuickWindows();
        this.pendingMessages = [];
        this.unanswered = [];
        this.refusedMoves = [];
        this.knownVersions.clear();
        this.resentOffers.clear();
        this.attempt += 1;  // cancels the ticket request if it is still in flight
        this.connecting = false;
        if (this.reconnectTimer) {
            clearTimeout(this.reconnectTimer);
            this.reconnectTimer = null;
        }
        this.closeSocket();
    }
}

/** The single instance per tab: used by the board and its hooks, the header and direct messages, Fischer chess. */
export const gameSocket = new GameWebSocketService();

/**
 * Runs an action that revokes every session (a password change, turning two-step sign-in on): the socket is closed first,
 * because the server closes it as "session revoked" before the answer with the new token arrives and that closing would
 * sign the player out. If the action fails nothing was revoked, so the socket comes back with the current token (review
 * of task 39.4: a mistyped code left the page without live moves and notifications until a reload).
 */
export async function withSessionsRevoked<T>(action: () => Promise<T>, currentToken: string | null): Promise<T> {
    gameSocket.disconnect();
    try {
        return await action();
    } catch (err) {
        if (currentToken) gameSocket.connect(currentToken);
        throw err;
    }
}

