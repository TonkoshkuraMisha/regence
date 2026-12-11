"""
A scripted line for the bots of a test (task 43.5): the server keeps every bot reply it gives in a ladder or tournament
session and a counted game's bot moves must be those, so a test that saves a prepared line first asks the bot for each
of its moves - the client's real path - with the bot answering the line's move (the autouse fixture scripted_bots in
tests/conftest.py). A position outside the line gets the bot's own choice.
"""

import chess

API = "/api/v1/bots"
# The line's bot replies by the position (FEN) they answer; filled by script_line, emptied before every test.
SCRIPT: dict[str, str] = {}


def script_line(moves: list[str], start_fen: str | None = None) -> None:
    """Every position of the line answered by its next move."""
    board = chess.Board(start_fen) if start_fen else chess.Board()
    for uci in moves:
        SCRIPT[board.fen()] = uci
        board.push_uci(uci)


def ask_bot(client, token: str, moves: list[str], player_color: str, *, bot_id: str | None = None,
            config: dict | None = None, personality_id: int | None = None) -> None:
    """The bot's move requests of the line, as the client makes them: one per position where the bot is to move."""
    script_line(moves)
    board = chess.Board()
    for uci in moves:
        bot_to_move = (board.turn == chess.WHITE) != (player_color == "white")
        if bot_to_move:
            if bot_id is not None:
                url, body = f"{API}/move", {"bot_id": bot_id, "fen": board.fen()}
            else:
                url, body = f"{API}/custom-move", {"fen": board.fen(), **(
                    {"personality_id": personality_id} if personality_id is not None else {"config": config})}
            answer = client.post(url, headers={"Authorization": f"Bearer {token}"}, json=body)
            assert answer.status_code == 200, answer.text
            assert answer.json()["uci"] == uci
        board.push_uci(uci)


def ask_tournament_bot(client, token: str, opponent: dict, player_color: str, moves: list[str]) -> None:
    """The bot's requests of a tournament game's line, by the opponent as the tournament card gives it."""
    if opponent["kind"] == "bot":
        ask_bot(client, token, moves, player_color, bot_id=opponent["bot_key"])
    else:
        # A personality or a master of the past is asked by its character (session key "custom:other").
        ask_bot(client, token, moves, player_color, config=opponent.get("config") or {})
