// --- FILE: frontend/src/components/chessboard/__tests__/gameSnapshot.test.ts ---
// The pure rules of reading a server game snapshot (task 48.13): the version step, the clocks and their fallbacks, the
// player bars, a draw offer still in force and the status a move or a reconnect snapshot leaves (task 39.188).

import {describe, expect, it, vi} from 'vitest';
import {
    FALLBACK_BASE_TIME_MS, activePollStep, clockSyncClocks, eventClocks, moveSoundSan, drawStatusAfterMove, drawStatusAfterSnapshot, eventPlayer, ownDrawOffer, incomingDrawOffer, matchSnapshotStep, snapshotArena, snapshotClocks, snapshotPlayers,
    missedGameResult, pollDue, versionStep,
} from '../gameSnapshot';
import {status} from '../status';

describe('versionStep', () => {
    it('applies only a newer version; a snapshot without one always applies', () => {
        expect(versionStep({state_version: 8}, 7)).toEqual({apply: true, version: 8});
        expect(versionStep({state_version: '8'}, 7)).toEqual({apply: true, version: 8});
        expect(versionStep({state_version: 7}, 7)).toEqual({apply: false, version: 7});   // a repeat
        expect(versionStep({state_version: 5}, 7)).toEqual({apply: false, version: 7});   // a late event
        expect(versionStep({}, 7)).toEqual({apply: true, version: 7});
    });

    it('keeps the old edge cases (review of 48.13 step 2): null is version 0, a non-number applies', () => {
        expect(versionStep({state_version: null as unknown as number}, 0)).toEqual({apply: false, version: 0});
        expect(versionStep({state_version: 0}, 0)).toEqual({apply: false, version: 0});
        expect(versionStep({state_version: 'abc'}, 3).apply).toBe(true);
    });
});

describe('snapshotClocks', () => {
    it('takes each side from the snapshot, else the base time, else three minutes', () => {
        expect(snapshotClocks({white_time_ms: 1000, black_time_ms: '2000', base_time_ms: 60000})).toEqual({white: 1000, black: 2000});
        expect(snapshotClocks({white_time_ms: 0, base_time_ms: 60000})).toEqual({white: 0, black: 60000});
        expect(snapshotClocks({})).toEqual({white: FALLBACK_BASE_TIME_MS, black: FALLBACK_BASE_TIME_MS});
        expect(snapshotClocks({base_time_ms: 0})).toEqual({white: FALLBACK_BASE_TIME_MS, black: FALLBACK_BASE_TIME_MS});
        expect(snapshotClocks({white_time_ms: null as unknown as number, base_time_ms: 60000})).toEqual({white: 0, black: 60000});
    });
});

describe('activePollStep (48.13 step 61)', () => {
    const none = () => false;

    it('a server game other than the shown one goes on the board', () => {
        expect(activePollStep({active: true, game_id: 9, state_version: 1}, null, 0, false, none)).toBe('newGame');
        expect(activePollStep({active: true, game_id: '9'}, 5, 3, true, none)).toBe('newGame');
    });

    it('the shown game: newer - catch up; same and running - correct the clocks unless an own move is on its way', () => {
        expect(activePollStep({active: true, game_id: 5, state_version: 4}, 5, 3, false, none)).toBe('catchUp');
        expect(activePollStep({active: true, game_id: 5, state_version: 3}, 5, 3, false, none)).toBe('reconcileClocks');
        const unanswered = vi.fn((id: number) => id === 5);
        expect(activePollStep({active: true, game_id: 5, state_version: 3}, 5, 3, false, unanswered)).toBe('inSync');
        expect(unanswered).toHaveBeenCalledWith(5);
        expect(activePollStep({active: true, game_id: 5, state_version: 3}, 5, 3, true, none)).toBe('inSync');
        expect(activePollStep({active: true, game_id: 5, state_version: 2}, 5, 3, false, none)).toBe('inSync');
        expect(activePollStep({active: true, game_id: 5}, 5, 0, false, none)).toBe('reconcileClocks');
    });

    it('asks about an unanswered move only for the same version of a running game; reads a string version', () => {
        const unanswered = vi.fn(() => false);
        activePollStep({active: true, game_id: 9}, 5, 3, false, unanswered);
        activePollStep({active: true, game_id: 5, state_version: 4}, 5, 3, false, unanswered);
        activePollStep({active: true, game_id: 5, state_version: 3}, 5, 3, true, unanswered);
        expect(unanswered).not.toHaveBeenCalled();
        expect(activePollStep({active: true, game_id: 5, state_version: '4'}, 5, 3, false, unanswered)).toBe('catchUp');
        expect(activePollStep({active: true, game_id: 5, state_version: 'x'}, 5, 0, false, unanswered)).toBe('inSync');
    });

    it('no active game: missing while one runs on screen, otherwise nothing', () => {
        expect(activePollStep({active: false, game_id: 5}, 5, 3, false, none)).toBe('missing');
        expect(activePollStep(null, 5, 3, false, none)).toBe('missing');
        expect(activePollStep({active: true}, 5, 3, false, none)).toBe('missing');
        expect(activePollStep(null, 5, 3, true, none)).toBe('noGame');
        expect(activePollStep(null, null, 0, false, none)).toBe('noGame');
    });
});

