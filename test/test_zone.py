from unittest.mock import Mock

import pytest

from elkm1_lib.const import (
    SystemTrouble,
    ZoneLogicalStatus,
    ZonePhysicalStatus,
    ZoneType,
)
from elkm1_lib.panel import Panel
from elkm1_lib.zones import Zones

from .util import rx_msg


@pytest.fixture
def zones(notifier):
    return Zones(Mock(), notifier)


def test_zone_change(zones, notifier):
    rx_msg("ZC", "001B", notifier)
    zone = zones[0]
    assert zone.logical_status == ZoneLogicalStatus.VIOLATED
    assert zone.physical_status == ZonePhysicalStatus.SHORT


def test_bad_zone_change_length(notifier):
    with pytest.raises(ValueError):
        rx_msg("ZC", "001", notifier)


def test_zone_definition(zones, notifier):
    rx_msg("ZD", f"1111@00Q{'0' * 200}", notifier)
    assert zones[0].definition == ZoneType.BURGLAR_ENTRY_EXIT_1
    assert zones[4].definition == ZoneType.NON_ALARM
    assert zones[5].definition == ZoneType.DISABLED
    assert zones[7].definition == ZoneType.TEMPERATURE


def test_zone_alarm_state(zones, notifier):
    rx_msg("AZ", f"05:A0000{'0' * 200}", notifier)
    assert zones[0].triggered_alarm is False
    assert zones[1].triggered_alarm is True
    assert zones[2].triggered_alarm is True
    assert zones[3].triggered_alarm is True


def test_zone_voltage(zones, notifier):
    rx_msg("ZV", "123072", notifier)
    assert zones[122].voltage == pytest.approx(7.2)


def test_zone_system_troubles_snapshot_and_callbacks(zones, notifier):
    panel = Panel(Mock(), notifier)
    zone_a, zone_b = zones[0], zones[106]
    callback_a, callback_b = Mock(), Mock()
    zone_a.add_callback(callback_a)
    zone_b.add_callback(callback_b)

    def receive(conditions):
        status = list("0" * 34)
        for condition, zone_number in conditions.items():
            status[condition.value] = (
                "1" if zone_number is None else chr(0x30 + zone_number)
            )
        rx_msg("SS", "".join(status), notifier)

    assert zone_a.system_troubles == []
    assert zone_b.system_troubles == []
    receive(
        {
            SystemTrouble.AC_FAIL: None,
            SystemTrouble.BOX_TAMPER: 1,
            SystemTrouble.TRANSMITTER_LOW_BATTERY: 1,
            SystemTrouble.SECURITY_ALERT: 1,
            SystemTrouble.LOST_TRANSMITTER: 107,
            SystemTrouble.FIRE: 107,
        }
    )
    assert zone_a.system_troubles == [
        SystemTrouble.BOX_TAMPER,
        SystemTrouble.TRANSMITTER_LOW_BATTERY,
        SystemTrouble.SECURITY_ALERT,
    ]
    assert zone_b.system_troubles == [
        SystemTrouble.LOST_TRANSMITTER,
        SystemTrouble.FIRE,
    ]
    assert zones[1].system_troubles == []
    callback_a.assert_called_once_with(
        zone_a, {"system_troubles": zone_a.system_troubles}
    )
    callback_b.assert_called_once_with(
        zone_b, {"system_troubles": zone_b.system_troubles}
    )
    assert panel.system_trouble_status == (
        "AC Fail, Box Tamper zone 1, Transmitter Low Battery zone 1, "
        "Security Alert zone 1, Lost Transmitter zone 107, Fire zone 107"
    )

    # Multiple reports may be identical; update only the affected zones.
    receive(
        {
            SystemTrouble.AC_FAIL: None,
            SystemTrouble.BOX_TAMPER: 1,
            SystemTrouble.TRANSMITTER_LOW_BATTERY: 1,
            SystemTrouble.SECURITY_ALERT: 1,
            SystemTrouble.LOST_TRANSMITTER: 107,
            SystemTrouble.FIRE: 107,
        }
    )
    assert callback_a.call_count == callback_b.call_count == 1

    # One condition clears; the other moves to the second zone.
    receive({SystemTrouble.BOX_TAMPER: 1, SystemTrouble.TRANSMITTER_LOW_BATTERY: 107})
    assert zone_a.system_troubles == [SystemTrouble.BOX_TAMPER]
    assert zone_b.system_troubles == [SystemTrouble.TRANSMITTER_LOW_BATTERY]
    assert callback_a.call_count == callback_b.call_count == 2

    receive({SystemTrouble.AC_FAIL: None})
    assert zone_a.system_troubles == zone_b.system_troubles == []
    assert callback_a.call_count == callback_b.call_count == 3
    assert panel.system_trouble_status == "AC Fail"
    receive({})
    assert callback_a.call_count == callback_b.call_count == 3
    assert panel.system_trouble_status == ""
    assert all(zone.system_troubles == [] for zone in zones.elements)


