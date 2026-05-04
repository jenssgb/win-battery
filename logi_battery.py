"""
Logitech HID++ Battery Level Reader
Reads battery percentage from Logitech devices via HID++ protocol.
No Logitech G HUB or Options+ required.

Usage: python logi_battery.py
"""

import hid
import time

LOGITECH_VID = 0x046D

# HID++ message lengths
HIDPP_LONG_LEN = 20

# HID++ 2.0 feature IDs
FEATURE_BATTERY_LEVEL_STATUS = 0x1000
FEATURE_BATTERY_VOLTAGE = 0x1001
FEATURE_UNIFIED_BATTERY = 0x1004

# Known devices
KNOWN_DEVICES = {
    0xC539: "Unifying Receiver",
    0xC08D: "G502 LIGHTSPEED",
    0xB35B: "MX Keys",
}

# Device name overrides for receivers (determined by what's actually paired)
RECEIVER_DEVICE_NAMES = {
    0xC539: {1: "G502 (Unifying)"},
    0xC08D: {1: "G502 LIGHTSPEED"},
}


def find_hidpp_devices():
    """Find Logitech HID++ endpoints."""
    devices = []
    for dev in hid.enumerate(LOGITECH_VID):
        usage_page = dev.get("usage_page", 0)
        usage = dev.get("usage", 0)
        if usage_page in (0xFF00, 0xFF43) and usage in (0x0001, 0x0002, 0x0202):
            devices.append(dev)
    return devices


def read_response(device, expected_feat=None, timeout_ms=500):
    """Read a HID++ response, optionally filtering by feature index."""
    for _ in range(10):
        try:
            resp = device.read(64, timeout_ms=timeout_ms)
        except OSError:
            return None
        if not resp:
            return None
        if expected_feat is None or (len(resp) > 2 and resp[2] == expected_feat):
            return list(resp)
    return None


def get_feature_index(device, device_idx, feature_id):
    """Get the feature index for a HID++ 2.0 feature via IRoot.getFeature."""
    msg = [0x11, device_idx, 0x00, 0x00,
           (feature_id >> 8) & 0xFF, feature_id & 0xFF]
    msg += [0x00] * (HIDPP_LONG_LEN - len(msg))
    try:
        device.write(bytes(msg))
        time.sleep(0.05)
    except OSError:
        return None
    resp = read_response(device, expected_feat=0x00)
    if resp and len(resp) >= 5 and resp[4] != 0:
        return resp[4]
    return None


def read_battery_level_status(device, device_idx, feature_index):
    """Read BatteryLevelStatus (0x1000) function 0."""
    msg = [0x11, device_idx, feature_index, 0x00] + [0x00] * 16
    try:
        device.write(bytes(msg))
        time.sleep(0.05)
    except OSError:
        return None, None
    resp = read_response(device, expected_feat=feature_index)
    if resp and len(resp) >= 7:
        level = resp[4]
        status_code = resp[6]
        status_map = {0: "Entladen", 1: "Wird geladen", 2: "Extern",
                      3: "Langsam laden", 4: "Voll geladen", 5: "Fehler", 7: "Langsam laden"}
        if level > 0:
            return level, status_map.get(status_code, f"Status {status_code}")
    return None, None


def read_battery_voltage(device, device_idx, feature_index):
    """Read BatteryVoltage (0x1001) function 0."""
    msg = [0x11, device_idx, feature_index, 0x00] + [0x00] * 16
    try:
        device.write(bytes(msg))
        time.sleep(0.05)
    except OSError:
        return None, None
    resp = read_response(device, expected_feat=feature_index)
    if resp and len(resp) >= 7:
        voltage = (resp[4] << 8) | resp[5]
        flags = resp[6]
        if voltage > 0:
            # Li-Ion estimate: 3500mV=0%, 4200mV=100%
            pct = max(0, min(100, int((voltage - 3500) / 7)))
            charging = "Wird geladen" if (flags & 0x80) else "Entladen"
            return pct, f"{charging} ({voltage}mV)"
    return None, None


def read_unified_battery(device, device_idx, feature_index):
    """Read UnifiedBattery (0x1004) function 1 (get_status)."""
    msg = [0x11, device_idx, feature_index, 0x10] + [0x00] * 16
    try:
        device.write(bytes(msg))
        time.sleep(0.05)
    except OSError:
        return None, None
    resp = read_response(device, expected_feat=feature_index)
    if resp and len(resp) >= 7:
        level = resp[4]
        status_bits = resp[6]
        status_map = {0x00: "Entladen", 0x01: "Wird geladen",
                      0x02: "Fast voll", 0x04: "Voll geladen"}
        if level > 0:
            return level, status_map.get(status_bits, f"Status {status_bits:#04x}")
    return None, None


