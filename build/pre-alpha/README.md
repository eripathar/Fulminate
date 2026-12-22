# Build Fulminate on Windows

Use Windows x64 with Python 3.13, Node and npm, Rust with the MSVC target, Visual Studio C++ Build Tools with the x64 runtime, and WebView2. Run PowerShell from this directory.

Run `./build.ps1` to build Desktop and WebServer, or pass `-BuildVariant Desktop` or `-BuildVariant WebServer` for a single ZIP. Building requires 7-Zip. Packages use standard ZIP with lossless Deflate compression at level 9. Use `-OutputRoot <path>` to choose a directory. Each invocation creates a fresh run folder. Its verified ZIPs and checksums are in `packages`, and per-variant reports are under `reports`.

Run `./build.ps1 -PreflightOnly` locally to check release inputs without compiling. Local builds also require the pinned dependency audit tools declared in `devscripts/release-audit-versions.json`. Hosted packaging runs the normal build after the maintainer performs the release dependency audit.
