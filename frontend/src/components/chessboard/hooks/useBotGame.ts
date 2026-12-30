// --- FILE: frontend/src/components/chessboard/hooks/useBotGame.ts ---
// Bot game. It runs on the client: the browser keeps the position and clocks, the bot's move is requested from the server (/bots/move or
// /bots/custom-move) with a retry on a temporary failure, the "thinking" pause follows the time the server sent. After
// the game ends it is saved in full (/bots/save-game), and the server determines the result. Special games are also here: the club
// ladder, a tournament game, a handicap, a Chess960 game (a Shredder-FEN start: the board's rules are the Fischer ones,
// chessboard/rules.ts, and the server reads the position the same way, task 48.35). Server requests: POST /bots/move (a historical bot, by its id), POST
// /bots/custom-move (a workshop opponent: the id of a saved one or the sliders themselves), POST /bots/draw-offer (a draw
// offer), POST /bots/save-game (saving; only for a signed-in player, a guest's game is not saved). The bot's remark
// arrives as a botComments.* catalog key; the server sends no text. Saving responds with the game id in the archive,
// a corrected result (if the server counts differently), and for the ladder and tournament, their result. A save carries its own
// save_id and is put aside first (services/pendingBotSave.ts); a save lost on the way or met by a busy server is repeated
// (SAVE_RETRY_DELAYS_MS), one that never got an answer is sent again when the board next opens - the server answers a
// repeat with the game already written (task 41.44); a refusal is said on the board (task 41.41: a tournament mate was
// refused and nothing was shown).

import {giverColor, oddsFen, oddsTimes} from '../odds';
import type {OddsChoice} from '../odds';
import {getBlindfold} from '../../../config/blindfold';
import {useCallback, useEffect, useRef, useState} from 'react';
import {newRules, rulesForFen, rulesFromServer} from '../rules';
import type {BoardRules, RulesMove} from '../rules';
import type {RatingChange} from '../gameEvents';
import {gameSocket} from '../../../services/gameSocket';
import {resolveMoveSound} from '../../../services/soundEngine';
import type {SoundEventType} from '../../../services/soundEngine';
import {apiResponse} from '../../../services/http';
import {HISTORICAL_BOTS} from '../../../config/champions';
import type {BotOpponentId, HistoricalBotId, HistoricalBotProfile} from '../../../config/champions';
import {archetypeKey, customBotProfile} from '../../../config/archetypes';
import type {CustomOpponent} from '../../../config/archetypes';
import {customStartFen, finishedPositionResult, otherColor, tryMove, turnColor, winFor} from '../boardUtils';
import {positionsSinceIrreversible} from '../seenPositions';
import {moveUci, uciMove} from '../../../services/uci';
import {controlFields} from '../../../config/timeControls';
import {botClockStarted, clocksAfterGap} from '../../../services/botGameSnapshot';
import {clearPendingSave, loadPendingSaves, newSaveId, rememberPendingSave} from '../../../services/pendingBotSave';
import type {BotGameSnapshot} from '../../../services/botGameSnapshot';
import type {GamePlayer, PendingPromotion} from '../types';
import {readApiError} from '../../../services/apiErrors';
import {hasMessage, t, uiMessage} from '../../../i18n';
import type {MessageKey} from '../../../i18n';
import {botGameOverStatus, messageParam, status} from '../status';
import type {GameStatus, StatusParam} from '../status';
import {getToken} from '../../../services/authToken';
import type {RematchStatus} from '../GameControlsPanel';
import type {ColorPref} from '../boardUtils';

// Pauses between retries of the bot move request; after the fourth attempt, every 8 s while the game is in progress.
const BOT_RETRY_DELAYS_MS = [1000, 2000, 4000, 8000];

/** 4xx, except 408/429, is a request error (position, bot): repeating the same request will not help. */
export function isPermanentBotError(status: number): boolean {
    return status >= 400 && status < 500 && status !== 408 && status !== 429;
}

/** Pause before retrying the bot move: the server's Retry-After (at most 10 s) or 1 -> 2 -> 4 -> 8 s. */
export function botRetryDelayMs(attempt: number, response: Response | null): number {
    const retryAfterS = Number(response?.headers.get('Retry-After'));
    if (retryAfterS > 0) return Math.min(retryAfterS, 10) * 1000;
    return BOT_RETRY_DELAYS_MS[Math.min(attempt, BOT_RETRY_DELAYS_MS.length - 1)];
}

/** The bot's "thinking" time when the server names none, and the shortest pause before its move, ms. */
const DEFAULT_BOT_THINK_MS = 600;
const MIN_BOT_MOVE_DELAY_MS = 80;

/**
 * How long the board still waits before it plays the bot's move (task 48.13, step 63): the thinking time the server
 * named (thinking_time_ms, DEFAULT_BOT_THINK_MS when absent) minus the time the request took, never below
 * MIN_BOT_MOVE_DELAY_MS - so a slow network does not make the bot answer slower, and a move never lands instantly.
 */
export function botMoveDelayMs(thinkingTimeMs: unknown, requestMs: number): number {
    const target = typeof thinkingTimeMs === 'number' ? thinkingTimeMs : DEFAULT_BOT_THINK_MS;
    return Math.max(MIN_BOT_MOVE_DELAY_MS, target - requestMs);
}

/** The bot's clock as a move request carries it (task 39.134): its base time and the increment, the time it has left. */
export type BotClockState = {base_ms: number; increment_ms: number; bot_ms: number};

/** A bot game's clock terms (task 39.134), fixed when it starts or resumes: each side's own starting time, ms (a time
 * handicap cuts the giver's), and the increment, ms. */
export type BotClockTerms = {startMs: {white: number; black: number}; incrementMs: number};

/**
 * The clock terms of a bot game (task 39.134): none under the handicap "hourglass clock", where the clocks pour into each
 * other and a person's pace on a plain clock does not apply - the bot then takes the short untimed pause.
 */
