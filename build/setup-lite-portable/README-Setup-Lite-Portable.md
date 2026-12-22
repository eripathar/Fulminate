# Fulminate - Setup

**Extremely Experimental !!!** - intended for testing and feedback.

## Get started

Verify the ZIP's SHA256 and extract the complete ZIP into a writable folder on Windows x64.

| Package | First launch | Subsequent launch |
| --- | --- | --- |
| Desktop | `First_time_setup.exe` → Start setup → Open Fulminate | `Fulminate.exe` |
| Web Server | `StartFulminate.bat` | `StartFulminate.bat` |

Complete setup, create your administrator password, choose a storage location and add or import a client. Explore!

## A few things to know

First setup needs internet unless a complete, verified download cache is available. Setup installs the pinned Python runtime in this extraction and shares only verified downloads through your LocalAppData Fulminate cache. Desktop requires [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/).

If setup fails, check the error or `Setup-Lite.log` beside the app and rerun setup. Complete setup before using CLI or MCP. Keep the Web Server launcher open while using the application.

**This is not a replacement for professional work.** Verify outputs against original records. Not all files, logs or backups are encrypted. Back up your data regularly.

Read the included `PRIVACY.md`, `DISCLAIMER.md`, `LICENSE` and `THIRD_PARTY_LICENSES.md`.

See [Fulminate](https://github.com/eripathar/Fulminate) and [CLI](https://github.com/eripathar/Fulminate/blob/main/cli/README.md).
