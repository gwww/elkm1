import asyncio
from contextlib import suppress
from unittest.mock import Mock

import pytest

from elkm1_lib.connection import Connection
from elkm1_lib.const import KeypadLedState
from elkm1_lib.event_log import EventLog, EventLogBusyError
from elkm1_lib.keypads import Keypads
from elkm1_lib.message import MessageEncode

from .test_event_log import log_message


@pytest.fixture
async def connection(notifier):
    connection = Connection("elk://127.0.0.1", notifier)
    connection._writer = Mock()
    task = asyncio.create_task(connection._write_stream())
    yield connection, task
    task.cancel()
    with suppress(asyncio.CancelledError, OSError):
        await task
    connection.disconnect()


async def test_history_response_timeout_starts_after_write(
    connection, notifier, monkeypatch
):
    connection, _task = connection
    event_log = EventLog(connection, notifier)
    loop = asyncio.get_running_loop()
    monkeypatch.setattr("elkm1_lib.event_log.EVENT_LOG_RESPONSE_TIMEOUT", 0.001)
    connection.send(MessageEncode("06cs00", "CS"))
    await asyncio.sleep(0)

    def reply(data):
        if b"ld" in data:
            loop.call_soon(log_message, notifier, 1, 1174)
            loop.call_soon(connection._response_received.set)

    connection._writer.write.side_effect = reply
    reading = asyncio.create_task(event_log.get(1, 1))
    await asyncio.sleep(0.025)
    assert reading.done() is False
    assert connection._writer.write.call_count == 1
    log_message(notifier, 1, 1173)
    assert reading.done() is False
    monkeypatch.setattr("elkm1_lib.event_log.EVENT_LOG_RESPONSE_TIMEOUT", 5)
    connection._response_received.set()

    entries = await reading

    assert entries[0]["event"] == 1174
    assert connection._writer.write.call_count == 2


async def test_cancelling_queued_history_removes_only_its_write(connection, notifier):
    connection, _task = connection
    event_log = EventLog(connection, notifier)
    connection.send(MessageEncode("06cs00", "CS"))
    await asyncio.sleep(0)
    reading = asyncio.create_task(event_log.get(1, 1))
    await asyncio.sleep(0)
    connection.send(MessageEncode("06as00", "AS"))
    reading.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reading
    await asyncio.sleep(0)
    assert [entry.msg for entry in connection._write_queue] == ["06as00"]
    connection._response_received.set()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert connection._writer.write.call_count == 2
    assert b"06as00" in connection._writer.write.call_args.args[0]
    assert event_log._expired_indexes == set()


async def test_cancelling_written_history_quarantines_index(connection, notifier):
    connection, _task = connection
    event_log = EventLog(connection, notifier)
    reading = asyncio.create_task(event_log.get(1, 1))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert connection._writer.write.call_count == 1
    reading.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reading
    with pytest.raises(EventLogBusyError):
        await event_log.get(1, 1)
    log_message(notifier, 1)
    assert event_log._expired_indexes == set()


@pytest.mark.parametrize("change", ["pause", "disconnect"])
async def test_connection_change_fails_queued_history(connection, notifier, change):
    connection, _task = connection
    event_log = EventLog(connection, notifier)
    connection.send(MessageEncode("06cs00", "CS"))
    await asyncio.sleep(0)
    reading = asyncio.create_task(event_log.get(1, 1))
    await asyncio.sleep(0)
    getattr(connection, change)()
    with pytest.raises(ConnectionError):
        await reading
    assert event_log._expired_indexes == set()
    assert all(entry.written is None for entry in connection._write_queue)


async def test_writer_failure_fails_current_tracked_request(connection, notifier):
    connection, task = connection
    connection._writer.write.side_effect = OSError("transport failed")
    event_log = EventLog(connection, notifier)
    with pytest.raises(ConnectionError, match="write failed"):
        await event_log.get(1, 1)
    with pytest.raises(OSError, match="transport failed"):
        await task
    assert event_log._expired_indexes == set()


async def test_public_keypad_callback_keeps_original_signature(notifier):
    connection = Connection("elk://127.0.0.1", notifier)
    keypads = Keypads(connection, notifier)
    observed = []

    def legacy_callback(keypad, key):
        observed.append((keypad, key))

    notifier.attach("KC", legacy_callback)
    reader = asyncio.StreamReader()
    reader.feed_data(b"19KC01112010000200000000010\r\n")
    reader.feed_eof()

    await connection._read_stream(reader)

    assert observed == [(0, 11)]
    assert keypads[0].function_key_leds == (
        KeypadLedState.BLINKING,
        KeypadLedState.OFF,
        KeypadLedState.ON,
        KeypadLedState.OFF,
        KeypadLedState.OFF,
        KeypadLedState.OFF,
    )
    assert keypads[0].last_keypress == ("STAR", 11)