export function botClockTerms(oddsKind: string, startMs: {white: number; black: number}, incrementSeconds: number):
    BotClockTerms | null {
    if (oddsKind === 'hourglass') return null;
    return {startMs, incrementMs: Math.round(incrementSeconds * 1000)};
}

/**
 * The clock a bot move request carries (task 39.134), so the server can make the bot spend its time the way people do in
 * this time control (src/services/bots/think_time.py). The base is the bot's own starting time: a bot that gives a time
 * handicap plays its shorter clock as a whole game, not as a long one already run down.
 */
export function botClock(terms: BotClockTerms | null, botColor: 'white' | 'black', botMs: number): BotClockState | null {
    if (!terms) return null;
    return {base_ms: terms.startMs[botColor], increment_ms: terms.incrementMs, bot_ms: Math.max(0, Math.round(botMs))};
}

/**
 * The bot move request (step 63): a catalog bot by its id on /bots/move; a custom opponent on /bots/custom-move by its
 * saved personality, or else by its configuration. seen - the game's positions since its last irreversible move, so a
 * winning bot does not repeat one into a draw (task 41.45); clock - the bot's clock (botClock), when the game has one.
 */
export function botMoveRequest(botId: string, custom: CustomOpponent | null, fen: string, seen: string[],
                               clock: BotClockState | null = null): { path: string; body: Record<string, unknown> } {
    const timed = clock ? {clock} : {};
    if (!custom) return {path: '/bots/move', body: {bot_id: botId, fen, seen_positions: seen, ...timed}};
    return {
        path: '/bots/custom-move',
        body: custom.personalityId
            ? {fen, personality_id: custom.personalityId, seen_positions: seen, ...timed}
            : {fen, config: custom.config, seen_positions: seen, ...timed},
    };
}

/**
 * What the hook receives from Chessboard. The position, history, clocks, result and player cards belong to the component (useGameSocket
 * uses them too), so values and setters come in here, not own state.
 */
export interface UseBotGameOptions {
    game: BoardRules;
    myColor: 'white' | 'black';
    gameOverResult: string | null;
    whiteTimeMs: number;
    blackTimeMs: number;
    isSearching: boolean;
    setIsSearching: (v: boolean) => void;
    /**
     * Owned by the component, not by this hook: isTicking/isParticipant in useClock must know
     * about an active bot game before this hook gets called (useClock
     * is called earlier to hand resetLowTimeWarning/applyIncrement over to this one).
     */
    activeBot: BotOpponentId | null;
    setActiveBot: (id: BotOpponentId | null) => void;
    effectiveWhiteBaseMinutes: number;
    effectiveBlackBaseMinutes: number;
    effectiveIncSeconds: number;
    /** Handicap "hourglass clock": the clocks live in the component (useClock is called before this hook). */
    setHourglass?: (on: boolean) => void;
    currentUsername: string;
    currentUserRating: number;
    setGame: (g: BoardRules) => void;
    setHistory: (h: RulesMove[]) => void;
    setViewIndex: (i: number) => void;
    setSelectedSquare: (s: string | null) => void;
    setMyColor: (c: 'white' | 'black') => void;
    setIsManualFlip: (v: boolean) => void;
    setPendingPromotion: (p: PendingPromotion | null) => void;
    /** Clears the premove; used only at the start/end of a bot game. */
    clearPremove: () => void;
    setGameOverResult: (r: string | null) => void;
    setRatingInfo: (r: RatingChange | null) => void;
    setDrawOfferStatus: (s: GameStatus | null) => void;
    setRematchStatus: (s: RematchStatus) => void;
    setWhiteTimeMs: (ms: number) => void;
    setBlackTimeMs: (ms: number) => void;
    resetLowTimeWarning: () => void;
    applyIncrement: (moverColor: 'white' | 'black', incrementSeconds: number) => void;
    moveStartTime: React.MutableRefObject<number>;
    myColorRef: React.MutableRefObject<'white' | 'black'>;
    gameIdRef: React.MutableRefObject<number | null>;
    setGameId: (id: number | null) => void;
    setWhitePlayer: (p: GamePlayer) => void;
    setBlackPlayer: (p: GamePlayer) => void;
    playAudio: (type: SoundEventType) => void;
    playOutcomeSound: (result: string, playerColor?: 'white' | 'black') => void;
    updateSessionStats: (result: string) => void;
    /** Playing with the coach (11.3): the bot waits while the player's move is being checked or the player decides whether to switch. */
    holdBot?: boolean;
    /** Whether the player used the coach in this game: the game is saved as a training one. */
    isAssisted?: () => boolean;
    /** Start of a new bot game: reset the coach state. */
    onNewGame?: () => void;
}

/**
 * Result of a club ladder game: the ladder field of the /bots/save-game response (or forfeited of the /bots/ladder/start response).
 * counted=false means the game is not counted, reason is the reason code (LADDER_REASONS in src/services/ladder.py).
 */
export interface LadderOutcome {
    counted: boolean;
    reason: string | null;
    delta: number;
    rating: number;
    step: number;
    promoted: boolean;
    opponent: string;
}

export interface BotGameStartOptions {
    /** Club ladder game: no take-backs, the result changes the ladder rating. */
    ladder?: boolean;
    /** The ladder game's session id from its start (task 39.158): "Cancel" names the game with it. */
    ladderSessionId?: string | null;
    /** Tournament game (task 15.3): no take-backs, the result is recorded in the tournament. */
    tournamentGameId?: number;
    /** Handicap (task 21.1): material means the starting position, time means the sides' clocks, "hourglass clock". */
    odds?: OddsChoice;
}

/** Whether the player may play the other side (task 53.12): a bot game in progress, with no result yet, that does not
 * count - a ladder or tournament game keeps the colour its session or the tournament set, and its result counts. One
 * rule for the board's button and for the hook's own check. */
export function switchSidesAllowed(game: { bot: BotOpponentId | null; over: boolean; ladder: boolean; tournament: boolean }): boolean {
    return game.bot !== null && !game.over && !game.ladder && !game.tournament;
}

