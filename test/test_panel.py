from unittest.mock import Mock

import pytest

from elkm1_lib.const import SystemTrouble
from elkm1_lib.message import decode, ss_decode
from elkm1_lib.notify import Notifier
from elkm1_lib.panel import Panel


def _report(panel, status):
    panel._ss_handler(**ss_decode(f"28SS{status}0000"))


def test_system_trouble_status_no_trouble():
    panel = Panel(Mock(), Mock())
    _report(panel, "0000000000000000000000000000000000")
    assert panel.system_trouble_status == ""
    assert panel.system_troubles == {}


def test_system_trouble_status_boolean_status():
    panel = Panel(Mock(), Mock())
    _report(panel, "1000000000000000000000000000000000")
    assert panel.system_trouble_status == "AC Fail"
    assert panel.system_troubles == {SystemTrouble.AC_FAIL: None}


def test_system_trouble_status_zone_trouble():
    panel = Panel(Mock(), Mock())
    _report(panel, "0900000000000000000000000000000000")
    assert panel.system_trouble_status == "Box Tamper zone 9"
    assert panel.system_troubles == {SystemTrouble.BOX_TAMPER: 9}


def test_system_trouble_status_last_trouble():
    panel = Panel(Mock(), Mock())
    _report(panel, "0000000000000000000000000000000005")
    assert panel.system_trouble_status == "Fire zone 5"
    assert panel.system_troubles == {SystemTrouble.FIRE: 5}


def test_system_trouble_status_multiple_troubles():
    panel = Panel(Mock(), Mock())
    _report(panel, "1700100000000000000000000000000000")
    assert (
        panel.system_trouble_status == "AC Fail, Box Tamper zone 7, Low Battery Control"
    )
    assert panel.system_troubles == {
        SystemTrouble.AC_FAIL: None,
        SystemTrouble.BOX_TAMPER: 7,
        SystemTrouble.LOW_BATTERY_CONTROL: None,
    }


@pytest.mark.parametrize("zone", [7, 107])
def test_system_troubles_zone_encoding(zone):
    panel = Panel(Mock(), Mock())
    status = list("0" * 34)
    status[5] = chr(0x30 + zone)
    status[20] = chr(0x30 + zone)
    _report(panel, "".join(status))
    assert panel.system_troubles == {
        SystemTrouble.TRANSMITTER_LOW_BATTERY: zone,
        SystemTrouble.LOST_TRANSMITTER: zone,
    }
    assert panel.system_trouble_status == (
        f"Transmitter Low Battery zone {zone}, Lost Transmitter zone {zone}"
    )


def test_system_troubles_notifications_and_clearing():
    panel = Panel(Mock(), Mock())
    observer = Mock()
    panel.add_callback(observer)

    _report(panel, "1000000000000000000000000000000000")
    observer.assert_called_once_with(
        panel,
        {
            "system_troubles": {SystemTrouble.AC_FAIL: None},
            "system_trouble_status": "AC Fail",
        },
    )

    _report(panel, "1000000000000000000000000000000000")
    assert observer.call_count == 1

    _report(panel, "0000000000000000000000000000000000")
    assert panel.system_troubles == {}
    assert panel.system_trouble_status == ""
    assert observer.call_count == 2
    observer.assert_called_with(
        panel, {"system_troubles": {}, "system_trouble_status": ""}
    )