@pytest.mark.parametrize("zone_number", [1, 208])
def test_zone_system_troubles_boundary(zones, notifier, zone_number):
    status = list("0" * 34)
    status[SystemTrouble.BOX_TAMPER.value] = chr(0x30 + zone_number)
    rx_msg("SS", "".join(status), notifier)
    assert zones[zone_number - 1].system_troubles == [SystemTrouble.BOX_TAMPER]
    assert sum(bool(zone.system_troubles) for zone in zones.elements) == 1


def test_zone_system_troubles_invalid_zone_does_not_wrap(zones, notifier):
    status = list("0" * 34)
    status[SystemTrouble.BOX_TAMPER.value] = "/"
    # Out-of-range values must not alias a valid zone.
    status[SystemTrouble.FIRE.value] = chr(0x30 + 209)
    rx_msg("SS", "".join(status), notifier)
    assert all(zone.system_troubles == [] for zone in zones.elements)


def test_zone_system_trouble_moves_reported_zone_one_to_four(zones, notifier):
    panel = Panel(Mock(), notifier)
    first, fourth = zones[0], zones[3]
    first_observer, fourth_observer, panel_observer = Mock(), Mock(), Mock()
    first.add_callback(first_observer)
    fourth.add_callback(fourth_observer)
    panel.add_callback(panel_observer)

    def receive(box_tamper_zone):
        status = list("0" * 34)
        status[0] = "1"  # Panel trouble, not zone 1.
        status[1] = chr(0x30 + box_tamper_zone)
        status[5] = "1"  # An independent zone 1 trouble persists.
        rx_msg("SS", "".join(status), notifier)

    receive(1)
    assert first.system_troubles == [
        SystemTrouble.BOX_TAMPER,
        SystemTrouble.TRANSMITTER_LOW_BATTERY,
    ]
    assert fourth.system_troubles == []
    assert panel.system_trouble_status == (
        "AC Fail, Box Tamper zone 1, Transmitter Low Battery zone 1"
    )
    first_observer.assert_called_once()
    fourth_observer.assert_not_called()
    panel_observer.assert_called_once_with(
        panel, {"system_trouble_status": panel.system_trouble_status}
    )

    receive(4)
    assert first.system_troubles == [SystemTrouble.TRANSMITTER_LOW_BATTERY]
    assert fourth.system_troubles == [SystemTrouble.BOX_TAMPER]
    assert first_observer.call_count == panel_observer.call_count == 2
    fourth_observer.assert_called_once_with(
        fourth, {"system_troubles": [SystemTrouble.BOX_TAMPER]}
    )
    assert panel.system_trouble_status == (
        "AC Fail, Box Tamper zone 4, Transmitter Low Battery zone 1"
    )
    receive(4)
    assert first_observer.call_count == panel_observer.call_count == 2
    assert fourth_observer.call_count == 1

    receive(0)
    assert first.system_troubles == [SystemTrouble.TRANSMITTER_LOW_BATTERY]
    assert fourth.system_troubles == []
    assert first_observer.call_count == 2
    assert fourth_observer.call_count == 2
    fourth_observer.assert_called_with(fourth, {"system_troubles": []})
    assert panel.system_trouble_status == "AC Fail, Transmitter Low Battery zone 1"
    assert panel_observer.call_count == 3


def test_zone_system_troubles_invalid_report_preserves_legacy_status(zones, notifier):
    panel = Panel(Mock(), notifier)
    status = list("0" * 34)
    status[1] = "1"
    rx_msg("SS", "".join(status), notifier)
    assert zones[0].system_troubles == [SystemTrouble.BOX_TAMPER]
    status[1] = "/"  # -1: malformed, not a valid zone.
    status[33] = chr(0x30 + 209)  # Too large.
    rx_msg("SS", "".join(status), notifier)
    assert all(zone.system_troubles == [] for zone in zones.elements)
    assert panel.system_trouble_status == "Box Tamper zone -1, Fire zone 209"
