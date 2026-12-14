"""Read stored panel log entries without replaying live events."""

import asyncio
from typing import Any

from .connection import MESSAGE_RESPONSE_TIME, Connection
from .const import ElkRPStatus
from .message import ld_encode
from .notify import Notifier

EVENT_LOG_RESPONSE_TIMEOUT = MESSAGE_RESPONSE_TIME


class EventLogBusyError(RuntimeError):
    """An expired request for this index still awaits a reply or reconnect."""


class EventLog:
    """Serialize requests for the panel's stored event log."""

    def __init__(self, connection: Connection, notifier: Notifier) -> None:
        self._connection = connection
        self._notifier = notifier
        self._lock = asyncio.Lock()
        self._expired_indexes: set[int] = set()
        self._connection_generation = 0
        notifier.attach("LD", self._drain_expired_entry)
        notifier.attach("disconnected", self._connection_reset)

    def _drain_expired_entry(self, area: int, log: dict[str, Any]) -> None:
        self._expired_indexes.discard(log["index"])

    def _connection_reset(self) -> None:
        self._connection_generation += 1
        self._expired_indexes.clear()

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
        if index in self._expired_indexes:
            raise EventLogBusyError(
                "The previous request for this log index is pending"
            )
        generation = self._connection_generation
        written: asyncio.Future[None] | None = None
        response_received = False
        result: asyncio.Future[dict[str, Any]] = (
            asyncio.get_running_loop().create_future()
        )

        def received(area: int, log: dict[str, Any]) -> None:
            nonlocal response_received
            if (
                log["index"] != index
                or written is None
                or not written.done()
                or written.cancelled()
                or written.exception() is not None
            ):
                return
            response_received = True
            if not result.done():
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
            written = self._connection.send_tracked(ld_encode(index))
            await written
            async with asyncio.timeout(EVENT_LOG_RESPONSE_TIMEOUT):
                return await result
        finally:
            if (
                written is not None
                and written.done()
                and not written.cancelled()
                and written.exception() is None
                and not response_received
                and generation == self._connection_generation
            ):
                self._expired_indexes.add(index)
            if not result.done():
                result.cancel()
            elif not result.cancelled():
                result.exception()
            self._notifier.detach("LD", received)
            self._notifier.detach("disconnected", disconnected)
            self._notifier.detach("RP", remote_programming)