/** Ladder game result for the status line: counted gives the new rating and the change, otherwise the reason by the server code. */
export function ladderOutcomeMessage(outcome: LadderOutcome): GameStatus & { key: MessageKey } {
    if (!outcome.counted) {
        // The reason is a server code (ladder.reasons); an unknown one (a stale response) is shown as is.
        const reasonKey = `ladder.reasons.${outcome.reason ?? ''}`;
        const reason = hasMessage(reasonKey) ? messageParam(reasonKey) : (outcome.reason ?? '');
        return {key: 'ladder.notCounted', params: {reason}};
    }
    const delta = outcome.delta > 0 ? `+${outcome.delta}` : String(outcome.delta);
    return {key: outcome.promoted ? 'ladder.resultPromoted' : 'ladder.result', params: {rating: outcome.rating, delta}};
}

/** Bot remark for a move: a botComments catalog key and parameters; an unknown key gives no remark. */
export function botCommentMessage(comment: unknown): GameStatus | null {
    if (!comment || typeof comment !== 'object') return null;
    const {key, params} = comment as { key?: unknown; params?: unknown };
    const messageKey = `botComments.${String(key)}`;
    if (typeof key !== 'string' || !hasMessage(messageKey)) return null;
    const safeParams: Record<string, string | number> = {};
    if (params && typeof params === 'object') {
        for (const [name, value] of Object.entries(params as Record<string, unknown>)) {
            if (typeof value === 'string' || typeof value === 'number') safeParams[name] = value;
        }
    }
    return uiMessage(messageKey, safeParams);
}

export interface UseBotGameResult {
    selectedBotId: HistoricalBotId;
    setSelectedBotId: (id: HistoricalBotId) => void;
    /** Bot remark; null means the opponent's motto is shown. */
    botComment: GameStatus | null;
    isBotThinking: boolean;
    /** id of the saved game in the archive (the /bots/save-game response); null means the game is in progress or not saved. */
    savedBotGameId: number | null;
    /**
     * Starts a bot game: a historical bot by id or 'custom' (this is how startCustomBotGame calls it).
     * startFen starts the game from this position instead of the ordinary setup (a handicap is then not applied).
     */
    startHistoricalBotGame: (
        botId: BotOpponentId, colorPref?: ColorPref, startFen?: string | null,
        options?: BotGameStartOptions,
    ) => void;
    /** Game with a workshop opponent (a personality with sliders). */
    startCustomBotGame: (
        opponent: CustomOpponent, colorPref?: ColorPref, startFen?: string | null,
        options?: BotGameStartOptions,
    ) => void;
    /** A club ladder game is in progress (or was just played). */
    isLadderGame: boolean;
    /** A tournament game is in progress (or was just played). */
    isTournamentGame: boolean;
    /** Tournament that received the result of the last saved game (for the "To tournament" link). */
    savedTournamentId: number | null;
    /** Result of the last saved ladder game (to refresh the ladder panel). */
    ladderOutcome: LadderOutcome | null;
    /** Bot profile for the board and the panel: a historical one or one built in the workshop. */
    botProfileFor: (id: BotOpponentId) => HistoricalBotProfile;
    /** Bot name for the status line: translated at display time (for a workshop opponent, its own name). */
    botNameParam: (id: BotOpponentId) => StatusParam;
    /**
     * Ends a bot game, one sequence for every end - mate or draw on the board, a flag, the player's resignation, an
     * accepted draw (step 83): the result, its status line, the session score, the outcome sound, then the one save.
     */
    concludeBotGame: (
        botId: BotOpponentId,
        playerColor: 'white' | 'black',
        result: string,
        statusLine: GameStatus,
        completedGame: BoardRules,
        termination?: 'resignation' | 'timeout' | 'draw_agreement',
    ) => Promise<void>;
    /** Offer the bot a draw (task 21.4): the answer is based on the position evaluation and the bot's attitude to draws. */
    offerDrawToBot: () => Promise<void>;
    /**
     * Play the other side (task 53.12): a new game against the same bot from the current position with the other colour;
     * false - not allowed here (no bot game, a counted one, or the game is over).
     */
    switchSides: () => boolean;
    /** Full exit from a bot game (matchmaking/challenge/rematch/sandbox reset). */
    exitBotGame: () => void;
    /** Archetype of the current (or last) workshop opponent, if it is an unchanged archetype. */
    customArchetypeId: () => string | null;
    /** Resumes a game from a snapshot (after a page reload): position, clocks and flags as they were. */
    /** Puts the snapshot's game on the board; false when its PGN does not load (nothing started). */
    resumeBotGame: (snapshot: BotGameSnapshot) => boolean;
    /** Flags of the game in progress for a snapshot: ladder, tournament game number, workshop opponent. */
    botGameInfo: () => {
        ladder: boolean; ladderSessionId: string | null; tournamentGameId: number | null; custom: CustomOpponent | null;
    };
    /** Which bot game this is: changes whenever a bot game is entered or left (task 39.68). */
    botGameGeneration: () => number;
}

/**
 * Bot game, a historical bot or one built in the workshop: launch, requesting moves from /bots/move or
 * /bots/custom-move (with a retry on network failure, 5xx, 408 and 429), a loss on time,
 * a draw by offer, saving the finished game to the archive via /bots/save-game.
 */
/** Pauses before the repeats of a game save that did not reach the server or met a busy one (ms); then the player is told. */
export const SAVE_RETRY_DELAYS_MS = [2_000, 5_000, 15_000];

/** A save answer worth repeating: no answer yet from a server that is down or busy, a rate limit, an expired session. */
export function isRetriableSaveStatus(code: number): boolean {
    return code >= 500 || code === 401 || code === 408 || code === 429;
}

/** The server's last word on a save: taken, or refused for good - a lost request or a busy server is not one. */
export function isFinalSaveAnswer(response: Response | null): response is Response {
    return response !== null && (response.ok || !isRetriableSaveStatus(response.status));
}

