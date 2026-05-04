"""
Battery Tray - Lightweight system tray app showing Logitech & Poly battery levels.
Refreshes every 5 minutes. Hover over the tray icon to see all battery levels.

Usage: pythonw battery_tray.py   (no console window)
   or: python battery_tray.py    (with console for debugging)
"""

import threading
import time
import asyncio
import hid
from PIL import Image, ImageDraw, ImageFont
import pystray
from bleak import BleakScanner

# --- Battery reading (from logi_battery.py) ---

LOGITECH_VID = 0x046D
HIDPP_LONG_LEN = 20
FEATURE_BATTERY_LEVEL_STATUS = 0x1000
FEATURE_BATTERY_VOLTAGE = 0x1001
FEATURE_UNIFIED_BATTERY = 0x1004

KNOWN_DEVICES = {
    0xC539: "Unifying Receiver",
    0xC08D: "G502 LIGHTSPEED",
    0xB35B: "MX Keys",
}

# Device name overrides for receivers (determined by what's actually paired)
# The Unifying receiver hosts the G502 on device index 1
RECEIVER_DEVICE_NAMES = {
    0xC539: {1: "G502 (Unifying)"},
    0xC08D: {1: "G502 LIGHTSPEED"},
}

REFRESH_INTERVAL = 60  # seconds (1 minute for near-live updates)
LOW_BATTERY_THRESHOLD = 20  # percent - triggers warning
CRITICAL_BATTERY_THRESHOLD = 10  # percent - triggers urgent warning
BLINK_INTERVAL = 0.8  # seconds between blink frames


def read_response(device, expected_feat=None, timeout_ms=500):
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
        status_map = {0: "Entladen", 1: "Laden", 2: "Extern",
                      3: "Laden", 4: "Voll", 5: "Fehler", 7: "Laden"}
        if level > 0:
            return level, status_map.get(status_code, "")
    return None, None


def read_battery_voltage(device, device_idx, feature_index):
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
            pct = max(0, min(100, int((voltage - 3500) / 7)))
            status = "Laden" if (flags & 0x80) else "Entladen"
            return pct, status
    return None, None


def read_unified_battery(device, device_idx, feature_index):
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
        status_map = {0x00: "Entladen", 0x01: "Laden", 0x02: "Fast voll", 0x04: "Voll"}
        if level > 0:
            return level, status_map.get(status_bits, "")
    return None, None


def try_read_battery(dev_info, device_idx):
    try:
        h = hid.device()
        h.open_path(dev_info["path"])
        h.set_nonblocking(False)
    except OSError:
        return None, None

    while True:
        try:
            if not h.read(64, timeout_ms=50):
                break
        except OSError:
            break

    battery_level = None
    status = None

    try:
        idx = get_feature_index(h, device_idx, FEATURE_UNIFIED_BATTERY)
        if idx:
            battery_level, status = read_unified_battery(h, device_idx, idx)

        if battery_level is None:
            idx = get_feature_index(h, device_idx, FEATURE_BATTERY_LEVEL_STATUS)
            if idx:
                battery_level, status = read_battery_level_status(h, device_idx, idx)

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
                    status = "Laden" if status_byte == 0 else "Akku"
                    if level > 0:
                        return ("Poly Sync 20", level, status)
            except OSError:
                pass
    return None


