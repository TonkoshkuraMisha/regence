// The client side of protocol v2 (task 35.9): the half-move number is counted from the FEN exactly as the server does
// (src/services/game_engine.fen_ply; the same positions are in tests/test_ws_protocol.py).
import {describe, expect, it} from 'vitest';
import {fenPly, moveMessage} from '../wsProtocol';

describe('fenPly', () => {
    it.each([
        ['rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1', 0],
        ['rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1', 1],
        ['rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2', 2],
        ['8/8/8/8/8/8/8/K6k b - - 0 40', 79],
        ['garbage', 0],
    ])('%s is half-move %i', (fen, ply) => {
        expect(fenPly(fen)).toBe(ply);
    });
});

describe('moveMessage', () => {
    const fields = {
        gameId: 7, move: 'e7e5', stateVersion: 3, fen: 'rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1',
        timeTakenMs: 1200, windowBlurred: false, isPremove: true,
    };

    it('carries every field the server schema asks for, with the half-move number of the position moved from', () => {
        const message = moveMessage(fields);
        expect(message).toEqual({
            game_id: 7, move: 'e7e5', command_id: expect.any(String), state_version: 3, ply: 1,
            time_taken_ms: 1200, window_blurred: false, is_premove: true,
        });
        expect(message.command_id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    });

    it('gives every move its own command id (the server drops a repeat by it)', () => {
        expect(moveMessage(fields).command_id).not.toBe(moveMessage(fields).command_id);
    });
});
