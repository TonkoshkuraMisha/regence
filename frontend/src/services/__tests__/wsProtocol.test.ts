// The client side of protocol v2 (task 35.9): the half-move number is counted from the FEN exactly as the server does
// (src/services/game_engine.fen_ply; the same positions are in tests/test_ws_protocol.py).
import {describe, expect, it} from 'vitest';
import {fenPly} from '../wsProtocol';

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