describe('matchSnapshotStep (48.13 step 58)', () => {
    const none = () => false;

    it('ignores a snapshot without a game, and applies a Fischer Random game like any other (48.35)', () => {
        expect(matchSnapshotStep({}, null, 0, none)).toEqual({kind: 'ignore'});
        expect(matchSnapshotStep({game_id: 0}, null, 0, none)).toEqual({kind: 'ignore'});
        const fischer: Parameters<typeof matchSnapshotStep>[0] & {variant: string} = {game_id: 3, variant: 'chess960'};
        expect(matchSnapshotStep(fischer, null, 0, none))
            .toEqual({kind: 'apply', gameId: 3, version: 0, isNewMatch: true, keepBoard: false});
    });

    it('a new game applies fresh whatever its version, without asking about an unanswered move', () => {
        const unanswered = vi.fn(() => true);
        expect(matchSnapshotStep({game_id: '7', state_version: 2}, 5, 9, unanswered))
            .toEqual({kind: 'apply', gameId: 7, version: 2, isNewMatch: true, keepBoard: false});
        expect(unanswered).not.toHaveBeenCalled();
    });

    it('the shown game: an older snapshot is ignored, a newer one applies, one without a version counts as 0', () => {
        expect(matchSnapshotStep({game_id: 5, state_version: 3}, 5, 4, none)).toEqual({kind: 'ignore'});
        expect(matchSnapshotStep({game_id: 5, state_version: 6}, 5, 4, none))
            .toEqual({kind: 'apply', gameId: 5, version: 6, isNewMatch: false, keepBoard: false});
        expect(matchSnapshotStep({game_id: 5}, 5, 4, none))
            .toEqual({kind: 'apply', gameId: 5, version: 0, isNewMatch: false, keepBoard: false});
    });

    it('reads a version sent as a string, and a null version as 0', () => {
        expect(matchSnapshotStep({game_id: 5, state_version: '6'}, 5, 4, () => false))
            .toEqual({kind: 'apply', gameId: 5, version: 6, isNewMatch: false, keepBoard: false});
        expect(matchSnapshotStep({game_id: 5, state_version: null as unknown as undefined}, 5, 4, () => false))
            .toEqual({kind: 'ignore'});
    });

    it('the same version keeps the board only while the own move from it is unanswered', () => {
        const unanswered = vi.fn((id: number) => id === 5);
        expect(matchSnapshotStep({game_id: 5, state_version: 4}, 5, 4, unanswered))
            .toEqual({kind: 'apply', gameId: 5, version: 4, isNewMatch: false, keepBoard: true});
        expect(unanswered).toHaveBeenCalledWith(5);
        expect(matchSnapshotStep({game_id: 5, state_version: 4}, 5, 4, none)).toMatchObject({kind: 'apply', keepBoard: false});
    });
});

describe('eventPlayer (48.13 step 50)', () => {
    it('reads one side of an event, with an empty name and the fallback rating when missing', () => {
        expect(eventPlayer('black', {black_username: 'bo', black_rating: 1610, black_bot: true, black_podium: 1}))
            .toEqual({username: 'bo', rating: '1610', sponsor: false, podium: 1, bot: true});
        expect(eventPlayer('white', {})).toEqual({username: '', rating: '1200', sponsor: false, podium: null, bot: false});
        expect(eventPlayer('white', {white_username: 'new', white_provisional: true}).provisional).toBe(true);
    });
});

