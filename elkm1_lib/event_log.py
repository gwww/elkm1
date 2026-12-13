"""Read stored panel log entries without replaying live events."""

import asyncio
from typing import Any

from .connection import MESSAGE_RESPONSE_TIME, Connection
from .const import ElkRPStatus
from .message import ld_encode
from .notify import Notifier

EVENT_LOG_RESPONSE_TIMEOUT = MESSAGE_RESPONSE_TIME


class EventLog:
    """Serialize requests for the panel's stored event log."""

    def __init__(self, connection: Connection, notifier: Notifier) -> None:
        self._connection = connection
        self._notifier = notifier
        self._lock = asyncio.Lock()

    async def get(self, start: int = 1, limit: int = 20) -> list[dict[str, Any]]:
        """Read a page, capped at the final stored index (511)."""
        ld_encode(start)
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= 511
        ):
            raise ValueError("Log limit must be between 1 and 511")
        async with self._lock:
            entries = []
            for index in range(start, min(start + limit, 512)):
                entries.append(await self._get_entry(index))
            return entries

    async def _get_entry(self, index: int) -> dict[str, Any]:
        if not self._connection.is_connected() or self._connection.is_paused():
            raise ConnectionError("Panel is disconnected or paused")
        result: asyncio.Future[dict[str, Any]] = (
            asyncio.get_running_loop().create_future()
        )

        def received(area: int, log: dict[str, Any]) -> None:
            if log["index"] == index and not result.done():
                result.set_result({**log, "area": area + 1})

        def disconnected() -> None:
            if not result.done():
                result.set_exception(ConnectionError("Panel disconnected"))

        def remote_programming(remote_programming_status: ElkRPStatus) -> None:
            if (
                remote_programming_status != ElkRPStatus.DISCONNECTED
                and not result.done()
            ):
                result.set_exception(ConnectionError("Panel is paused"))

        self._notifier.attach("LD", received)
        self._notifier.attach("disconnected", disconnected)
        self._notifier.attach("RP", remote_programming)
        try:
            self._connection.send(ld_encode(index))
            async with asyncio.timeout(EVENT_LOG_RESPONSE_TIMEOUT):
                return await result
        finally:
            if not result.done():
                result.cancel()
            self._notifier.detach("LD", received)
            self._notifier.detach("disconnected", disconnected)
            self._notifier.detach("RP", remote_programming)