def try_read_battery(dev_info, device_idx):
    """Try all battery reading methods on a device."""
    try:
        h = hid.device()
        h.open_path(dev_info["path"])
        h.set_nonblocking(False)
    except OSError:
        return None, None

    # Flush pending data
    while True:
        try:
            if not h.read(64, timeout_ms=50):
                break
        except OSError:
            break

    battery_level = None
    status = None

    try:
        # Try UnifiedBattery (0x1004)
        idx = get_feature_index(h, device_idx, FEATURE_UNIFIED_BATTERY)
        if idx:
            battery_level, status = read_unified_battery(h, device_idx, idx)

        # Try BatteryLevelStatus (0x1000)
        if battery_level is None:
            idx = get_feature_index(h, device_idx, FEATURE_BATTERY_LEVEL_STATUS)
            if idx:
                battery_level, status = read_battery_level_status(h, device_idx, idx)

        # Try BatteryVoltage (0x1001)
        if battery_level is None:
            idx = get_feature_index(h, device_idx, FEATURE_BATTERY_VOLTAGE)
            if idx:
                battery_level, status = read_battery_voltage(h, device_idx, idx)
    except Exception:
        pass
    finally:
        h.close()

    return battery_level, status


def read_poly_battery():
    """Read battery from Poly Sync 20 via vendor HID feature report."""
    POLY_VID = 0x047F
    devs = hid.enumerate(POLY_VID)

    for d in devs:
        if d.get("usage_page") == 0xFFA2:
            try:
                h = hid.device()
                h.open_path(d["path"])
                h.set_nonblocking(False)
                data = h.get_feature_report(0x05, 64)
                h.close()
                if data and len(data) >= 3:
                    level = data[1]
                    status_byte = data[2]
                    status = "Wird geladen" if status_byte == 0 else "Akkubetrieb"
                    if level > 0:
                        return ("Poly Sync 20", level, status)
            except OSError:
                pass
    return None


def scan_and_report():
    """Scan all Logitech and Poly devices and report battery levels."""
    print("🔍 Suche HID++ / Poly Geräte...\n")

    devices = find_hidpp_devices()
    if not devices:
        print("❌ Keine Logitech HID++ Geräte gefunden.")
        return

    results = []
    seen = set()

    for dev_info in devices:
        pid = dev_info.get("product_id", 0)
        usage = dev_info.get("usage", 0)
        usage_page = dev_info.get("usage_page", 0)

        # BLE direct devices (MX Keys): vendor page 0xFF43
        if usage_page == 0xFF43:
            key = ("ble", pid)
            if key in seen:
                continue
            seen.add(key)
            name = KNOWN_DEVICES.get(pid, dev_info.get("product_string", f"PID {pid:04X}"))
            # Try device_idx 0x00 and 0x01
            for didx in (0x00, 0x01):
                level, status = try_read_battery(dev_info, didx)
                if level and level > 0:
                    results.append((f"{name} (BLE)", level, status))
                    break

        # Receivers (Unifying, LIGHTSPEED): usage_page 0xFF00, usage 0x0002 (long)
        elif usage_page == 0xFF00 and usage == 0x0002:
            receiver_key = ("receiver", pid)
            if receiver_key in seen:
                continue
            for dev_idx in range(1, 7):
                level, status = try_read_battery(dev_info, dev_idx)
                if level and level > 0:
                    name_map = RECEIVER_DEVICE_NAMES.get(pid, {})
                    name = name_map.get(dev_idx, KNOWN_DEVICES.get(pid, f"Logitech (PID {pid:04X})"))
                    results.append((f"{name}", level, status))
                    seen.add(receiver_key)
                    break

    print(f"{'Gerät':<30} {'Akku':<8} {'Status'}")
    print("─" * 58)

    # Add Poly Sync 20
    poly = read_poly_battery()
    if poly:
        results.append(poly)

    if results:
        for name, level, status in results:
            bar = "█" * (level // 10) + "░" * (10 - level // 10)
            emoji = "🔋" if level > 20 else "🪫"
            print(f"{name:<30} {emoji} {level:>3}%  {bar}  {status}")
    else:
        print("⚠️  Keine Akkudaten empfangen.")
        print()
        print("Tipps:")
        print("  • Bewege Maus / drücke Taste, dann erneut versuchen")
        print("  • Als Administrator ausführen")
        print("  • Geräte evtl. im Tiefschlaf (nicht per USB geladen)")


if __name__ == "__main__":
    scan_and_report()