/** One POST /bots/save-game with the session token as it is now (a refreshed one if the session was renewed meanwhile). */
function postGameSave(body: string, token: string): Promise<Response> {
    return apiResponse(`/bots/save-game`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'Authorization': `Bearer ${getToken() ?? token}`},
        body,
    });
}

/**
 * Sends a game save, repeating it after each of delays while the request is lost or meets a busy server (task 41.41);
 * returns the last answer (null - none arrived) and how many requests were made. Empty delays - one request.
 */
export async function sendGameSave(
    send: () => Promise<Response>, delays: readonly number[],
): Promise<{ response: Response | null; attempts: number }> {
    let response: Response | null = null;
    for (let attempt = 0; ; attempt++) {
        try {
            response = await send();
        } catch (err) {
            console.error('Failed to save the bot game:', err);
            response = null;
        }
        if ((response !== null && !isRetriableSaveStatus(response.status)) || attempt >= delays.length) {
            return {response, attempts: attempt + 1};
        }
        await new Promise((resolve) => window.setTimeout(resolve, delays[attempt]));
    }
}

export function useBotGame({
    game, myColor, gameOverResult, whiteTimeMs, blackTimeMs, isSearching, setIsSearching,
    activeBot, setActiveBot,
    effectiveWhiteBaseMinutes, effectiveBlackBaseMinutes, effectiveIncSeconds, setHourglass,
    currentUsername, currentUserRating,
    setGame, setHistory, setViewIndex, setSelectedSquare, setMyColor, setIsManualFlip, setPendingPromotion, clearPremove,
    setGameOverResult, setRatingInfo, setDrawOfferStatus, setRematchStatus,
    setWhiteTimeMs, setBlackTimeMs, resetLowTimeWarning, applyIncrement,
    moveStartTime, myColorRef, gameIdRef, setGameId, setWhitePlayer, setBlackPlayer,
    playAudio, playOutcomeSound, updateSessionStats, holdBot = false, isAssisted, onNewGame,
}: UseBotGameOptions): UseBotGameResult {
    const [selectedBotId, setSelectedBotId] = useState<HistoricalBotId>('philidor');
    const [botComment, setBotComment] = useState<GameStatus | null>(null);
    const [isBotThinking, setIsBotThinking] = useState<boolean>(false);
    const [savedBotGameId, setSavedBotGameId] = useState<number | null>(null);
    // The game has already been sent for saving: two places can notice the end of the game at once (a move and a flag).
    const botGameSavedRef = useRef<boolean>(false);
    // Bumped whenever a bot game is entered or left: a save answer of an earlier game is then dropped (task 41.41).
    const saveGenerationRef = useRef(0);
    // Workshop opponent of the current (or last) game is a ref, so that a move, saving and
    // a rematch read it without extra effect dependencies.
    const customOpponentRef = useRef<CustomOpponent | null>(null);
    // The clock terms of the current game (botClockTerms; set at its start and its resume): the bot move request reads
    // them here, so a change of the time picker cannot restart a request on its way (task 39.134).
    const clockTermsRef = useRef<BotClockTerms | null>(null);
    // The handicap of the current bot game, set at its start and at its resume from a snapshot: a switch of sides (task
    // 53.12) starts the new game with the same one.
    const startOddsRef = useRef<OddsChoice | null>(null);
    // The clocks as the last render saw them, for the bot move request (task 39.134): read when the request leaves, not a
    // dependency of the move effect - a ticking clock must not restart the request. Written on every render.
    const clocksRef = useRef({white: whiteTimeMs, black: blackTimeMs});
    clocksRef.current = {white: whiteTimeMs, black: blackTimeMs};
    // Flags of a counted game are both in a ref (saving reads them) and in state (Chessboard hides help by them).
    const ladderRef = useRef<boolean>(false);
    // The ladder game's session id (task 39.158): kept with the game and its snapshot, sent by "Cancel".
    const ladderSessionRef = useRef<string | null>(null);
    const [isLadderGame, setIsLadderGame] = useState<boolean>(false);
    const tournamentGameRef = useRef<number | null>(null);
    const [isTournamentGame, setIsTournamentGame] = useState<boolean>(false);
    const [savedTournamentId, setSavedTournamentId] = useState<number | null>(null);
    const [ladderOutcome, setLadderOutcome] = useState<LadderOutcome | null>(null);

    const botProfileFor = useCallback((id: BotOpponentId): HistoricalBotProfile => {
        if (id === 'custom') {
            return customBotProfile(customOpponentRef.current ?? {
                name: t('workshop.defaultName'), config: {} as CustomOpponent['config'],
            });
        }
        return HISTORICAL_BOTS[id];
    }, []);

    const botNameParam = useCallback((id: BotOpponentId): StatusParam => {
        if (id === 'custom') {
            const opponent = customOpponentRef.current;
            if (opponent?.archetypeId) return messageParam(`archetypes.${opponent.archetypeId}.name`);
            return opponent?.name || messageParam('workshop.defaultName');
        }
        return messageParam(`bots.profiles.${id}.shortName`);
    }, []);

    // Saves a finished game (POST /bots/save-game), once per game; only concludeBotGame calls it, so it is not part of
    // the hook's result (task 39.124). The server replays the moves and determines the result itself. A game without
    // moves is saved only if it counts (ladder, tournament).
    const saveBotGameToDatabase = useCallback(async (
        botId: BotOpponentId,
        playerColor: 'white' | 'black',
        result: string,
        completedGame: BoardRules,
        termination?: 'resignation' | 'timeout' | 'draw_agreement'
    ) => {
        if (botGameSavedRef.current) return;
        const token = getToken();
        if (!token) return;
        const verboseMoves = completedGame.history({verbose: true});
        // Without moves only a counted game is saved (ladder, tournament): resigning before the first move is also a result.
        if (verboseMoves.length === 0 && !ladderRef.current && !tournamentGameRef.current) return;
        botGameSavedRef.current = true;
        const movesUci = verboseMoves.map(moveUci);
        const saveId = newSaveId();
        const body = JSON.stringify({
            bot_id: botId, player_color: playerColor, result,
            ladder: ladderRef.current,
            // The ladder game this save is (task 39.237): the session its start returned. A stale tab's save of a game a
            // newer start already forfeited is refused instead of being counted against the newer game.
            ...(ladderRef.current && ladderSessionRef.current ? {ladder_session_id: ladderSessionRef.current} : {}),
            ...(tournamentGameRef.current ? {tournament_game_id: tournamentGameRef.current} : {}),
            assisted: Boolean(isAssisted?.()),
            // Blindfold play (task 19.5): the level and the peeks go to the archive.
            ...(getBlindfold().level > 0 ? {blindfold: getBlindfold().level, peeks: getBlindfold().peeks} : {}),
            // Workshop opponent: a saved one by id, an unsaved one by name.
            ...(botId === 'custom' && customOpponentRef.current
                ? (customOpponentRef.current.personalityId
                    ? {personality_id: customOpponentRef.current.personalityId}
                    // An unchanged archetype by key: in the archive its name will be in the player's language.
                    : {personality_name: customOpponentRef.current.archetypeId
                        ? archetypeKey(customOpponentRef.current.archetypeId)
                        : customOpponentRef.current.savedName ?? customOpponentRef.current.name})
                : {}),
            termination: termination ?? null, moves_uci: movesUci,
            // A game from a custom position: the server checks the moves from the same position.
            start_fen: customStartFen(completedGame),
            ...controlFields(effectiveWhiteBaseMinutes, effectiveIncSeconds),
            // The save's own id (task 41.44): a repeat of it gets the game already written, never a second one.
            save_id: saveId,
        });
        // Tasks 41.41 and 41.44: the save is put aside first and repeated while the request is lost or the server busy; a
        // refusal is said on the board, never swallowed - in a tournament or the ladder the save is the result itself. One
        // that never got an answer stays aside and is sent again when the board next opens.
        rememberPendingSave({username: currentUsername, saveId, body, tournamentGameId: tournamentGameRef.current});
        const generation = saveGenerationRef.current;
        const sent = await sendGameSave(() => postGameSave(body, token), SAVE_RETRY_DELAYS_MS);
        const response = sent.response;
        if (isFinalSaveAnswer(response)) clearPendingSave(saveId);    // taken or refused for good: nothing left to send
        // A new game began while this one was being saved: its answer must not touch the new game's state.
        if (generation !== saveGenerationRef.current) return;
        if (response === null || !response.ok) {
            const refusal = response !== null && !isRetriableSaveStatus(response.status) ? await readApiError(response) : null;
            setDrawOfferStatus(refusal
                ? status('status.gameNotSavedRefused', {reason: refusal})
                : status('status.gameNotSaved'));
            return;
        }
        const data = await response.json();
        if (data.game_id) setSavedBotGameId(data.game_id);
        // The server judged otherwise (for example, the flag fell while the opponent lacked material, a draw):
        // its result stays on screen.
        if (data.result && data.result !== result) {
            setGameOverResult(data.result);
            setDrawOfferStatus(status('status.fideResult', {result: data.result}));
        }
        if (data.tournament_id) {
            setSavedTournamentId(data.tournament_id);
            // A hint, analysis, take-back or coach during a tournament game is a loss (task A.2).
            const reasonKey = `tournaments.forfeitReasons.${data.tournament_forfeit ?? ''}`;
            setDrawOfferStatus(data.tournament_forfeit
                ? status('tournaments.forfeited', {
                    reason: hasMessage(reasonKey) ? messageParam(reasonKey as MessageKey) : String(data.tournament_forfeit),
                })
                : typeof data.rating_delta === 'number'
                    // All tournaments are rated (15.4): show the rating change.
                    ? status('tournaments.gameSavedRated', {
                        before: data.rating_before, after: data.rating_after,
                        delta: `${data.rating_delta >= 0 ? '+' : ''}${data.rating_delta}`,
                    })
                    : status('tournaments.gameSaved'));
        }
        if (data.ladder) {
            setLadderOutcome(data.ladder);
            setDrawOfferStatus(ladderOutcomeMessage(data.ladder));
        }
    }, [effectiveWhiteBaseMinutes, effectiveIncSeconds, setGameOverResult, setDrawOfferStatus, isAssisted, currentUsername]);

    const concludeBotGame = useCallback((
        botId: BotOpponentId,
        playerColor: 'white' | 'black',
        result: string,
        statusLine: GameStatus,
        completedGame: BoardRules,
        termination?: 'resignation' | 'timeout' | 'draw_agreement',
    ) => {
        setGameOverResult(result);
        setDrawOfferStatus(statusLine);
        updateSessionStats(result);
        playOutcomeSound(result, playerColor);
        return saveBotGameToDatabase(botId, playerColor, result, completedGame, termination);
    }, [setGameOverResult, setDrawOfferStatus, updateSessionStats, playOutcomeSound, saveBotGameToDatabase]);

    // A save put aside by an earlier visit (task 41.44): sent again once the player is known, with its own save_id - the
    // server answers a repeat with the game already written.
    const deliveringRef = useRef(false);
    useEffect(() => {
        if (!currentUsername || deliveringRef.current) return;
        const pending = loadPendingSaves(currentUsername);
        const token = getToken();
        if (pending.length === 0 || !token) return;
        deliveringRef.current = true;
        const generation = saveGenerationRef.current;
        void (async () => {
            for (const save of pending) {
                const {response} = await sendGameSave(() => postGameSave(save.body, token), SAVE_RETRY_DELAYS_MS);
                if (!isFinalSaveAnswer(response)) continue;     // still no server: it waits for the next visit
                clearPendingSave(save.saveId);
                // Said only while the board has no newer game of its own to report on.
                if (generation !== saveGenerationRef.current) continue;
                const refusal = response.ok ? null : await readApiError(response);
                setDrawOfferStatus(refusal
                    ? status('status.gameNotSavedRefused', {reason: refusal})
                    : status('status.pendingSaveDelivered'));
            }
            deliveringRef.current = false;
        })();
    }, [currentUsername, setDrawOfferStatus]);

    // Common start of a bot game, new or resumed from a snapshot: resets the board state and sets the position, clocks,
    // player colour and side labels. The ladder, tournament and handicap flags are set by the caller.
    const enterBotGame = useCallback((
        botId: BotOpponentId, chosenColor: 'white' | 'black', freshGame: BoardRules, whiteStartMs: number, blackStartMs: number,
    ) => {
        const botInfo = botProfileFor(botId);

        botGameSavedRef.current = false;
        saveGenerationRef.current += 1;
        onNewGame?.();
        resetLowTimeWarning();
        setSavedBotGameId(null);
        gameIdRef.current = null;
        setGameId(null);
        if (botId !== 'custom') setSelectedBotId(botId);
        setActiveBot(botId);
        myColorRef.current = chosenColor;
        setMyColor(chosenColor);
        setIsManualFlip(false);
        setGame(freshGame);
        setHistory(freshGame.history({verbose: true}));
        setViewIndex(-1);
        setSelectedSquare(null);
        setPendingPromotion(null);
        clearPremove();
        setGameOverResult(null);
        setRatingInfo(null);
        setDrawOfferStatus(null);
        setRematchStatus('none');
        setWhiteTimeMs(whiteStartMs);
        setBlackTimeMs(blackStartMs);
        moveStartTime.current = performance.now();

        if (chosenColor === 'white') {
            setWhitePlayer({username: currentUsername, rating: String(currentUserRating)});
            setBlackPlayer({username: botInfo.playerLabel, rating: String(botInfo.rating)});
        } else {
            setWhitePlayer({username: botInfo.playerLabel, rating: String(botInfo.rating)});
            setBlackPlayer({username: currentUsername, rating: String(currentUserRating)});
        }

        setBotComment(null);
    }, [
        resetLowTimeWarning, gameIdRef, setGameId, setActiveBot, myColorRef, setMyColor, setIsManualFlip, setGame,
        setHistory, setViewIndex, setSelectedSquare, setPendingPromotion, clearPremove, setGameOverResult,
        setRatingInfo, setDrawOfferStatus, setRematchStatus, setWhiteTimeMs, setBlackTimeMs, moveStartTime,
        currentUsername, currentUserRating, setWhitePlayer, setBlackPlayer, botProfileFor, onNewGame,
    ]);

    const startHistoricalBotGame = useCallback((
        botId: BotOpponentId,
        colorPref: ColorPref = 'random',
        startFen: string | null = null,
        options: BotGameStartOptions = {},
    ) => {
        ladderRef.current = Boolean(options.ladder);
        ladderSessionRef.current = options.ladder ? options.ladderSessionId ?? null : null;
        setIsLadderGame(Boolean(options.ladder));
        tournamentGameRef.current = options.tournamentGameId ?? null;
        setIsTournamentGame(Boolean(options.tournamentGameId));
        setSavedTournamentId(null);
        if (isSearching) {
            setIsSearching(false);
            gameSocket.send('leave_queue', {});
        }

        const chosenColor: 'white' | 'black' =
            colorPref === 'random'
                ? (Math.random() < 0.5 ? 'white' : 'black')
                : colorPref;

        // Handicap: material sets the starting position (unless the game started from a custom position), time
        // reduces the giver's clock, "hourglass clock" turns on a special clock mode in useClock.
        const odds = options.odds && options.odds.kind !== 'none' ? options.odds : null;
        startOddsRef.current = odds;
        const giver = odds ? giverColor(odds.giver, chosenColor) : 'white';
        const oddsStart = odds && !startFen ? oddsFen(odds.kind, giver) : null;
        const times = oddsTimes(odds?.kind ?? 'none', giver,
            Math.round(effectiveWhiteBaseMinutes * 60 * 1000), Math.round(effectiveBlackBaseMinutes * 60 * 1000));
        const whiteStartMs = times.white;
        const blackStartMs = times.black;
        setHourglass?.(odds?.kind === 'hourglass');
        clockTermsRef.current = botClockTerms(odds?.kind ?? 'none', times, effectiveIncSeconds);
        const firstFen = startFen ?? oddsStart;
        const freshGame = firstFen ? rulesForFen(firstFen) : newRules(false);
        enterBotGame(botId, chosenColor, freshGame, whiteStartMs, blackStartMs);
        playAudio('start');
    }, [
        isSearching, setIsSearching, effectiveWhiteBaseMinutes, effectiveBlackBaseMinutes, effectiveIncSeconds,
        enterBotGame, playAudio, setHourglass,
    ]);

    // Resuming a game from a snapshot (services/botGameSnapshot.ts): the same entry into a game, but the position, clocks and flags
    // of the ladder and tournament come from the snapshot; the server is not notified of the start (for it the game is already running). No start sound.
    const resumeBotGame = useCallback((snapshot: BotGameSnapshot): boolean => {
        // The PGN of the snapshot: a Fischer game is known by its Variant header (rules.ts, task 48.35).
        const restored = snapshot.pgn ? rulesFromServer({pgn: snapshot.pgn}) : newRules(false);
        if (!restored) return false;   // a damaged snapshot: the board stays free
        ladderRef.current = snapshot.ladder;
        ladderSessionRef.current = snapshot.ladder ? snapshot.ladderSessionId ?? null : null;
        setIsLadderGame(snapshot.ladder);
        tournamentGameRef.current = snapshot.tournamentGameId;
        setIsTournamentGame(Boolean(snapshot.tournamentGameId));
        setSavedTournamentId(null);
        customOpponentRef.current = snapshot.botId === 'custom' ? snapshot.custom : null;
        setHourglass?.(snapshot.odds?.kind === 'hourglass');
        const odds = snapshot.odds as OddsChoice | null;
        startOddsRef.current = odds && odds.kind !== 'none' ? odds : null;
        const baseMs = Math.round(snapshot.baseMinutes * 60_000);
        clockTermsRef.current = botClockTerms(odds?.kind ?? 'none',
            oddsTimes(odds?.kind ?? 'none', giverColor(odds?.giver ?? 'me', snapshot.color), baseMs, baseMs),
            snapshot.incrementSeconds);
        // On pause the clocks do not run down, nor before the player's own first move: the clock had not started, so the
        // time the page was closed is not charged either (task 44.7). The bot's clock never pays it (task 41.43).
        const started = botClockStarted(restored.history({verbose: true}), snapshot.color);
        const clocks = clocksAfterGap({...snapshot, paused: snapshot.paused || !started}, restored.turn() === 'w');
        enterBotGame(snapshot.botId as BotOpponentId, snapshot.color, restored, clocks.white, clocks.black);
        return true;
    }, [enterBotGame, setHourglass]);

    const startCustomBotGame = useCallback((
        opponent: CustomOpponent,
        colorPref: ColorPref = 'random',
        startFen: string | null = null,
        options: BotGameStartOptions = {},
    ) => {
        customOpponentRef.current = opponent;
        startHistoricalBotGame('custom', colorPref, startFen, options);
    }, [startHistoricalBotGame]);

    // Bot move: when it is the bot's turn, requests /bots/move (or /bots/custom-move), waits out the "thinking"
    // time from the response (thinking_time_ms minus the request time, not less than 80 ms) and applies the move. A change of
    // position, the end of the game or a coach pause (holdBot) cancels the request and the deferred move.
    useEffect(() => {
        if (!activeBot || gameOverResult || game.isGameOver() || holdBot) return;

        const currentTurnColor = turnColor(game);
        if (currentTurnColor === myColor) return;

        let isCancelled = false;
        let delayTimer: ReturnType<typeof setTimeout> | null = null;
        setIsBotThinking(true);
        const botName = botNameParam(activeBot);
        // The request's own time comes off the bot's pause; measured on the monotonic clock, as the game clocks are -
        // a wall clock set back during the request used to stretch the pause by as much (task 39.148).
        const requestStartedAt = performance.now();
        const custom = activeBot === 'custom' ? customOpponentRef.current : null;
        const botColor = otherColor(myColor);
        const clock = botClock(clockTermsRef.current, botColor, clocksRef.current[botColor]);
        const request = botMoveRequest(activeBot, custom, game.fen(), positionsSinceIrreversible(game), clock);

        (async () => {
            try {
                // apiResponse adds the token: with it the request limit is counted per user, not per shared IP.
                // Temporary failures (network, server restart (deploy), 5xx, 429 (limit), 503 (engine
                // pool busy)) are retried while the game is in progress. Before, after a network error or a 500
                // the bot silently stopped moving and lost on time.
                let response: Response | null = null;
                for (let attempt = 0; !isCancelled; attempt++) {
                    try {
                        response = await apiResponse(request.path, {
                            method: 'POST',
                            body: JSON.stringify(request.body),
                        });
                    } catch {
                        response = null;
                    }
                    if (response?.ok) break;
                    if (response && isPermanentBotError(response.status)) break;

                    if (attempt === 1 && !isCancelled) {
                        setBotComment(status('bots.noConnection'));
                    }
                    await new Promise((resolve) => setTimeout(resolve, botRetryDelayMs(attempt, response)));
                }
                if (isCancelled || !response) return;

                if (!response.ok) {
                    // A permanent error (invalid position, unknown bot): a retry will not help.
                    const detail = await readApiError(response);
                    setBotComment(status('bots.moveFailed', {
                        detail: detail ?? messageParam('bots.moveFailedStatus', {status: response.status}),
                    }));
                    setIsBotThinking(false);
                    return;
                }
                const data = await response.json();
                if (isCancelled) return;

                const remainingDelay = botMoveDelayMs(data.thinking_time_ms, performance.now() - requestStartedAt);

                delayTimer = setTimeout(() => {
                    if (isCancelled) return;

                    // A move the shown position does not allow (the server answered for another position) is not
                    // played: the board keeps its position and the mark below is cleared (48.13 step 94).
                    const played = tryMove(game, uciMove(data.uci, 'q'));
                    if (!played) console.error('The bot move does not fit the board:', data.uci);

                    if (played) {
                        const {next: nextGame, move: moveObj} = played;
                        const newHistory = nextGame.history({verbose: true});
                        const botColor: 'white' | 'black' = otherColor(myColor);

                        applyIncrement(botColor, effectiveIncSeconds);
                        setGame(nextGame);
                        setHistory(newHistory);
                        setViewIndex(-1);
                        setBotComment(botCommentMessage(data.comment));
                        moveStartTime.current = performance.now();

                        // On the final move only the outcome (win/loss/draw) is played:
                        // the sound of the move itself ("check" etc.) would be a redundant duplicate before it.
                        if (!nextGame.isGameOver()) {
                            playAudio(resolveMoveSound(moveObj.san));
                        }

                        if (nextGame.isGameOver()) {
                            const result = finishedPositionResult(nextGame);
                            clearPremove();
                            concludeBotGame(activeBot, myColor, result,
                                botGameOverStatus(botName, result, Boolean(getToken())), nextGame);
                        }
                    }
                    setIsBotThinking(false);
                }, remainingDelay);
            } catch (err) {
                console.error('Failed to get the bot move:', err);
                if (!isCancelled) {
                    setIsBotThinking(false);
                }
            }
        })();

        return () => {
            isCancelled = true;
            if (delayTimer) clearTimeout(delayTimer);
            // A cancelled request has no answer to clear the mark (task 45.19, E-8): a pause, a take-back or a resignation
            // during the bot's turn left "thinking" on and the buttons disabled. The next bot turn sets it again.
            setIsBotThinking(false);
        };
    }, [activeBot, game, myColor, gameOverResult, holdBot, playAudio, concludeBotGame, applyIncrement, effectiveIncSeconds, setGame, setHistory, setViewIndex, clearPremove, moveStartTime, botNameParam]);

    // Loss on time in a bot game: time ran out for either side (the bot's clock runs too while it is "thinking").
    // The result here is preliminary; the final one is returned by the server on saving.
    useEffect(() => {
        if (!activeBot || gameOverResult) return;

        if (whiteTimeMs <= 0 || blackTimeMs <= 0) {
            const flagWinner = winFor(whiteTimeMs <= 0 ? 'black' : 'white');
            const botName = botNameParam(activeBot);
            clearPremove();
            setPendingPromotion(null);
            concludeBotGame(activeBot, myColor, flagWinner,
                status('status.botFlagFell', {bot: botName, result: flagWinner}), game, 'timeout');
        }
    }, [whiteTimeMs, blackTimeMs, activeBot, gameOverResult, myColor, game, concludeBotGame, clearPremove, setPendingPromotion, botNameParam]);

    const exitBotGame = useCallback(() => {
        startOddsRef.current = null;
        ladderRef.current = false;
        ladderSessionRef.current = null;
        setIsLadderGame(false);
        tournamentGameRef.current = null;
        setIsTournamentGame(false);
        setActiveBot(null);
        setBotComment(null);
        setIsBotThinking(false);
        setSavedBotGameId(null);
        botGameSavedRef.current = false;
        saveGenerationRef.current += 1;
    }, [setActiveBot]);

    const customArchetypeId = useCallback(() => customOpponentRef.current?.archetypeId ?? null, []);
    const botGameInfo = useCallback(() => ({
        ladder: ladderRef.current, ladderSessionId: ladderSessionRef.current, tournamentGameId: tournamentGameRef.current,
        custom: customOpponentRef.current,
    }), []);

    // The game as the last render saw it, for offerDrawToBot after its request (task 39.74): its closure holds the values
    // from before the request, and meanwhile a flag may fall or the bot's move land. Written on every render.
    const liveGameRef = useRef({game, gameOverResult});
    liveGameRef.current = {game, gameOverResult};

    // Playing the other side (task 53.12, mini-spec in pull request #1583): the game so far ends without a result - it is
    // not saved, as an unfinished game is not - and a new game starts against the same bot (a custom one stays in
    // customOpponentRef) from the current position with the other colour. It is a game from a position, saved as one, so
    // the bot's memory and the rival's error log skip it on the server, and every move of a colour in it has one owner.
    // The game's handicap goes on (a material one is already on the board), also after a resume from a snapshot. The
    // clocks start full, of the control the picker shows - the game's own: the picker cannot change while a game runs
    // (the new-game window is closed to it), and a resume applies the snapshot's control to it. Entering the new game
    // bumps the save generation, so nothing of the old game - a bot reply, a draw answer, a save - acts on it. Never in a
    // counted game (ladder, tournament: their session keeps the colour) or after the end (switchSidesAllowed).
    const switchSides = useCallback((): boolean => {
        const {game: current, gameOverResult: over} = liveGameRef.current;
        if (!switchSidesAllowed({bot: activeBot, over: Boolean(over) || current.isGameOver(), ladder: ladderRef.current,
            tournament: Boolean(tournamentGameRef.current)})) return false;
        startHistoricalBotGame(activeBot, otherColor(myColorRef.current), current.fen(),
            {odds: startOddsRef.current ?? undefined});
        return true;
    }, [activeBot, myColorRef, startHistoricalBotGame]);

    const offerDrawToBot = useCallback(async () => {
        if (!activeBot || gameOverResult) return;
        // In the ladder and tournament the server does not remember the bot's agreement: a draw there is on the board only.
        if (ladderRef.current || tournamentGameRef.current) {
            setDrawOfferStatus(status('status.botDrawNotHere'));
            return;
        }
        const custom = activeBot === 'custom' ? customOpponentRef.current : null;
        const myColorNow = myColorRef.current;
        const body = {
            fen: game.fen(), bot_id: activeBot, bot_color: otherColor(myColorNow),
            ...(custom ? (custom.personalityId ? {personality_id: custom.personalityId} : {config: custom.config}) : {}),
        };
        setDrawOfferStatus(status('status.drawOfferSent'));
        // The answer acts only on the game it was asked about, still in progress (task 39.74): a flag or the bot's mate
        // while the request ran keeps the real result - no draw over it, no second count in the session, no second save.
        const generation = saveGenerationRef.current;
        const sameGameRunning = () => generation === saveGenerationRef.current && !liveGameRef.current.gameOverResult;
        try {
            const res = await apiResponse(`/bots/draw-offer`, {
                method: 'POST',
                body: JSON.stringify(body),
            });
            if (!sameGameRunning()) return;
            if (!res.ok) {
                setDrawOfferStatus(status('status.botDrawFailed'));
                return;
            }
            const data = await res.json() as { accepted: boolean; comment: unknown };
            if (!sameGameRunning()) return;
            setBotComment(botCommentMessage(data.comment));
            if (!data.accepted) {
                setDrawOfferStatus(status('status.botDrawDeclined', {bot: botNameParam(activeBot)}));
                return;
            }
            await concludeBotGame(activeBot, myColorNow, '1/2-1/2',
                status('status.botDrawAccepted', {bot: botNameParam(activeBot)}), liveGameRef.current.game, 'draw_agreement');
        } catch {
            if (sameGameRunning()) setDrawOfferStatus(status('status.botDrawFailed'));
        }
    }, [activeBot, gameOverResult, game, setDrawOfferStatus, concludeBotGame, botNameParam, myColorRef]);

    // Which bot game this is: changes whenever a bot game is entered or left (saveGenerationRef). A handler that waits on the
    // player compares it before and after, so two games against the same bot are told apart (task 39.68).
    const botGameGeneration = useCallback(() => saveGenerationRef.current, []);

    return {
        selectedBotId, setSelectedBotId, botComment, isBotThinking, savedBotGameId,
        startHistoricalBotGame, startCustomBotGame, botProfileFor, botNameParam, concludeBotGame, exitBotGame,
        isLadderGame, ladderOutcome, customArchetypeId, isTournamentGame, savedTournamentId, offerDrawToBot,
        switchSides, resumeBotGame, botGameInfo, botGameGeneration,
    };
}
