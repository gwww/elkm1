from unittest.mock import Mock, call

import pytest

from elkm1_lib.const import KeypadLedState
from elkm1_lib.keypads import Keypads
from elkm1_lib.message import MessageEncode, kc_encode

from .util import rx_msg


@pytest.fixture
def keypads(notifier):
    return Keypads(Mock(), notifier)


@pytest.mark.parametrize("extended", [False, True])
def test_function_key_illumination(keypads, notifier, extended):
    observer = Mock()
    keypads[0].add_callback(observer)
    suffix = "00000000" if extended else ""
    rx_msg("KC", "01002010000" + suffix, notifier)

    expected = (
        KeypadLedState.BLINKING,
        KeypadLedState.OFF,
        KeypadLedState.ON,
        KeypadLedState.OFF,
        KeypadLedState.OFF,
        KeypadLedState.OFF,
    )
    assert keypads[0].function_key_leds == expected
    assert keypads[0].last_keypress is None
    observer.assert_called_once_with(keypads[0], {"function_key_leds": expected})

    rx_msg("KC", "01002010000" + suffix, notifier)
    assert observer.call_count == 1


def test_led_update_does_not_repeat_previous_keypress(keypads, notifier):
    rx_msg("KC", "01110000000", notifier)
    observer = Mock()
    keypads[0].add_callback(observer)
    rx_msg("KC", "01001000000", notifier)

    assert keypads[0].last_keypress == ("STAR", 11)
    changeset = observer.call_args.args[1]
    assert set(changeset) == {"function_key_leds"}


def test_keypress_and_led_update_are_atomic(keypads, notifier):
    observer = Mock()
    keypads[0].add_callback(observer)
    rx_msg("KC", "01111000000", notifier)

    assert observer.call_count == 1
    changeset = observer.call_args.args[1]
    assert changeset["last_keypress"] == ("STAR", 11)
    assert changeset["function_key_leds"][0] is KeypadLedState.ON
    rx_msg("KC", "01111000000", notifier)
    assert observer.call_count == 2


def test_old_keypad_message_preserves_illumination(keypads, notifier):
    rx_msg("KC", "01002010000", notifier)
    previous = keypads[0].function_key_leds
    rx_msg("KC", "0111", notifier)
    assert keypads[0].function_key_leds == previous
    assert keypads[0].last_keypress == ("STAR", 11)


def test_invalid_illumination_is_rejected(keypads, notifier):
    with pytest.raises(ValueError, match="KeypadLedState"):
        rx_msg("KC", "01003010000", notifier)
    assert keypads[0].function_key_leds is None


def test_keypad_area_sync_queries_only_present_keypads(notifier):
    connection = Mock()
    keypads = Keypads(connection, notifier)
    rx_msg("KA", "1000300000000000", notifier)
    assert keypads[0].area == 0
    assert keypads[4].area == 2
    assert keypads[1].area == -1
    assert connection.send.call_args_list == [
        call(MessageEncode("08kc0100", "KC")),
        call(MessageEncode("08kc0500", "KC")),
    ]


def test_request_function_key_illumination(keypads):
    keypads[15].get_function_key_leds()
    keypads[15]._connection.send.assert_called_once_with(
        MessageEncode("08kc1600", "KC")
    )


@pytest.mark.parametrize("index", [-1, 16, True, "1"])
def test_invalid_keypad_illumination_request(index):
    with pytest.raises(ValueError):
        kc_encode(index)
