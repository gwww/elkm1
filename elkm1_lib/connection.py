"""Manage connection and IO to Elk."""

from __future__ import annotations

import asyncio
import logging
from asyncio import timeout as asyncio_timeout
from collections import deque
from contextlib import suppress
from functools import reduce
from typing import Any, NamedTuple

from serial_asyncio_fast import open_serial_connection

from .message import MessageEncode, decode, get_elk_command, kc_leds_decode
from .notify import Notifier
from .util import parse_url

LOG = logging.getLogger(__name__)
HEARTBEAT_TIME = 120
MESSAGE_RESPONSE_TIME = 5.0


class QueuedWrite(NamedTuple):
    """Structure for entries in the write queue."""

    msg: str
    response_cmd: str | None
    timeout: float = 5.0
    raw: bool = False
    written: asyncio.Future[None] | None = None


class Connection:
    """Manage connection to ElkM1 panel."""

    def __init__(self, url: str, notifier: Notifier):
        self._url = url
        self._notifier = notifier

        self._writer: asyncio.StreamWriter | None = None
        self._awaiting_response_command: str | None = None
        self._paused = False
        self._write_queue: deque[QueuedWrite] = deque()
        self._check_write_queue = asyncio.Event()
        self._response_received = asyncio.Event()
        self._heartbeat_event = asyncio.Event()
        self._tasks: set[asyncio.Task[Any]] = set()

    async def connect(self) -> None:
        """Create connection to Elk."""

        LOG.info("Connecting to ElkM1 at %s", self._url)
        if (task := asyncio.current_task()) is not None:
            self._tasks.add(task)
        retry_time = 1
        scheme, dest, param, ssl_context = parse_url(self._url)
        while not self._writer:
            try:
                async with asyncio_timeout(30):
                    if scheme == "serial":
                        reader, self._writer = await open_serial_connection(
                            url=dest, baudrate=param
                        )
                    else:
                        reader, self._writer = await asyncio.open_connection(
                            host=dest, port=param, ssl=ssl_context
                        )
            except (TimeoutError, ValueError, OSError) as err:
                LOG.warning(
                    "Error connecting to ElkM1 (%s). Retrying in %d seconds",
                    err,
                    retry_time,
                )
                await asyncio.sleep(retry_time)
                retry_time = min(60, retry_time * 2)
                continue

            if scheme != "serial":
                self._tasks.add(asyncio.create_task(self._heartbeat_timer()))
            self._tasks.add(asyncio.create_task(self._read_stream(reader)))
            self._tasks.add(asyncio.create_task(self._write_stream()))
            self._notifier.notify("connected", {})

    async def _read_stream(self, reader: asyncio.StreamReader) -> None:
        read_buffer = ""
        while True:
            data = await reader.read(500)
            if not data:
                break
            self._heartbeat()

            read_buffer += data.decode("ISO-8859-1")
            while "\r\n" in read_buffer:
                line, read_buffer = read_buffer.split("\r\n", 1)
                if get_elk_command(line) == self._awaiting_response_command:
                    self._response_received.set()

                LOG.debug("got_data '%s'", line)
                try:
                    decoded = decode(line)
                    if decoded:
                        if (
                            decoded[0] == "KC"
                            and (illumination := kc_leds_decode(line)) is not None
                        ):
                            self._notifier.notify("keypad_leds", illumination)
                        self._notifier.notify(decoded[0], decoded[1])
                except (ValueError, AttributeError) as exc:
                    LOG.error("Invalid message '%s'", data, exc_info=exc)

    async def _write_stream(self) -> None:
        async def write_msg() -> None:
            if not q_entry.raw:  # pylint: disable=possibly-used-before-assignment
                cksum = (256 - reduce(lambda x, y: x + y, map(ord, q_entry.msg))) % 256
                msg = f"{q_entry.msg}{cksum:02X}\r\n"
            else:
                msg = q_entry.msg + "\r\n"
            LOG.debug("write_data '%s'", msg[:-2])
            self._writer.write((msg).encode())  # type: ignore
            if q_entry.written is not None and not q_entry.written.done():
                q_entry.written.set_result(None)

        async def await_msg_response() -> None:
            self._awaiting_response_command = q_entry.response_cmd
            try:
                async with asyncio_timeout(MESSAGE_RESPONSE_TIME):
                    await self._response_received.wait()
            except TimeoutError:
                self._notifier.notify("timeout", {"msg_code": q_entry.response_cmd})
            self._response_received.clear()
            self._awaiting_response_command = None

        while True:
            if not self._write_queue:
                await self._check_write_queue.wait()
            if not self._writer:
                break
            self._check_write_queue.clear()
            if self._write_queue:
                q_entry = self._write_queue.popleft()
                if q_entry.written is not None and q_entry.written.done():
                    continue
                try:
                    await write_msg()
                except (OSError, RuntimeError):
                    if q_entry.written is not None and not q_entry.written.done():
                        q_entry.written.set_exception(
                            ConnectionError("Panel write failed")
                        )
                    self.disconnect("write failed")
                    raise
                if q_entry.response_cmd:
                    await await_msg_response()

    def _send(self, q_entry: QueuedWrite, priority_send: bool) -> None:
        if self._paused:
            return
        if priority_send:
            self._write_queue.appendleft(q_entry)
        else:
            self._write_queue.append(q_entry)
        self._check_write_queue.set()

    def send(self, msg: MessageEncode, priority_send: bool = False) -> None:
        """Send a message to Elk."""
        self._send(QueuedWrite(msg.message, msg.response_command), priority_send)

    def send_tracked(self, msg: MessageEncode) -> asyncio.Future[None]:
        """Queue a message and signal when it is written; cancellation withdraws it."""
        if not self.is_connected() or self.is_paused():
            raise ConnectionError("Panel is disconnected or paused")
        written: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        entry = QueuedWrite(msg.message, msg.response_command, written=written)

        def remove_queued_entry(_future: asyncio.Future[None]) -> None:
            with suppress(ValueError):
                self._write_queue.remove(entry)

        written.add_done_callback(remove_queued_entry)
        self._send(entry, False)
        return written

    def _fail_tracked_writes(self, reason: str) -> None:
        for entry in self._write_queue:
            if entry.written is not None and not entry.written.done():
                entry.written.set_exception(ConnectionError(reason))

    def send_raw(self, msg: str) -> None:
        """Send a raw message to Elk (no checksum will be added)."""
        self._send(QueuedWrite(msg, None, raw=True), False)

    def is_connected(self) -> bool:
        """Is the connection active?"""
        return self._writer is not None

    def pause(self) -> None:
        """Pause the connection from sending/receiving."""
        self._fail_tracked_writes("Panel is paused")
        self._write_queue.clear()
        self._paused = True

    def resume(self) -> None:
        """Restart the connection sending/receiving."""
        self._paused = False

    def is_paused(self) -> bool:
        """Is the connection paused."""
        return self._paused

    def disconnect(self, reason: str = "") -> None:
        """Disconnect and cleanup."""
        if reason:
            LOG.warning("ElkM1 at %s disconnecting %s", self._url, reason)
        else:
            LOG.info("ElkM1 at %s disconnecting", self._url)
        if self._writer:
            self._writer.close()
            self._writer = None
        self._fail_tracked_writes("Panel disconnected")
        for task in self._tasks:
            task.cancel()
        self._tasks = set()
        self._notifier.notify("disconnected", {})

    def _heartbeat(self) -> None:
        self._heartbeat_event.set()

    async def _heartbeat_timer(self) -> None:
        while True:
            self._heartbeat_event.clear()
            try:
                async with asyncio_timeout(HEARTBEAT_TIME):
                    await self._heartbeat_event.wait()
            except TimeoutError:
                if self._paused:
                    continue
                self.disconnect("(heartbeat timeout)")
                asyncio.ensure_future(self.connect())
                break
