// --- FILE: frontend/src/services/wsProtocol.ts ---
// The client side of the game WebSocket protocol (task 35.9). Every message carries the protocol version "v"
// (gameSocket.send adds it); version 2 also requires the half-move number "ply" of a move - the position the move is
// made from, counted from its FEN exactly as the server does (src/services/game_engine.fen_ply). The server checks
// each message against its schema (src/api/ws_protocol.py) and tells its own version in the "connected" event.
// The make_move message is built here once (moveMessage, task 48.13 step 85) for the main board and the Chess960 board.

import {randomUuid} from './randomId';

/** The protocol version this client speaks: must match PROTOCOL_VERSION in src/api/ws_protocol.py. */
export const PROTOCOL_VERSION = 2;

/** The half-move number of a position: 0 before White's first move, 1 before Black's reply, and so on. */
export function fenPly(fen: string): number {
    const parts = fen.trim().split(/\s+/);
    const fullmove = Number.parseInt(parts[5] ?? '', 10);
    const moveNumber = Number.isFinite(fullmove) && fullmove > 0 ? fullmove : 1;
    return (moveNumber - 1) * 2 + (parts[1] === 'b' ? 1 : 0);
}

/** What a client knows when it sends a move (the board's own state; the server checks every field). */
export interface MoveFields {
    gameId: number;
    /** The move in UCI. */
    move: string;
    /** The state version the board shows: the server refuses a move made on an older position. */
    stateVersion: number;
    /** The position the move is made from, for the half-move number "ply". */
    fen: string;
    timeTakenMs: number;
    /** Whether the tab was hidden at the move (anticheat input, src/services/anticheat.py). */
    windowBlurred: boolean;
    isPremove: boolean;
}

/**
 * The make_move message. command_id is a fresh unique id per move: the server drops a repeated submission of the same
 * move by it, and gameSocket resends an unanswered move with the same id after a reconnect.
 */
export function moveMessage(fields: MoveFields) {
    return {
        game_id: fields.gameId,
        move: fields.move,
        command_id: randomUuid(),
        state_version: fields.stateVersion,
        ply: fenPly(fields.fen),
        time_taken_ms: fields.timeTakenMs,
        window_blurred: fields.windowBlurred,
        is_premove: fields.isPremove,
    };
}
