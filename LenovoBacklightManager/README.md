# Lenovo Backlight Manager

Windows 11 WPF prototype intended for investigation on the Lenovo IdeaPad Slim 3 15AMN8 (type 82XQ).

## Important compatibility warning

This is an experimental prototype. The Lenovo EnergyDrv IOCTL interface and response values are community reverse-engineered, undocumented, and **not confirmed on the exact 15AMN8 / 82XQ configuration**. The app does not install drivers. It only attempts to open an already-present `\\\\.\\EnergyDrv` device and refuses unknown response values. If the device is unavailable or the response is unknown, controls stay disabled. Use the laptop's Fn+Space shortcut instead.

Do not disable Windows Defender, Memory Integrity, or other Windows security features to make this prototype work. Do not install third-party kernel drivers for it.

## Features in this prototype

- Manual Off / Low / High controls when the experimental interface is recognized.
- Day/night schedule and a separate scheduled on/off window.
- Optional one-frame webcam brightness estimate. Processing is local; frames are not saved or uploaded. The reading is an image-brightness estimate, not calibrated lux.
- Start with Windows.
- Re-check after resume from sleep.
- Best-effort keep-on refresh; firmware-enforced timeout cannot be overridden.

Settings other than the Windows startup entry are not persisted in this first prototype. Webcam automation is intentionally simple and may be affected by camera exposure.

## Build

Open the project on a Windows 11 computer with the .NET 8 SDK, or run the included GitHub Actions workflow manually. The workflow publishes a self-contained `win-x64` build as an artifact.