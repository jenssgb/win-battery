# 🔋 win-battery

Lightweight system tray app for monitoring battery levels of wireless peripherals on Windows — **no bloatware required**.

Reads battery status directly via HID++ protocol (Logitech), USB HID feature reports (Poly), and BLE advertisements (Apple AirPods). Replaces Logitech G HUB (~500 MB) and Logi Options+ (~300 MB) with a single ~46 MB Python process.

![Python](https://img.shields.io/badge/python-3.10+-blue)
![Platform](https://img.shields.io/badge/platform-Windows%2011-0078d4)
![License](https://img.shields.io/badge/license-MIT-green)

## Supported Devices

| Device | Protocol | Connection |
|--------|----------|------------|
| Logitech MX Keys | HID++ 2.0 | Bluetooth LE / Unifying |
| Logitech G502 LIGHTSPEED | HID++ 2.0 (Voltage) | Unifying / LIGHTSPEED Receiver |
| Poly Sync 20 | USB HID Feature Report | USB |
| AirPods Max / Pro / 3 | BLE Advertisement (Apple Proximity) | Bluetooth |

## Features

- 🖥️ **System Tray Icon** with battery percentage and color indicator (green/amber/red)
- 🔴 **Blinking warning** when any device drops below 20%
- 🔔 **Windows toast notification** on low battery
- 💤 **Sleep device caching** — devices stay visible even when in deep sleep
- ⚡ **Lightweight** — ~46 MB RAM, refreshes every 60 seconds
- 🚀 **Autostart** support via Windows Startup folder

## Screenshot

Hover over the tray icon to see all battery levels:

```
🔋 MX Keys: 100%
🔋 G502 (Unifying): 92%
🔋 Poly Sync 20: 92%
⚡ AirPods Max: 100%
```

## Installation

```powershell
# Clone the repo
git clone https://github.com/jenssgb/win-battery.git
cd win-battery

# Install dependencies
pip install -r requirements.txt

# Run the tray app (no console window)
pythonw battery_tray.py

# Or use the CLI version for a quick check
python logi_battery.py
```

## Autostart

To start automatically on login:

```powershell
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut("$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\BatteryTray.lnk")
$Shortcut.TargetPath = "pythonw"
$Shortcut.Arguments = "$PWD\battery_tray.py"
$Shortcut.WorkingDirectory = "$PWD"
$Shortcut.Save()
```

## Configuration

Edit the constants at the top of `battery_tray.py`:

```python
REFRESH_INTERVAL = 60            # seconds between battery reads
LOW_BATTERY_THRESHOLD = 20       # percent — triggers blinking + notification
BLINK_INTERVAL = 0.8             # seconds between blink frames
```

### Adding your own Logitech devices

If your device is connected via a Unifying or LIGHTSPEED receiver, update the `RECEIVER_DEVICE_NAMES` dict:

```python
RECEIVER_DEVICE_NAMES = {
    0xC539: {1: "G502 (Unifying)"},      # device index 1 on Unifying receiver
    0xC08D: {1: "G502 LIGHTSPEED"},      # device index 1 on LIGHTSPEED receiver
}
```

## How it works

| Device Type | Method |
|-------------|--------|
| Logitech (Unifying/LIGHTSPEED) | HID++ 2.0 protocol via `hidapi` — queries feature 0x1000 (BatteryLevelStatus), 0x1001 (BatteryVoltage), or 0x1004 (UnifiedBattery) |
| Logitech (BLE direct) | Same HID++ 2.0 via BLE vendor usage page 0xFF43 |
| Poly Sync 20 | USB HID feature report 0x05 on vendor page 0xFFA2 |
| AirPods | Passive BLE advertisement scan — decodes Apple Proximity Pairing messages (type 0x07) containing battery nibbles |

## Requirements

- Windows 10/11
- Python 3.10+
- Bluetooth adapter (for AirPods BLE scanning)
- USB connection for Logitech receivers and Poly

## License

MIT
