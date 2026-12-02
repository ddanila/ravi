"""Bounded, non-media-writing initialization experiments; defaults stay unchanged."""

PROFILES = {
    "timeout-abort": {"DEVICE_ZERO_ONLY": 1, "TIMEOUT_ABORT": 1},
    "irq-timeout-abort": {"DEVICE_ZERO_ONLY": 1, "TIMEOUT_ABORT": 1, "ENABLE_IRQ": 1},
    "patient-timeout-abort": {
        "DEVICE_ZERO_ONLY": 1,
        "TIMEOUT_ABORT": 1,
        "ENABLE_IRQ": 1,
        "QUERY_WAIT_MULT": 60,
    },
    "quiet-timeout-abort": {
        "DEVICE_ZERO_ONLY": 1,
        "TIMEOUT_ABORT": 1,
        "ENABLE_IRQ": 1,
        "QUIET_SETTLE": 300000000,
    },
    "baseline": {},
    "device0": {"DEVICE_ZERO_ONLY": 1},
    "bios-handshake": {"STRICT_HANDSHAKE": 1, "DEVICE_ZERO_ONLY": 1},
    "settled-query": {"SETTLE_POLLS": 1000000, "DEVICE_ZERO_ONLY": 1},
    "bios-reset": {"HARD_RESET": 1, "BIOS_RESET_PULSE": 1},
    "bios-reset-query": {
        "HARD_RESET": 1,
        "BIOS_RESET_PULSE": 1,
        "RESET_THEN_QUERY": 1,
    },
    "bios-reset-strict-query": {
        "HARD_RESET": 1,
        "BIOS_RESET_PULSE": 1,
        "RESET_THEN_QUERY": 1,
        "STRICT_HANDSHAKE": 1,
    },
    "bios-reset-settled-query": {
        "HARD_RESET": 1,
        "BIOS_RESET_PULSE": 1,
        "RESET_THEN_QUERY": 1,
        "STRICT_HANDSHAKE": 1,
        "SETTLE_POLLS": 1000000,
    },
    "double-bios-reset-query": {
        "HARD_RESET": 1,
        "BIOS_RESET_PULSE": 1,
        "RESET_THEN_QUERY": 1,
        "RESET_COUNT": 2,
        "STRICT_HANDSHAKE": 1,
    },
    "hardware-soft-query": {
        "HARD_RESET": 1,
        "BIOS_RESET_PULSE": 1,
        "RESET_THEN_QUERY": 1,
        "RESET_COUNT": 2,
        "SECOND_SOFT_RESET": 1,
    },
    "burst8-query": {"TEMP_POS3": 0x1F, "DEVICE_ZERO_ONLY": 1},
    "fairness-query": {"TEMP_POS2": 0x55, "DEVICE_ZERO_ONLY": 1},
    "reference-pos-query": {
        "TEMP_POS2": 0x55,
        "TEMP_POS3": 0x1F,
        "DEVICE_ZERO_ONLY": 1,
    },
    "reference-pos-reset-query": {
        "TEMP_POS2": 0x55,
        "TEMP_POS3": 0x1F,
        "HARD_RESET": 1,
        "BIOS_RESET_PULSE": 1,
        "RESET_THEN_QUERY": 1,
        "STRICT_HANDSHAKE": 1,
    },
    "long-reset-query": {"HARD_RESET": 1, "RESET_THEN_QUERY": 1},
    "soft-reset-query": {"SOFT_RESET": 1, "RESET_THEN_QUERY": 1},
    "rom-dump": {"ROM_DUMP": 1, "TEMP_POS3": 0x27},
}

# Keep the original campaign's behavior. New diagnostic captures and long waits
# require an explicitly named profile.
DEFAULT_PROFILES = tuple(
    name
    for name, defs in PROFILES.items()
    if not defs.get("TIMEOUT_ABORT") and not defs.get("ROM_DUMP")
)


def definitions(profile):
    result = dict(PROFILES[profile])
    result["QUERY"] = int(profile not in ("bios-reset", "rom-dump"))
    if result.get("RESET_THEN_QUERY"):
        result["DEVICE_ZERO_ONLY"] = 1
    return result


def capture_outcome(data, response, profile):
    """Separate a safely captured command failure from successful drive geometry."""
    defs = definitions(profile)
    if len(data) != 194:
        return {"success": False, "capture_success": False}
    good = (
        data[6] == 0
        and data[191:194] == bytes([0x14, 0x27, 0])
        and (data[71] in (0, 1) or defs.get("ROM_DUMP") and data[71] == 255)
        and response == b"OK\r\n"
    )
    if defs.get("HARD_RESET") or defs.get("SOFT_RESET"):
        good = good and data[111] == 0
    result = {}
    if defs.get("TIMEOUT_ABORT"):
        result["timeout_abort_attempted"] = data[111] == 4
        result["abort_completed"] = data[151] == 0 and data[153] == 9
        result["late_completion"] = data[151] == 0 and data[153] in (1, 12)
        result["query_final_bsr"] = data[114] if data[111] == 4 else None
        result["irq14_mask"] = data[110] if defs.get("ENABLE_IRQ") else None
    if defs["QUERY"]:
        offset = 151 if defs.get("RESET_THEN_QUERY") else 111
        good = good and (
            data[offset] == 0
            or defs.get("TIMEOUT_ABORT")
            and data[offset] == 4
            and (result["abort_completed"] or result["late_completion"])
        )
        if not defs.get("DEVICE_ZERO_ONLY"):
            good = good and data[151] == 0
        result["device_configuration_success"] = bool(
            data[offset] == 0
            and data[offset + 2] == 1
            and data[offset + 4] == 6
            and data[offset + 6 : offset + 8] == b"\x09\x06"
        )
    result.update(success=bool(good), capture_success=bool(good))
    return result