@pytest.mark.parametrize(
    ("index", "condition", "label", "zone"),
    [
        (0, SystemTrouble.AC_FAIL, "AC Fail", None),
        (1, SystemTrouble.BOX_TAMPER, "Box Tamper", 9),
        (2, SystemTrouble.FAIL_TO_COMMUNICATE, "Fail To Communicate", None),
        (3, SystemTrouble.EEPROM_MEMORY_ERROR, "EEProm Memory Error", None),
        (4, SystemTrouble.LOW_BATTERY_CONTROL, "Low Battery Control", None),
        (5, SystemTrouble.TRANSMITTER_LOW_BATTERY, "Transmitter Low Battery", 9),
        (6, SystemTrouble.OVER_CURRENT, "Over Current", None),
        (7, SystemTrouble.TELEPHONE_FAULT, "Telephone Fault", None),
        (9, SystemTrouble.OUTPUT_2, "Output 2", None),
        (10, SystemTrouble.MISSING_KEYPAD, "Missing Keypad", None),
        (11, SystemTrouble.ZONE_EXPANDER, "Zone Expander", None),
        (12, SystemTrouble.OUTPUT_EXPANDER, "Output Expander", None),
        (14, SystemTrouble.ELKRP_REMOTE_ACCESS, "ELKRP Remote Access", None),
        (16, SystemTrouble.COMMON_AREA_NOT_ARMED, "Common Area Not Armed", None),
        (17, SystemTrouble.FLASH_MEMORY_ERROR, "Flash Memory Error", None),
        (18, SystemTrouble.SECURITY_ALERT, "Security Alert", 9),
        (19, SystemTrouble.SERIAL_PORT_EXPANDER, "Serial Port Expander", None),
        (20, SystemTrouble.LOST_TRANSMITTER, "Lost Transmitter", 9),
        (21, SystemTrouble.GE_SMOKE_CLEANME, "GE Smoke CleanMe", None),
        (22, SystemTrouble.ETHERNET, "Ethernet", None),
        (
            31,
            SystemTrouble.DISPLAY_MESSAGE_IN_KEYPAD_LINE_1,
            "Display Message In Keypad Line 1",
            None,
        ),
        (
            32,
            SystemTrouble.DISPLAY_MESSAGE_IN_KEYPAD_LINE_2,
            "Display Message In Keypad Line 2",
            None,
        ),
        (33, SystemTrouble.FIRE, "Fire", 9),
    ],
)
def test_system_trouble_legacy_mapping(index, condition, label, zone):
    panel = Panel(Mock(), Mock())
    status = list("0" * 34)
    status[index] = chr(0x30 + zone) if zone is not None else "1"
    _report(panel, "".join(status))
    assert panel.system_trouble_status == (
        f"{label} zone {zone}" if zone is not None else label
    )
    assert panel.system_troubles == {condition: zone}


def test_system_troubles_through_wire_decode_and_notifier():
    connection = Mock()
    notifier = Notifier()
    panel = Panel(connection, notifier)
    observer = Mock()
    panel.add_callback(observer)

    def receive(zone, ac_failed):
        status = list("0" * 34)
        status[0] = "1" if ac_failed else "0"
        status[5] = chr(0x30 + zone) if zone else "0"
        status[8] = "1"  # Reserved position: must not create a trouble.
        payload = "SS" + "".join(status) + "00"
        frame = f"{len(payload) + 2:02X}{payload}"
        frame += f"{-sum(map(ord, frame)) % 256:02X}"
        decoded = decode(frame)
        assert decoded is not None
        notifier.notify(*decoded)

    receive(7, True)
    assert panel.system_trouble_status == "AC Fail, Transmitter Low Battery zone 7"
    assert panel.system_troubles == {
        SystemTrouble.AC_FAIL: None,
        SystemTrouble.TRANSMITTER_LOW_BATTERY: 7,
    }
    assert observer.call_count == 1
    receive(7, True)
    assert observer.call_count == 1
    receive(9, False)
    assert panel.system_trouble_status == "Transmitter Low Battery zone 9"
    assert panel.system_troubles == {SystemTrouble.TRANSMITTER_LOW_BATTERY: 9}
    observer.assert_called_with(
        panel,
        {
            "system_troubles": {SystemTrouble.TRANSMITTER_LOW_BATTERY: 9},
            "system_trouble_status": "Transmitter Low Battery zone 9",
        },
    )
    assert observer.call_count == 2
    receive(0, False)
    assert panel.system_trouble_status == ""
    assert panel.system_troubles == {}
    assert observer.call_count == 3
    receive(0, False)
    assert observer.call_count == 3
    connection.send.assert_not_called()
