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

## Installation
1. Copy the `haier_kzw_w002` folder to your `/config/custom_components/` directory.
2. Restart Home Assistant.
3. Add the integration via Settings -> Devices & Services -> Add Integration.
4. Enter the AC's IP address and MAC address (12 symbols).

## Maintenance & Contributions
This project is provided as-is. The author does not provide active support or regular updates.

Contributions are welcome! If you have fixed a bug or added features for other models:
1. Fork the repository.
2. Submit a Pull Request with your changes.
For bug reports, please open a GitHub Issue.

## Contact
Use [GitHub Issues](https://github.com/ddnlv/haier-kzw-w002-local/issues) for all communication. This keeps discussions public and personal contact details private.

## License & Disclaimer
- License: MIT
- Disclaimer: Unofficial integration. Not affiliated with Haier. Use at your own risk. The author is not responsible for any hardware damage or data loss.
