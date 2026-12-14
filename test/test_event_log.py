import asyncio
from unittest.mock import Mock, call

import pytest

from elkm1_lib.const import ElkRPStatus
from elkm1_lib.elk import Elk
from elkm1_lib.event_log import EventLog, EventLogBusyError
from elkm1_lib.message import MessageEncode, ld_encode

from .util import rx_msg


def log_message(notifier, index, event=1173, area=1):
    rx_msg("LD", f"{event:04}007{area}19450607{index:03}505", notifier)


@pytest.fixture
def event_log(notifier):
    connection = Mock()
    connection.is_connected.return_value = True
    connection.is_paused.return_value = False

    def send_tracked(message):
        loop = asyncio.get_running_loop()
        written = loop.create_future()
        written.set_result(None)
        loop.call_soon(connection.send, message)
        return written

    connection.send_tracked.side_effect = send_tracked
    return EventLog(connection, notifier)


def assert_no_request_handlers(event_log, notifier):
    assert notifier._observers["LD"] == [event_log._drain_expired_entry]
    assert notifier._observers["disconnected"] == [event_log._connection_reset]
    assert notifier._observers["RP"] == []


@pytest.mark.parametrize("index", [1, 511])
def test_log_request_frame(index):
    assert ld_encode(index) == MessageEncode(f"09ld{index:03}00", "LD")


@pytest.mark.parametrize("index", [0, -1, 512, True, "1"])
def test_invalid_log_request(index):
    with pytest.raises(ValueError):
        ld_encode(index)


@pytest.mark.parametrize(
    ("start", "limit"), [(0, 1), (512, 1), (1, 0), (1, 512), (1, True)]
)
async def test_invalid_page(event_log, start, limit):
    with pytest.raises(ValueError):
        await event_log.get(start, limit)
    event_log._connection.send.assert_not_called()


async def test_history_is_ordered_and_clamps_last_page(event_log, notifier):
    def reply(message):
        log_message(notifier, int(message.message[4:7]), area=3)

    event_log._connection.send.side_effect = reply
    entries = await event_log.get(510, 20)
    assert [entry["index"] for entry in entries] == [510, 511]
    assert [entry["area"] for entry in entries] == [3, 3]
    assert entries[0]["event"] == 1173
    assert entries[0]["number"] == 7
    assert "timestamp" in entries[0]
    assert event_log._connection.send.call_args_list == [
        call(MessageEncode("09ld51000", "LD")),
        call(MessageEncode("09ld51100", "LD")),
    ]


async def test_unrelated_and_live_log_do_not_complete_request(event_log, notifier):
    def reply(message):
        log_message(notifier, 0)
        log_message(notifier, 42)
        log_message(notifier, 1, event=1174)

    event_log._connection.send.side_effect = reply
    entries = await event_log.get(1, 1)
    assert [entry["index"] for entry in entries] == [1]
    assert entries[0]["event"] == 1174


async def test_history_does_not_update_live_area(monkeypatch):
    elk = Elk({"url": "elk://127.0.0.1"})
    monkeypatch.setattr(elk.connection, "is_connected", Mock(return_value=True))
    monkeypatch.setattr(elk.connection, "is_paused", Mock(return_value=False))
    observer = Mock()
    elk.areas[0].add_callback(observer)
    log_message(elk._notifier, 0, event=1174)
    live_log = elk.areas[0].last_log
    observer.reset_mock()

    def send_tracked(message):
        loop = asyncio.get_running_loop()
        written = loop.create_future()
        written.set_result(None)
        loop.call_soon(log_message, elk._notifier, 1)
        return written

    monkeypatch.setattr(elk.connection, "send_tracked", send_tracked)

    entries = await elk.async_get_event_log(1, 1)

    assert entries[0]["event"] == 1173
    assert elk.areas[0].last_log == live_log
    observer.assert_not_called()


async def test_history_and_live_updates_can_interleave(monkeypatch):
    elk = Elk({"url": "elk://127.0.0.1"})
    monkeypatch.setattr(elk.connection, "is_connected", Mock(return_value=True))
    monkeypatch.setattr(elk.connection, "is_paused", Mock(return_value=False))

    def send_tracked(message):
        loop = asyncio.get_running_loop()
        written = loop.create_future()
        written.set_result(None)
        loop.call_soon(log_message, elk._notifier, 0, 1174)
        loop.call_soon(log_message, elk._notifier, 1, 1173)
        return written

    monkeypatch.setattr(elk.connection, "send_tracked", send_tracked)
    entries = await elk.async_get_event_log(1, 1)
    assert entries[0]["event"] == 1173
    assert elk.areas[0].last_log["event"] == 1174
    assert elk.areas[0].last_log["user_number"] == 7


