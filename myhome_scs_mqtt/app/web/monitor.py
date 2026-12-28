"""The bus monitor of the web interface: the last frames, kept readable.

The monitor exists to find addresses - press a button, read its address.  It
must not drown in the add-on's own polling, so the gateway clock is left out
and a frame that repeats right away is counted instead of listed again - with
the time it came last.
"""

from __future__ import annotations

import time
from collections import deque
from typing import Any, Callable

from ..own import messages as msg
from ..scan import classify

MAX_FRAMES = 200
NEW_MARK = "  (neu)"


def _wall_clock() -> str:
    return time.strftime("%H:%M:%S")


class BusMonitor:
    """The last :data:`MAX_FRAMES` frames of the bus for the web interface."""

    def __init__(self, known: Callable[[str, str], bool], size: int = MAX_FRAMES,
                 now: Callable[[], str] = _wall_clock,
                 clock: Callable[[], float] = time.time) -> None:
        """``known(section, where)`` tells whether a device already exists."""
        self._known = known
        self._now = now
        self._frames: deque[dict[str, Any]] = deque(maxlen=size)
        # The page hides what came before "Leeren" by number.  The numbers have
        # to go on after a restart, or everything would look older than that.
        self._serial = int(clock() * 1000)

    def record(self, message: msg.OwnMessage) -> None:
        """Keep a frame that came from the bus."""
        if message.is_reply or message.who == msg.WHO_GATEWAY:
            return
        if self._frames and self._frames[-1]["frame"] == message.raw:
            self._frames[-1]["count"] += 1
            self._frames[-1]["time"] = self._now()
            return
        hint = section = where = ""
        extra: dict[str, Any] = {}
        classified = classify(message)
        if classified is not None:
            section, where, extra = classified.section, classified.where, dict(classified.extra)
            hint = f"{section} {where}"
            if not self._known(section, where):
                hint += NEW_MARK
        # Section and address on their own as well: the page offers to take an
        # address over into its list, and must not have to pick the hint apart.
        # With them goes what else the frame tells about the device - a keypad
        # of the wrong kind would stand in the list and stay mute.
        # ... and a running number: the page tells by it what it has shown
        # already, and what came before it was cleared.
        self._serial += 1
        self._frames.append({"id": self._serial, "frame": message.raw, "hint": hint,
                             "section": section, "where": where, "extra": extra,
                             "time": self._now(), "count": 1})

    def frames(self) -> list[dict[str, Any]]:
        """Oldest first; copies, so a reader cannot change the monitor."""
        return [dict(entry, extra=dict(entry["extra"])) for entry in self._frames]
