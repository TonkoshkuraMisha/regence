# --- FILE: tests/test_engine_info.py ---
"""The engine of this installation for "About" (task 23.1): the source of exactly the running version - a GPL requirement."""

import pytest

from src.services import engine_info


@pytest.mark.parametrize("name, url", [
    ("Stockfish 17.1", "https://github.com/official-stockfish/Stockfish/tree/sf_17.1"),
    ("Stockfish 18 by the Stockfish developers", "https://github.com/official-stockfish/Stockfish/tree/sf_18"),
    ("Stockfish dev-20261101-abcdef", "https://github.com/official-stockfish/Stockfish/releases"),
    (None, "https://github.com/official-stockfish/Stockfish/releases"),
])
def test_source_link_points_at_the_running_version(name, url):
    assert engine_info.source_url(name) == url


def test_engine_endpoint(client, monkeypatch):
    monkeypatch.setattr(engine_info, "engine_name", lambda path: "Stockfish 17.1")
    monkeypatch.setattr("src.api.bots.resolve_stockfish_path", lambda: "/usr/games/stockfish")
    body = client.get("/api/v1/bots/engine").json()
    assert body["name"] == "Stockfish 17.1" and body["license"] == "GPL-3.0"
    assert body["source_url"].endswith("/tree/sf_17.1")


def test_engine_endpoint_without_engine(client, monkeypatch):
    monkeypatch.setattr("src.api.bots.resolve_stockfish_path", lambda: None)
    body = client.get("/api/v1/bots/engine").json()
    assert body["name"] is None and body["source_url"].endswith("/releases")


def test_a_failed_engine_name_is_asked_again_and_a_known_one_cached(monkeypatch):
    """Task 43.14 (P2-19): one transient failure used to be cached as None for the life of the process."""
    from contextlib import contextmanager

    from src.services import engine_info

    engine_info._known_name.cache_clear()
    calls = []

    class Pool:
        @contextmanager
        def acquire(self):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("engine busy")
            yield type("Engine", (), {"id": {"name": "Stockfish 19"}})()

    monkeypatch.setattr(engine_info, "get_engine_pool", lambda path: Pool())
    assert engine_info.engine_name("sf") is None
    assert engine_info.engine_name("sf") == "Stockfish 19"
    assert engine_info.engine_name("sf") == "Stockfish 19"
    assert len(calls) == 2
    engine_info._known_name.cache_clear()