@pytest.mark.parametrize("state", ["disconnected", "paused"])
async def test_unavailable_panel(event_log, state):
    event_log._connection.is_connected.return_value = state != "disconnected"
    event_log._connection.is_paused.return_value = state == "paused"
    with pytest.raises(ConnectionError):
        await event_log.get()
    event_log._connection.send.assert_not_called()


async def test_timeout_cleans_up_handlers(event_log, notifier, monkeypatch):
    monkeypatch.setattr("elkm1_lib.event_log.EVENT_LOG_RESPONSE_TIMEOUT", 0.001)
    with pytest.raises(TimeoutError):
        await event_log.get(1, 1)
    assert_no_request_handlers(event_log, notifier)


async def test_late_reply_does_not_complete_another_request(
    event_log, notifier, monkeypatch
):
    monkeypatch.setattr("elkm1_lib.event_log.EVENT_LOG_RESPONSE_TIMEOUT", 0.001)
    with pytest.raises(TimeoutError):
        await event_log.get(1, 1)

    monkeypatch.setattr("elkm1_lib.event_log.EVENT_LOG_RESPONSE_TIMEOUT", 5)

    def reply(message):
        log_message(notifier, 1)
        log_message(notifier, 2)

    event_log._connection.send.side_effect = reply
    entries = await event_log.get(2, 1)
    assert [entry["index"] for entry in entries] == [2]


async def test_send_failure_cleans_up_handlers(event_log, notifier):
    event_log._connection.send_tracked.side_effect = OSError("write failed")
    with pytest.raises(OSError, match="write failed"):
        await event_log.get(1, 1)
    assert_no_request_handlers(event_log, notifier)


async def test_cancel_cleans_up_handlers_and_unlocks(event_log, notifier):
    task = asyncio.create_task(event_log.get(1, 1))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert_no_request_handlers(event_log, notifier)
    log_message(notifier, 1)
    event_log._connection.send.side_effect = lambda message: log_message(notifier, 1)
    assert len(await event_log.get(1, 1)) == 1


async def test_cancelling_waiter_does_not_cancel_active_read(event_log, notifier):
    active = asyncio.create_task(event_log.get(1, 1))
    await asyncio.sleep(0)
    waiting = asyncio.create_task(event_log.get(2, 1))
    await asyncio.sleep(0)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    log_message(notifier, 1)
    assert [entry["index"] for entry in await active] == [1]
    assert_no_request_handlers(event_log, notifier)


@pytest.mark.parametrize("reason", ["disconnected", "remote-programming"])
async def test_connection_change_aborts_read(event_log, notifier, reason):
    def change_connection(message):
        if reason == "disconnected":
            notifier.notify("disconnected", {})
        else:
            notifier.notify("RP", {"remote_programming_status": ElkRPStatus.CONNECTED})

    event_log._connection.send.side_effect = change_connection
    with pytest.raises(ConnectionError):
        await event_log.get(1, 1)
    assert_no_request_handlers(event_log, notifier)


async def test_expired_index_is_quarantined_until_reply(
    event_log, notifier, monkeypatch
):
    monkeypatch.setattr("elkm1_lib.event_log.EVENT_LOG_RESPONSE_TIMEOUT", 0.001)
    with pytest.raises(TimeoutError):
        await event_log.get(1, 1)
    with pytest.raises(EventLogBusyError):
        await event_log.get(1, 1)
    assert event_log._connection.send.call_count == 1

    log_message(notifier, 1)
    monkeypatch.setattr("elkm1_lib.event_log.EVENT_LOG_RESPONSE_TIMEOUT", 5)
    event_log._connection.send.side_effect = lambda message: log_message(notifier, 1)
    assert len(await event_log.get(1, 1)) == 1


async def test_reconnect_clears_expired_index(event_log, notifier, monkeypatch):
    monkeypatch.setattr("elkm1_lib.event_log.EVENT_LOG_RESPONSE_TIMEOUT", 0.001)
    with pytest.raises(TimeoutError):
        await event_log.get(1, 1)
    notifier.notify("disconnected", {})
    monkeypatch.setattr("elkm1_lib.event_log.EVENT_LOG_RESPONSE_TIMEOUT", 5)
    event_log._connection.send.side_effect = lambda message: log_message(notifier, 1)
    assert len(await event_log.get(1, 1)) == 1


async def test_simultaneous_reads_are_serialized(event_log, notifier):
    loop = asyncio.get_running_loop()

    def reply(message):
        loop.call_soon(log_message, notifier, int(message.message[4:7]))

    event_log._connection.send.side_effect = reply
    first, second = await asyncio.gather(event_log.get(1, 2), event_log.get(10, 2))
    assert [entry["index"] for entry in first] == [1, 2]
    assert [entry["index"] for entry in second] == [10, 11]
    assert [
        call_.args[0].message for call_ in event_log._connection.send.call_args_list
    ] == [
        "09ld00100",
        "09ld00200",
        "09ld01000",
        "09ld01100",
    ]
