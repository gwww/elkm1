"""Shared decoding of Elk system trouble reports."""

from .const import SystemTrouble


def decode_system_troubles(
    system_trouble_status: str,
) -> tuple[dict[SystemTrouble, int | None], str]:
    """Return active trouble codes and the legacy display text."""

    def _get_status(
        condition: SystemTrouble, trouble: str, zone_encoded: bool = False
    ) -> None:
        if system_trouble_status[condition.value] != "0":
            if zone_encoded:
                zone = ord(system_trouble_status[condition.value]) - 0x30
                troubles[condition] = zone
                statuses.append(f"{trouble} zone {zone}")
            else:
                troubles[condition] = None
                statuses.append(trouble)

    troubles: dict[SystemTrouble, int | None] = {}
    statuses: list[str] = []
    _get_status(SystemTrouble.AC_FAIL, "AC Fail")
    _get_status(SystemTrouble.BOX_TAMPER, "Box Tamper", True)
    _get_status(SystemTrouble.FAIL_TO_COMMUNICATE, "Fail To Communicate")
    _get_status(SystemTrouble.EEPROM_MEMORY_ERROR, "EEProm Memory Error")
    _get_status(SystemTrouble.LOW_BATTERY_CONTROL, "Low Battery Control")
    _get_status(SystemTrouble.TRANSMITTER_LOW_BATTERY, "Transmitter Low Battery", True)
    _get_status(SystemTrouble.OVER_CURRENT, "Over Current")
    _get_status(SystemTrouble.TELEPHONE_FAULT, "Telephone Fault")
    _get_status(SystemTrouble.OUTPUT_2, "Output 2")
    _get_status(SystemTrouble.MISSING_KEYPAD, "Missing Keypad")
    _get_status(SystemTrouble.ZONE_EXPANDER, "Zone Expander")
    _get_status(SystemTrouble.OUTPUT_EXPANDER, "Output Expander")
    _get_status(SystemTrouble.ELKRP_REMOTE_ACCESS, "ELKRP Remote Access")
    _get_status(SystemTrouble.COMMON_AREA_NOT_ARMED, "Common Area Not Armed")
    _get_status(SystemTrouble.FLASH_MEMORY_ERROR, "Flash Memory Error")
    _get_status(SystemTrouble.SECURITY_ALERT, "Security Alert", True)
    _get_status(SystemTrouble.SERIAL_PORT_EXPANDER, "Serial Port Expander")
    _get_status(SystemTrouble.LOST_TRANSMITTER, "Lost Transmitter", True)
    _get_status(SystemTrouble.GE_SMOKE_CLEANME, "GE Smoke CleanMe")
    _get_status(SystemTrouble.ETHERNET, "Ethernet")
    _get_status(
        SystemTrouble.DISPLAY_MESSAGE_IN_KEYPAD_LINE_1,
        "Display Message In Keypad Line 1",
    )
    _get_status(
        SystemTrouble.DISPLAY_MESSAGE_IN_KEYPAD_LINE_2,
        "Display Message In Keypad Line 2",
    )
    _get_status(SystemTrouble.FIRE, "Fire", True)
    return troubles, ", ".join(statuses)