def read_airpods_battery():
    """Read AirPods battery from BLE advertisements (Apple proximity pairing)."""
    APPLE_COMPANY_ID = 0x004C
    APPLE_MODELS = {
        0x0220: "AirPods",
        0x0F20: "AirPods 2",
        0x0E20: "AirPods Pro",
        0x0A20: "AirPods Max",
        0x1420: "AirPods 3",
        0x2420: "AirPods Pro 2",
    }

    result = None

    def callback(device, adv_data):
        nonlocal result
        if result:
            return
        if adv_data.manufacturer_data and APPLE_COMPANY_ID in adv_data.manufacturer_data:
            data = adv_data.manufacturer_data[APPLE_COMPANY_ID]
            if len(data) >= 10 and data[0] == 0x07:
                model = (data[3] << 8) | data[4]
                if model in APPLE_MODELS:
                    batt_raw = data[6] & 0x0F
                    if batt_raw != 0x0F and batt_raw > 0:
                        name = APPLE_MODELS[model]
                        level = batt_raw * 10
                        charging_flags = (data[7] >> 4) & 0x0F
                        status = "Laden" if charging_flags & 0x01 else "Akku"
                        result = (name, level, status)

    async def scan():
        scanner = BleakScanner(detection_callback=callback)
        await scanner.start()
        await asyncio.sleep(8)
        await scanner.stop()

    try:
        loop = asyncio.new_event_loop()
        loop.run_until_complete(scan())
        loop.close()
    except Exception:
        pass

    return result


def get_all_batteries():
    """Read all device batteries and return list of (name, level, status)."""
    results = []

    # Logitech devices
    devices = []
    for dev in hid.enumerate(LOGITECH_VID):
        usage_page = dev.get("usage_page", 0)
        usage = dev.get("usage", 0)
        if usage_page in (0xFF00, 0xFF43) and usage in (0x0001, 0x0002, 0x0202):
            devices.append(dev)

    seen = set()
    for dev_info in devices:
        pid = dev_info.get("product_id", 0)
        usage_page = dev_info.get("usage_page", 0)
        usage = dev_info.get("usage", 0)

        if usage_page == 0xFF43:
            key = ("ble", pid)
            if key in seen:
                continue
            seen.add(key)
            name = KNOWN_DEVICES.get(pid, f"Logitech {pid:04X}")
            for didx in (0x00, 0x01):
                level, status = try_read_battery(dev_info, didx)
                if level and level > 0:
                    results.append((name, level, status))
                    break

        elif usage_page == 0xFF00 and usage == 0x0002:
            receiver_key = ("receiver", pid)
            if receiver_key in seen:
                continue
            for dev_idx in range(1, 7):
                level, status = try_read_battery(dev_info, dev_idx)
                if level and level > 0:
                    name_map = RECEIVER_DEVICE_NAMES.get(pid, {})
                    name = name_map.get(dev_idx, KNOWN_DEVICES.get(pid, f"Logitech {pid:04X}"))
                    results.append((name, level, status))
                    seen.add(receiver_key)
                    break

    # Poly
    poly = read_poly_battery()
    if poly:
        results.append(poly)

    # AirPods (via BLE advertisement scan)
    airpods = read_airpods_battery()
    if airpods:
        results.append(airpods)

    return results


# --- Tray Icon ---

def create_icon_image(min_level, blink_on=True):
    """Create a 64x64 battery icon with the lowest battery percentage."""
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Color based on level
    if min_level > 60:
        color = (76, 175, 80)       # green
    elif min_level > 20:
        color = (255, 193, 7)       # amber
    else:
        color = (244, 67, 54)       # red

    # Blinking: alternate between red icon and dimmed/empty icon
    if min_level <= LOW_BATTERY_THRESHOLD and not blink_on:
        color = (80, 80, 80)        # dim gray when "off" phase

    # Draw battery body
    draw.rounded_rectangle([4, 16, 56, 56], radius=4, outline=color, width=3)
    # Battery tip
    draw.rectangle([22, 10, 42, 16], fill=color)
    # Fill level
    fill_height = int((56 - 20) * min_level / 100)
    if fill_height > 0 and blink_on:
        draw.rectangle([8, 52 - fill_height, 52, 52], fill=color)

    # Draw percentage text
    try:
        font = ImageFont.truetype("segoeui.ttf", 20)
    except OSError:
        font = ImageFont.load_default()
    text = f"{min_level}"
    text_color = "white" if blink_on else (180, 180, 180)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(((size - tw) / 2, (size - th) / 2 + 4), text, fill=text_color, font=font)

    return img


