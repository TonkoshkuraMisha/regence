"""
Shared type aliases (task 35.16, strict typing). Kept apart from any service so that the API layer, the game state and
the matchmaker can name the same shapes without importing each other.
"""

from typing import Any

# A JSON object as it travels: a WebSocket event or action, a Redis game state hash decoded, a route's JSON body.
type JsonObject = dict[str, Any]
