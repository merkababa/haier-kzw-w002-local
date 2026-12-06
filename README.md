# Haier KZW-W002 Local Control for Home Assistant

Custom integration for local control of Haier Air Conditioners using legacy factory Wi-Fi modules. Bypasses the SmartAir2 cloud and works entirely over the local network.

## Supported Hardware
Verified and tested with:
- AC Model: Haier HSU-09HNH103/R2 (Lightera series, On/Off type)
- Wi-Fi Module: MK-QTWIFI-03 / LS20160119
- Part Number: 0011800292M (KZW-W002)
- Firmware Version: G_1.0.00 / e_1.2.03

## Features
- Zero Cloud: 100% offline local network control.
- Full Control: Power, Target Temp, Fan Speed, Operation Modes (Cool, Heat, Dry, Fan, Auto).
- Swing: Vertical swing support.
- Python 3.14 compatible: Thread-safe implementation for modern HA Core (Docker).

## Changes in this fork
This fork (based on upstream commit `be77785`) keeps the protocol and the entity as they were and fixes reliability:
- Reconnects by itself, with back-off (5 s doubling to 5 minutes, reset after a good reply), also when the first connection at startup fails or the unit stops answering for 60 s. The entity shows as unavailable while disconnected.
- No busy loop when the unit drops the connection (upstream spun a thread at full CPU and needed a Home Assistant restart).
- Clean unload and reload: the socket is closed and the worker thread ends.
- Stream framing: frames are split by the header's length byte, so frames that arrive glued together or split across reads are not lost.
- Send errors are surfaced: a command that cannot be sent fails the service call with an error instead of being silently dropped, and it is never re-sent later by itself.
- English labels for the setup form (`translations/en.json`) and the current climate temperature property names (no deprecation warnings on Home Assistant 2026.11+).
- Unit tests (standard library only): `python -m unittest discover -s tests`.

## Installation

### Method 1: HACS
Since this is a new repository, you can easily add it to HACS as a Custom Repository:
1. Open **HACS** in your Home Assistant.
2. Click on the three dots in the top right corner and select **Custom repositories**.
3. In the "Repository" field, paste this URL: `https://github.com/ddnlv/haier-kzw-w002-local`
4. In the "Category" dropdown, select **Integration**.
5. Click **Add**.
6. Close the modal, search for "Haier KZW-W002 Local" in HACS, click **Download**, and restart Home Assistant.
7. Go to Settings -> Devices & Services -> Add Integration and search for "Haier KZW-W002 Local"
8. Enter the AC's IP address, MAC address (12 symbols) and name.

### Method 2: Manual
1. Download this repository as a ZIP.
2. Copy the `haier_kzw_w002` folder to your `/config/custom_components/` directory.
3. Restart Home Assistant.
4. Go to Settings -> Devices & Services -> Add Integration and search for "Haier KZW-W002 Local"
5. Enter the AC's IP address, MAC address (12 symbols) and name.

## Maintenance & Contributions
This project is provided as-is. The author does not provide active support or regular updates.

Contributions are welcome! If you have fixed a bug or added features for other models:
1. Fork the repository.
2. Submit a Pull Request with your changes.
For bug reports, please open a GitHub Issue.

## Acknowledgments
A special thanks to the authors of the Homebridge implementation ([bstuff/haier-ac-remote](https://github.com/bstuff/haier-ac-remote)) whose foundational reverse-engineering work helped make this Home Assistant integration possible.

## Contact
Use [GitHub Issues](https://github.com/ddnlv/haier-kzw-w002-local/issues) for all communication. This keeps discussions public and personal contact details private.

## License & Disclaimer
- License: MIT
- Disclaimer: Unofficial integration. Not affiliated with Haier. Use at your own risk. The author is not responsible for any hardware damage or data loss.