def build_tooltip(batteries):
    """Build tooltip string from battery readings."""
    if not batteries:
        return "🔋 Keine Geräte gefunden"
    lines = []
    for name, level, status in batteries:
        indicator = "⚡" if "Laden" in (status or "") else "🔋"
        lines.append(f"{indicator} {name}: {level}%")
    return "\n".join(lines)


def send_notification(title, message):
    """Send a Windows toast notification via the tray icon."""
    # Will be called with icon.notify() from the BatteryTray class
    pass


class BatteryTray:
    def __init__(self):
        self.batteries = []
        self.last_known = {}  # cache: name -> (level, status) for sleeping devices
        self.icon = None
        self.running = True
        self.blink_on = True
        self.blink_active = False
        self.notified_devices = set()  # track which devices already got a warning

    def refresh(self):
        """Refresh battery data and update icon."""
        fresh = get_all_batteries()

        # Update cache with fresh readings
        for name, level, status in fresh:
            self.last_known[name] = (level, status)

        # Merge: use fresh data + fill in cached data for sleeping devices
        seen_names = {name for name, _, _ in fresh}
        self.batteries = list(fresh)
        for name, (level, status) in self.last_known.items():
            if name not in seen_names:
                self.batteries.append((name, level, f"{status} (💤)"))

        if self.batteries:
            min_level = min(b[1] for b in self.batteries)
        else:
            min_level = 0

        # Check for low battery warnings
        low_devices = [(n, l, s) for n, l, s in self.batteries
                       if l <= LOW_BATTERY_THRESHOLD and "Laden" not in (s or "")]

        if low_devices:
            self.blink_active = True
            # Send notification for newly-low devices
            for name, level, status in low_devices:
                if name not in self.notified_devices:
                    self.notified_devices.add(name)
                    if self.icon:
                        self.icon.notify(
                            f"{name}: {level}% – Bitte Ladekabel anschließen!",
                            "🪫 Akku niedrig"
                        )
        else:
            self.blink_active = False
            self.notified_devices.clear()

        if self.icon:
            self.icon.icon = create_icon_image(min_level, blink_on=True)
            self.icon.title = build_tooltip(self.batteries)

    def blink_loop(self):
        """Background thread: blink icon when battery is low."""
        while self.running:
            if self.blink_active and self.icon:
                self.blink_on = not self.blink_on
                min_level = min((b[1] for b in self.batteries), default=0)
                self.icon.icon = create_icon_image(min_level, blink_on=self.blink_on)
            elif self.icon and not self.blink_on:
                # Ensure icon is solid when not blinking
                self.blink_on = True
                min_level = min((b[1] for b in self.batteries), default=0)
                self.icon.icon = create_icon_image(min_level, blink_on=True)
            time.sleep(BLINK_INTERVAL)

    def refresh_loop(self):
        """Background thread: refresh batteries periodically."""
        while self.running:
            try:
                self.refresh()
            except Exception:
                pass
            time.sleep(REFRESH_INTERVAL)

    def on_refresh(self, icon, item):
        """Menu action: manual refresh."""
        self.refresh()

    def on_quit(self, icon, item):
        """Menu action: quit."""
        self.running = False
        icon.stop()

    def run(self):
        """Start the tray icon."""
        # Initial read
        self.batteries = get_all_batteries()
        min_level = min((b[1] for b in self.batteries), default=0)

        menu = pystray.Menu(
            pystray.MenuItem("Aktualisieren", self.on_refresh),
            pystray.MenuItem("Beenden", self.on_quit),
        )

        self.icon = pystray.Icon(
            name="battery_tray",
            icon=create_icon_image(min_level),
            title=build_tooltip(self.batteries),
            menu=menu,
        )

        # Start background threads
        refresh_thread = threading.Thread(target=self.refresh_loop, daemon=True)
        refresh_thread.start()
        blink_thread = threading.Thread(target=self.blink_loop, daemon=True)
        blink_thread.start()

        self.icon.run()


if __name__ == "__main__":
    tray = BatteryTray()
    tray.run()
