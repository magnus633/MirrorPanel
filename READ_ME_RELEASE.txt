MIRRORPANEL 3.2.0 — WINDOWS x64 SINGLE FILE
==========================================
Run MirrorPanel.exe alone. No Python, _internal folder, or installer
is required on the target Windows x64 PC. Run as a regular user.
Qt/Python extract to temporary storage; ADB/scrcpy and settings use
%LOCALAPPDATA%\MirrorPanel\engines and settings, respectively.
QR encoder license is embedded and also available under that data root.

Existing QR pairing, mirroring, USB/WiFi ADB transfer, dual pane,
transfer queue and radial actions are retained.
USB debugging: authorize only your own trusted PC.
Wireless debugging: use Pair QR from Android's Wireless Debugging
screen. Use a trusted local network. Pair Code and Connect remain.

To copy existing settings, close both apps and copy mirror_v3_settings.json
and mirror_v31_connections.json to %LOCALAPPDATA%\MirrorPanel\settings.
ADB host keys are managed by ADB and are not included in the EXE.

No code signature. Verify the source/build provenance before use.
Test actual USB/WiFi, mirroring, QR and transfers with dummy files.
Refer to included ADB/scrcpy and QR encoder licenses before redistribution.