describe('snapshotPlayers', () => {
    it('builds the bars the snapshot names and leaves the others', () => {
        expect(snapshotPlayers({white_username: 'ann', white_rating: 1510, white_sponsor: true, white_podium: 2}))
            .toEqual({white: {username: 'ann', rating: '1510', sponsor: true, podium: 2, bot: false}, black: null});
        expect(snapshotPlayers({black_username: 'house', black_bot: true}).black)
            .toEqual({username: 'house', rating: '1200', sponsor: false, podium: null, bot: true});
        expect(snapshotPlayers({white_username: '', black_username: 'bo', black_rating: 0}))
            .toEqual({white: null, black: {username: 'bo', rating: '1200', sponsor: false, podium: null, bot: false}});
        // Task 46.6: a provisional rating is marked, so the bar can show "?".
        expect(snapshotPlayers({white_username: 'new', white_rating: 1200, white_provisional: true}).white?.provisional).toBe(true);
    });
});

describe('incomingDrawOffer', () => {
    it('is the opponent\'s offer only', () => {
        expect(incomingDrawOffer({draw_offer_from: 2, opponent_id: '2'})).toBe(true);
        expect(incomingDrawOffer({draw_offer_from: 1, opponent_id: 2})).toBe(false);   // one's own offer
        expect(incomingDrawOffer({draw_offer_from: null, opponent_id: 2})).toBe(false);
        expect(incomingDrawOffer({opponent_id: 2})).toBe(false);
        expect(incomingDrawOffer({draw_offer_from: 2})).toBe(false);                     // no opponent named
    });
});

describe('drawStatusAfterSnapshot (task 39.188)', () => {
    const sent = status('status.drawOfferSent');
    const offered = status('status.drawOffered');
    const other = status('status.botAborted');
    const OPPONENT = 22;

    it("tells this player's own standing offer from the opponent's", () => {
        expect(ownDrawOffer({opponent_id: OPPONENT, draw_offer_from: 11})).toBe(true);
        expect(ownDrawOffer({opponent_id: OPPONENT, draw_offer_from: OPPONENT})).toBe(false);
        expect(ownDrawOffer({opponent_id: OPPONENT, draw_offer_from: null})).toBe(false);
    });

    it('S4: an offer the snapshot does not show and the socket no longer carries is not shown as sent', () => {
        expect(drawStatusAfterSnapshot(sent, {opponent_id: OPPONENT, draw_offer_from: null}, false)).toBeNull();
    });

    it('an offer the snapshot shows standing, or one still on its way, stays shown as sent', () => {
        expect(drawStatusAfterSnapshot(sent, {opponent_id: OPPONENT, draw_offer_from: 11}, false)).toBe(sent);
        expect(drawStatusAfterSnapshot(sent, {opponent_id: OPPONENT, draw_offer_from: null}, true)).toBe(sent);
    });

    it("S3: the opponent's offer line goes; any other line stays", () => {
        expect(drawStatusAfterSnapshot(offered, {opponent_id: OPPONENT, draw_offer_from: null}, false)).toBeNull();
        expect(drawStatusAfterSnapshot(other, {opponent_id: OPPONENT, draw_offer_from: null}, false)).toBe(other);
        expect(drawStatusAfterSnapshot(null, {opponent_id: OPPONENT, draw_offer_from: null}, false)).toBeNull();
    });
});

describe('drawStatusAfterMove', () => {
    const offered = status('status.drawOffered');
    const sent = status('status.drawOfferSent');
    const other = status('status.gameStartedWhite');
    it('a move answers the offer made to the mover; the offerer\'s own move keeps it', () => {
        expect(drawStatusAfterMove(offered, true)).toBeNull();
        expect(drawStatusAfterMove(offered, false)).toBe(offered);
        expect(drawStatusAfterMove(sent, false)).toBeNull();
        expect(drawStatusAfterMove(sent, true)).toBe(sent);
        expect(drawStatusAfterMove(other, true)).toBe(other);
        expect(drawStatusAfterMove(null, false)).toBeNull();
    });
});

