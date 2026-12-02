// --- FILE: frontend/src/services/wsProtocol.ts ---
// The client side of the game WebSocket protocol (task 35.9). Every message carries the protocol version "v"
// (gameSocket.send adds it); version 2 also requires the half-move number "ply" of a move - the position the move is
// made from, counted from its FEN exactly as the server does (src/services/game_engine.fen_ply). The server checks
// each message against its schema (src/api/ws_protocol.py) and tells its own version in the "connected" event.

/** The protocol version this client speaks: must match PROTOCOL_VERSION in src/api/ws_protocol.py. */
export const PROTOCOL_VERSION = 2;

/** The half-move number of a position: 0 before White's first move, 1 before Black's reply, and so on. */
export function fenPly(fen: string): number {
    const parts = fen.trim().split(/\s+/);
    const fullmove = Number.parseInt(parts[5] ?? '', 10);
    const moveNumber = Number.isFinite(fullmove) && fullmove > 0 ? fullmove : 1;
    return (moveNumber - 1) * 2 + (parts[1] === 'b' ? 1 : 0);
}
