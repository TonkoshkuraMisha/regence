// Chess960 positions on a board driven by chess.js. The server keeps a Fischer game's position in Shredder-FEN, whose
// castling field names the rooks' files ("GEge"); chess.js refuses it ("castling availability is invalid"), so a board
// that only draws a 960 position takes it without castling rights - the server alone validates 960 castling
// (src/services/game_engine.py). Used by the 960 pages and by a spectator of a 960 game on the main board (task 42.16).

/** Position for a board without castling rights: the board draws pieces, the server validates 960 castling. */
export function displayFen(fen: string): string {
    const parts = fen.split(' ');
    if (parts.length > 2) parts[2] = '-';
    return parts.join(' ');
}
