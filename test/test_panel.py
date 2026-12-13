from unittest.mock import Mock

import pytest

from elkm1_lib.const import SystemTrouble
from elkm1_lib.panel import Panel


def test_system_trouble_status_no_trouble():
    panel = Panel(Mock(), Mock())
    panel._ss_handler("0000000000000000000000000000000000")
    assert panel.system_trouble_status == ""
    assert panel.system_troubles == {}


def test_system_trouble_status_boolean_status():
    panel = Panel(Mock(), Mock())
    panel._ss_handler("1000000000000000000000000000000000")
    assert panel.system_trouble_status == "AC Fail"
    assert panel.system_troubles == {SystemTrouble.AC_FAIL: None}


def test_system_trouble_status_zone_trouble():
    panel = Panel(Mock(), Mock())
    panel._ss_handler("0900000000000000000000000000000000")
    assert panel.system_trouble_status == "Box Tamper zone 9"
    assert panel.system_troubles == {SystemTrouble.BOX_TAMPER: 9}


def test_system_trouble_status_last_trouble():
    panel = Panel(Mock(), Mock())
    panel._ss_handler("0000000000000000000000000000000005")
    assert panel.system_trouble_status == "Fire zone 5"
    assert panel.system_troubles == {SystemTrouble.FIRE: 5}


def test_system_trouble_status_multiple_troubles():
    panel = Panel(Mock(), Mock())
    panel._ss_handler("1700100000000000000000000000000000")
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
    panel._ss_handler("".join(status))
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

    panel._ss_handler("1000000000000000000000000000000000")
    observer.assert_called_once_with(
        panel,
        {
            "system_troubles": {SystemTrouble.AC_FAIL: None},
            "system_trouble_status": "AC Fail",
        },
    )

    panel._ss_handler("1000000000000000000000000000000000")
    assert observer.call_count == 1

    panel._ss_handler("0000000000000000000000000000000000")
    assert panel.system_troubles == {}
    assert panel.system_trouble_status == ""
    assert observer.call_count == 2
    observer.assert_called_with(
        panel, {"system_troubles": {}, "system_trouble_status": ""}
    )
