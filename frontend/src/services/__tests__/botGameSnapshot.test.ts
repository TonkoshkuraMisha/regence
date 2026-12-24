// --- FILE: frontend/src/services/__tests__/botGameSnapshot.test.ts ---
// A bot game snapshot: writing and reading, another player, expiry, corrupted data, the clock after a reload.
import {beforeEach, describe, expect, it} from 'vitest';
import {
    SNAPSHOT_TTL_MS, botClockStarted, clearBotGameSnapshot, clocksAfterGap, loadBotGameSnapshot, saveBotGameSnapshot,
} from '../botGameSnapshot';

const BASE = {
    username: 'Anna', botId: 'philidor', custom: null, color: 'white' as const, pgn: '1. e4 e5',
    whiteTimeMs: 300000, blackTimeMs: 290000, baseMinutes: 5, incrementSeconds: 0, odds: null,
    ladder: false, tournamentGameId: 7, tournamentId: 3,
};

describe('bot game snapshot', () => {
    beforeEach(() => localStorage.clear());

    it('a written snapshot is read by the same player', () => {
        saveBotGameSnapshot(BASE, 1000);
        expect(loadBotGameSnapshot('Anna', 2000)?.pgn).toBe('1. e4 e5');
    });

    it('another account neither gets nor erases the snapshot', () => {
        saveBotGameSnapshot(BASE, 1000);
        expect(loadBotGameSnapshot('Boris', 2000)).toBeNull();
        expect(loadBotGameSnapshot('Anna', 2000)).not.toBeNull();
    });

    it('an expired and a corrupted snapshot are erased', () => {
        saveBotGameSnapshot(BASE, 1000);
        expect(loadBotGameSnapshot('Anna', 1000 + SNAPSHOT_TTL_MS + 1)).toBeNull();
        localStorage.setItem('regence_bot_game', '{not json');
        expect(loadBotGameSnapshot('Anna')).toBeNull();
        expect(localStorage.getItem('regence_bot_game')).toBeNull();
    });

    it("a ladder game's session id is kept, and a snapshot from before it is still read (task 39.158)", () => {
        const session = '0123456789abcdef0123456789abcdef';
        saveBotGameSnapshot({...BASE, ladder: true, ladderSessionId: session, tournamentGameId: null, tournamentId: null}, 1000);
        expect(loadBotGameSnapshot('Anna', 2000)?.ladderSessionId).toBe(session);
        saveBotGameSnapshot({...BASE, ladder: true, tournamentGameId: null, tournamentId: null}, 1000);
        const older = loadBotGameSnapshot('Anna', 2000);
        expect(older).not.toBeNull();
        expect(older?.ladderSessionId ?? null).toBeNull();
        localStorage.setItem('regence_bot_game', JSON.stringify({...JSON.parse(localStorage.getItem('regence_bot_game')!),
            ladderSessionId: 42}));
        expect(loadBotGameSnapshot('Anna', 2000)).toBeNull();          // a broken id: the snapshot is not trusted
    });

    it('clear erases the snapshot', () => {
        saveBotGameSnapshot(BASE, 1000);
        clearBotGameSnapshot();
        expect(loadBotGameSnapshot('Anna', 1500)).toBeNull();
    });

    it("on the player's move the player's clock decreases by the time away, but not below zero", () => {
        const asWhite = {whiteTimeMs: 10000, blackTimeMs: 8000, savedAt: 1000, color: 'white' as const};
        expect(clocksAfterGap(asWhite, true, 4000)).toEqual({white: 7000, black: 8000});
        expect(clocksAfterGap(asWhite, true, 99000).white).toBe(0);
        const asBlack = {...asWhite, color: 'black' as const};
        expect(clocksAfterGap(asBlack, false, 4000)).toEqual({white: 10000, black: 5000});
        expect(clocksAfterGap(asBlack, false, 99000).black).toBe(0);
    });

    it("on the bot's move neither clock decreases: the bot thinks its move again (task 41.43)", () => {
        // A tester's power cut right after his move took two minutes from the bot.
        const asWhite = {whiteTimeMs: 10000, blackTimeMs: 8000, savedAt: 1000, color: 'white' as const};
        expect(clocksAfterGap(asWhite, false, 121000)).toEqual({white: 10000, black: 8000});
        const asBlack = {...asWhite, color: 'black' as const};
        expect(clocksAfterGap(asBlack, true, 121000)).toEqual({white: 10000, black: 8000});
    });

    it("a bot game's clock starts with the player's own first move, not the bot's (task 44.7)", () => {
        expect(botClockStarted([], 'white')).toBe(false);
        expect(botClockStarted([{color: 'w'}], 'black')).toBe(false);      // the bot opened
        expect(botClockStarted([{color: 'w'}, {color: 'b'}], 'black')).toBe(true);
        expect(botClockStarted([undefined, {color: 'w'}], 'white')).toBe(true);
    });

    it('a game on pause: the clock does not decrease on resume', () => {
        const snap = {whiteTimeMs: 10000, blackTimeMs: 8000, savedAt: 1000, paused: true, color: 'white' as const};
        expect(clocksAfterGap(snap, true, 99000)).toEqual({white: 10000, black: 8000});
        expect(clocksAfterGap(snap, false, 99000)).toEqual({white: 10000, black: 8000});
    });
});
