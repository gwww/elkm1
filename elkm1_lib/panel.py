"""Definition of an ElkM1 Area"""

import datetime as dt
import time
from typing import Any

from .connection import Connection
from .const import ElkRPStatus, SystemTrouble
from .elements import Element
from .message import lw_encode, rw_encode, sp_encode, ss_encode, sw_encode, vn_encode
from .notify import Notifier


class Panel(Element):
    """Class representing the overall Elk panel"""

    def __init__(self, connection: Connection, notifier: Notifier) -> None:
        super().__init__(0, connection, notifier)
        self.real_time_clock = None
        self.elkm1_version = None
        self.xep_version = None
        self.remote_programming_status = 0
        self.system_trouble_status = ""
        # Active conditions; zone-encoded values stay one-based to match the text.
        self.system_troubles: dict[SystemTrouble, int | None] = {}
        self.temperature_units = None
        self.user_code_length = None
        self._configured = True
        self.setattr("name", "ElkM1", True)

        notifier.attach("VN", self._vn_handler)
        notifier.attach("XK", self._xk_handler)
        notifier.attach("RR", self._xk_handler)  # RR/XK use same handler
        notifier.attach("RP", self._rp_handler)
        notifier.attach("SS", self._ss_handler)
        notifier.attach("UA", self._ua_handler)

    def sync(self) -> None:
        """Retrieve panel information from ElkM1"""
        self._connection.send(vn_encode())
        self._connection.send(lw_encode())
        self._connection.send(ss_encode())
        # Don't sync UA from here as it is used as a "sync complete" marker

    def speak_word(self, word: int) -> None:
        """(Helper) Speak word."""
        self._connection.send(sw_encode(word))

    def speak_phrase(self, phrase: int) -> None:
        """(Helper) Speak phrase."""
        self._connection.send(sp_encode(phrase))

    def set_time(self, datetime: dt.datetime | None = None) -> None:
        """(Helper) Set the time given a datetime."""
        if datetime is None:
            struct_time = time.localtime()
            datetime = dt.datetime(*struct_time[:6])
        self._connection.send(rw_encode(datetime))

    def _vn_handler(self, elkm1_version: str, xep_version: str) -> None:
        self.setattr("elkm1_version", elkm1_version, False)
        self.setattr("xep_version", xep_version, True)

    def _xk_handler(self, real_time_clock: str) -> None:
        self.setattr("real_time_clock", real_time_clock, True)

    def _ss_handler(self, system_troubles: list[int | bool | None]) -> None:
        labels = {
            SystemTrouble.AC_FAIL: "AC Fail",
            SystemTrouble.BOX_TAMPER: "Box Tamper",
            SystemTrouble.FAIL_TO_COMMUNICATE: "Fail To Communicate",
            SystemTrouble.EEPROM_MEMORY_ERROR: "EEProm Memory Error",
            SystemTrouble.LOW_BATTERY_CONTROL: "Low Battery Control",
            SystemTrouble.TRANSMITTER_LOW_BATTERY: "Transmitter Low Battery",
            SystemTrouble.OVER_CURRENT: "Over Current",
            SystemTrouble.TELEPHONE_FAULT: "Telephone Fault",
            SystemTrouble.OUTPUT_2: "Output 2",
            SystemTrouble.MISSING_KEYPAD: "Missing Keypad",
            SystemTrouble.ZONE_EXPANDER: "Zone Expander",
            SystemTrouble.OUTPUT_EXPANDER: "Output Expander",
            SystemTrouble.ELKRP_REMOTE_ACCESS: "ELKRP Remote Access",
            SystemTrouble.COMMON_AREA_NOT_ARMED: "Common Area Not Armed",
            SystemTrouble.FLASH_MEMORY_ERROR: "Flash Memory Error",
            SystemTrouble.SECURITY_ALERT: "Security Alert",
            SystemTrouble.SERIAL_PORT_EXPANDER: "Serial Port Expander",
            SystemTrouble.LOST_TRANSMITTER: "Lost Transmitter",
            SystemTrouble.GE_SMOKE_CLEANME: "GE Smoke CleanMe",
            SystemTrouble.ETHERNET: "Ethernet",
            SystemTrouble.DISPLAY_MESSAGE_IN_KEYPAD_LINE_1: (
                "Display Message In Keypad Line 1"
            ),
            SystemTrouble.DISPLAY_MESSAGE_IN_KEYPAD_LINE_2: (
                "Display Message In Keypad Line 2"
            ),
            SystemTrouble.FIRE: "Fire",
        }
        troubles: dict[SystemTrouble, int | None] = {}
        statuses: list[str] = []
        for condition, label in labels.items():
            value = system_troubles[condition.value]
            if value is None:
                continue
            if value is True:
                troubles[condition] = None
                statuses.append(label)
            else:
                troubles[condition] = value
                statuses.append(f"{label} zone {value}")
        self.setattr("system_troubles", troubles, False)
        self.setattr("system_trouble_status", ", ".join(statuses), True)

    def _rp_handler(self, remote_programming_status: ElkRPStatus) -> None:
        if remote_programming_status == ElkRPStatus.DISCONNECTED:
            self._connection.resume()
        else:
            self._connection.pause()
        self.setattr("remote_programming_status", remote_programming_status, True)

    def _ua_handler(self, **kwargs: dict[str, Any]) -> None:
        self.setattr("user_code_length", kwargs["user_code_length"], False)
        self.setattr("temperature_units", kwargs["temperature_units"], True)
