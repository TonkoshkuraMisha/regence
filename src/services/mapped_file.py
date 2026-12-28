"""
A data file a setting names, opened once per process and opened again when it is replaced (tasks 54.3, 54.6, 54.8).
Shared by the open evaluation base (src/services/eval_store.py) and the "what people play" statistics
(src/services/people_stats_store.py): both are built files read through mmap, rebuilt beside the running site and
renamed over the old file.

Rules (ReopeningFile.get):
- an empty path - the data is off (None);
- the file is opened at the first call and looked at again (one stat) at most every `recheck_s` seconds: a file renamed
  over it, or one that appeared since, is opened then - no restart;
- a new file that cannot be opened never replaces a working one: the old mapping keeps answering, and the failure is
  logged;
- an old object is not closed when a new one replaces it: a lookup in another thread may still hold it; its mapping is
  released with the last reference. reset() closes everything (tests, a changed setting).
"""

import logging
import os
import pathlib
import threading
from collections.abc import Callable
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class _Opened[T]:
    """A path's object in this process (None - could not be opened), the file it came from, and when last checked."""

    value: T | None
    identity: tuple[int, int, int] | None
    checked_at: float


def file_identity(path: str) -> tuple[int, int, int] | None:
    """Which file the path names now (inode, modification time, size); None when there is none."""
    try:
        found = os.stat(path)
    except OSError:
        return None
    return found.st_ino, found.st_mtime_ns, found.st_size


class ReopeningFile[T]:
    """
    The opened file of a path (see the module): `opener` opens it (OSError or ValueError - it cannot be used), `closer`
    releases it, `clock` is read at every call (so a test can move the clock it names), `label` names the data in logs.
    """

    def __init__(self, label: str, opener: Callable[[pathlib.Path], T], closer: Callable[[T], None],
                 recheck_s: float, clock: Callable[[], float]):
        self._label = label
        self._opener = opener
        self._closer = closer
        self._recheck_s = recheck_s
        self._clock = clock
        self._lock = threading.Lock()
        self._opened: dict[str, _Opened[T]] = {}

    def get(self, path: str) -> T | None:
        """The opened file of `path`, or None (off, or it cannot be opened and nothing opened before)."""
        if not path:
            return None
        with self._lock:
            now = self._clock()
            current = self._opened.get(path)
            if current is not None and now - current.checked_at < self._recheck_s:
                return current.value
            identity = file_identity(path)
            if current is not None and identity == current.identity:
                current.checked_at = now
                return current.value
            value: T | None
            try:
                value = self._opener(pathlib.Path(path))
            except (OSError, ValueError) as exc:
                value = current.value if current is not None else None
                logger.error("%s %s unavailable (%s); %s", self._label, path, exc,
                             "the previous file keeps answering" if value is not None else "it stays off")
            else:
                if current is not None:
                    logger.info("%s %s reopened", self._label, path)
            self._opened[path] = _Opened(value, identity, now)
            return value

    def reset(self) -> None:
        """Closes every opened file."""
        with self._lock:
            for opened in self._opened.values():
                if opened.value is not None:
                    self._closer(opened.value)
            self._opened.clear()