describe('snapshotArena', () => {
    it('names the arena of a snapshot that carries one, as a number', () => {
        expect(snapshotArena({arena_id: 12}, null, true)).toBe(12);
        expect(snapshotArena({arena_id: '12'}, 4, false)).toBe(12);
    });

    it('a new game without arena_id is no arena game; the same game polled over HTTP keeps its arena', () => {
        expect(snapshotArena({}, 12, true)).toBeNull();
        expect(snapshotArena({}, 12, false)).toBe(12);
        expect(snapshotArena({arena_id: null}, 12, false)).toBe(12);
    });

    it('a broken id is not an arena', () => {
        expect(snapshotArena({arena_id: 'x'}, null, true)).toBeNull();
        expect(snapshotArena({arena_id: 0}, null, true)).toBeNull();
    });
});

describe('missedGameResult (48.13 step 78)', () => {
    it('waits while the game is not recorded as over', () => {
        expect(missedGameResult({status: 'IN_PROGRESS', result: '1-0'})).toBeNull();
        expect(missedGameResult({})).toBeNull();
    });

    it("takes the written result of a finished game, '*' when none, and '*' for an aborted one", () => {
        expect(missedGameResult({status: 'COMPLETED', result: '0-1'})).toBe('0-1');
        expect(missedGameResult({status: 'COMPLETED', result: null})).toBe('*');
        expect(missedGameResult({status: 'COMPLETED', result: ''})).toBe('*');
        expect(missedGameResult({status: 'ABORTED', result: '1-0'})).toBe('*');
    });
});

describe('pollDue (48.13 step 78)', () => {
    const IDLE = 6000;

    it('asks for everything on the first tick (never asked before)', () => {
        expect(pollDue(0, false, false, Number.NEGATIVE_INFINITY, Number.NEGATIVE_INFINITY, IDLE))
            .toEqual({activeDue: true, lobbyDue: true});
    });

    it('when idle, asks again only once the idle period has passed', () => {
        expect(pollDue(10_000 + IDLE - 1, false, false, 10_000, 10_000, IDLE)).toEqual({activeDue: false, lobbyDue: false});
        expect(pollDue(10_000 + IDLE, false, false, 10_000, 10_000, IDLE)).toEqual({activeDue: true, lobbyDue: true});
    });

    it('asks for the own game on every tick of a live game, and for both on every tick of a search', () => {
        expect(pollDue(10_001, true, false, 10_000, 10_000, IDLE)).toEqual({activeDue: true, lobbyDue: false});
        expect(pollDue(10_001, false, true, 10_000, 10_000, IDLE)).toEqual({activeDue: true, lobbyDue: true});
        expect(pollDue(10_001, true, true, 10_000, 10_000, IDLE)).toEqual({activeDue: true, lobbyDue: true});
    });
});


describe('eventClocks (task 48.13, step 110)', () => {
    it('only the sides the event carries, as numbers', () => {
        expect(eventClocks({white_time_ms: '61000', black_time_ms: 59000})).toEqual({white: 61000, black: 59000});
        expect(eventClocks({black_time_ms: 0})).toEqual({black: 0});
        expect(eventClocks({})).toEqual({});
    });
});

describe('clockSyncClocks (task 42.17)', () => {
    it('applies to the position shown only', () => {
        const sync = {state_version: '7', white_time_ms: 30000, black_time_ms: '45000'};
        expect(clockSyncClocks(sync, 7)).toEqual({white: 30000, black: 45000});
        expect(clockSyncClocks(sync, 8)).toBeNull();          // a newer move brings its own clocks
        expect(clockSyncClocks(sync, 6)).toBeNull();
    });
});

describe('moveSoundSan', () => {
    const history = [{san: 'e4'}, {san: 'Qh5+'}];

    it("the event's SAN, else the last move of the history", () => {
        expect(moveSoundSan({san: 'Nf3'}, history)).toBe('Nf3');
        expect(moveSoundSan({}, history)).toBe('Qh5+');
        expect(moveSoundSan({san: ''}, [])).toBe('');
    });

    it('none on the final move: only the outcome is played', () => {
        expect(moveSoundSan({san: 'Qxf7#', game_over: true}, history)).toBeNull();
    });
});
