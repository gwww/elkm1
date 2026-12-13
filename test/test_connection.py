import asyncio

from elkm1_lib.connection import Connection
from elkm1_lib.const import KeypadLedState
from elkm1_lib.keypads import Keypads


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
