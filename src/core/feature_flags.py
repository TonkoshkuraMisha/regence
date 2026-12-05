# --- FILE: src/core/feature_flags.py ---
"""
Feature flags for risky changes (task 35.10): a change that could hurt live games ships behind a flag, so it can be
switched off by a setting and a restart instead of a new deploy.

Rules: every flag is an entry in FLAGS with its default and the reason it exists; the settings FEATURES_OFF and
FEATURES_ON (src/core/config.py, comma-separated names) override the default for this installation. A name that is
not in the registry is reported in the log and ignored. When a change has proved itself, its flag and the old path
are deleted.
"""

import functools
import logging
from dataclasses import dataclass

from src.core.config import settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Flag:
    default: bool
    reason: str


FLAGS: dict[str, Flag] = {
    # Game protocol v2 (task 35.9): a tab opened before the deploy sends no protocol version and is still served as
    # version 1. Switch off once no old tabs can be left, to refuse messages without a version.
    "ws_protocol_v1_clients": Flag(True, "serve game WebSocket messages without a protocol version"),
}


@functools.cache
def _names(raw: str) -> frozenset[str]:
    """The flag names of a FEATURES_ON/FEATURES_OFF value, parsed once per distinct value (enabled() runs on every
    WebSocket message)."""
    names = {name.strip() for name in raw.split(",") if name.strip()}
    for unknown in names - FLAGS.keys():
        logger.warning("Unknown feature flag in the settings: %s", unknown)
    return frozenset(names & FLAGS.keys())


def enabled(name: str) -> bool:
    """Whether the flag is on for this installation: the registry default, unless the settings switch it."""
    if name in _names(settings.FEATURES_OFF):
        return False
    if name in _names(settings.FEATURES_ON):
        return True
    return FLAGS[name].default
