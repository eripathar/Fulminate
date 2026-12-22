# Fulminate Reco - Setup

**Extremely Experimental !!!** - intended for testing and feedback.

Standalone Books vs GSTR 2B reconciliation. No client or administrator account required.

## Get started

1. Verify the ZIP's SHA256 and extract it into a writable folder on Windows x64.
2. Run `First_time_setup.exe` once. First setup needs internet unless verified downloads are already cached. Open `Fulminate.exe` for subsequent runs.
3. Select the month range, Purchase Register workbook or Tally export, and GSTR-2B JSONs.
4. Select **Run Reco**, complete any review, then use **Save workbook** to save to a new filename.

## A few things to know

Setup installs the hash-pinned portable Python runtime next to the app. The window requires [Microsoft Edge WebView2](https://developer.microsoft.com/microsoft-edge/webview2/). Input files and review decisions are scoped to the open window.

If something goes wrong, check the newest `Logs/run_*.md` beside `Fulminate.exe`. Logs remain on disk after the window closes; do not share confidential data in public bug reports.

**!!! A completed reconciliation does not certify its correctness. !!!**

Read the included `PRIVACY.md`, `DISCLAIMER.md`, `LICENSE` and `THIRD_PARTY_LICENSES.md`.

See [Fulminate](https://github.com/eripathar/Fulminate) and [Python & AI Skills](https://github.com/eripathar/Fulminate/blob/main/packages/pypi/README.md).
