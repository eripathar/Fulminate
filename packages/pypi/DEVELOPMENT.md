# Python & skill release verification

[Python quick start](README.md) · [Reference](REFERENCE.md)

## Build and release verification

1. Run [Reco – PyPI Package and Plugin](../../.github/workflows/publish-fulminate.yml) with `artifact-only`. It builds one universal Fulminate wheel and source distribution, then uses that exact wheel to build the current skill ZIP, Windows and Ubuntu x64 offline plugin ZIPs, and both legacy ZIPs. The run does not publish a package.
2. Review the Windows and Ubuntu verification results for CPython 3.12 and 3.13. The workflow tests the wheel and source distribution independently and compares their results with the skill ZIP and the matching offline plugin. It checks setup consent, environment reuse, readiness, the fictional demo, review continuation, and valid workbook output. It also exercises templates, matching, Share, Unicode paths, three hash seeds, and refusal to overwrite files. Ubuntu isolates offline tests in a network namespace. Windows CI blocks the proxy and package index and uses local-only pip flags. For Windows offline acceptance, repeat with the operating system disconnected.
3. Verify the two legacy ZIPs separately. Their launcher bundles the engine and selected Python helpers and uses the host's installed dependencies for the rest. Run `packages/pypi/legacy/verify_skill.py` with those prerequisites and compare the output with the wheel CLI. Legacy instructions are generated from the same Reco skill during the build.
4. Audit the resolved artifacts as described below. Use `testpypi`, `pypi`, `github-release`, or `pypi-and-github-release` only when approved. PyPI production uses the wheel and source distribution verified in its publishing run. Review that run's artifacts before approving its environment and verify installation from PyPI after publication.
5. For GitHub, confirm the tag identifies the verified commit and matches the engine version. Configure the existing approval environments and `FULMINATE_PUBLIC_REPOSITORY` for `eripathar/Fulminate`. Use [Release – Publish Existing Artifact](../../.github/workflows/publish-existing-artifact.yml) to attach verified ZIPs to the draft and finalize the release once the required assets and matching PyPI wheel are available. The workflow publishes the approved highlights and tag-specific download links in the release description.

### Build and verify locally

Start with the release wheel, or build it using `python packages/pypi/build_package.py --outdir dist`. On native Windows x64 and Ubuntu x64, run the first command once with CPython 3.12 and once with CPython 3.13 into the same new wheelhouse for that OS. Pip resolves the package's platform-specific and transitive dependencies and the launcher helper. Then build the plugin and the manual skill ZIP:

```sh
python packages/pypi/build_skill.py --wheel dist/fulminate-0.63.0a0-py3-none-any.whl --wheelhouse wheelhouse --download-wheels
python packages/pypi/build_skill.py --wheel dist/fulminate-0.63.0a0-py3-none-any.whl --wheelhouse wheelhouse --plugin --outdir plugin-dist
python packages/pypi/build_skill.py --wheel dist/fulminate-0.63.0a0-py3-none-any.whl --outdir plugin-dist
```

The builder checks the runtime manifest and version, deduplicates identical wheels by hash, and retains wheel licence notices. It limits the current plugins to fewer than 200 entries and 200 MB. Track the actual archive size and entry count as part of verification. Host upload limits must be checked separately.

```sh
python packages/pypi/verify_skill.py plugin-dist/fulminate-reco-skills-0.63.0a0-prealpha.zip --wheel dist/fulminate-0.63.0a0-py3-none-any.whl --python "<clean venv Python>" --wheel-python "<Python with the release wheel installed>"
```

Repeat with the matching platform plugin ZIP. `--installed-runtime-only` does not exercise first-time setup and is insufficient for release acceptance. The workflow saves the wheel and source distribution in `fulminate-pypi.zip` and uploads each of the five Reco ZIPs separately. The publisher uses the verified artifact digests to write the release checksums.

### Resolved artifact dependency audit

For each offline plugin and supported Python version, read the wheel selection from the verified runtime manifest. Take the distribution names and versions from wheel metadata and hash the actual wheel files. Verify the bundled Fulminate wheel against the release wheel. For both legacy bundles, use the manifest's `bundled_helpers` versions and retained source wheel hashes. Record the dependencies installed separately on the clean legacy host.

Write one audit input per inventory using `name==version --hash=sha256:<wheel digest>`, and audit all inventories together with the pinned scanner. Identical version sets are scanned once.

```sh
python -B -E devscripts/release_audit.py --resolved-python windows-312.txt --resolved-python windows-313.txt --resolved-python ubuntu-312.txt --resolved-python ubuntu-313.txt --resolved-python legacy-skill.txt --resolved-python legacy-plugin.txt
```

Keep each archive SHA-256 with its inventory and scanner output. Repeat the audit for final artifacts whose resolved inventory changed. Scanner failures and unresolved findings block approval.

Future bumps must keep Python/display `0.63.0a0`, SemVer `0.63.0-alpha.0` (including the plugin manifest and plugin ZIPs) and the skill ZIP label `0.63.0a0-prealpha` equivalent and update the skill engine pin. See [the version check](../../devscripts/check_build_version.py).

## Compatibility and manual acceptance

### Verify a hosted client

In a fresh conversation, use fictional data and the exact release ZIP or marketplace version. Check installation, the first setup, and reconciliation through delivery of a readable Excel workbook. Check the engine version, signed totals, input coverage, and seven sheets. Repeat with a missing month, blank invoice value, an existing output filename, and a new conversation after a runtime reset. If a package is missing, the agent should report the problem and explain what it needs before continuing. Record the host and account mode, archive checksum, and what worked. Automated CLI checks cover a different environment.

### Historical local checks

These observations are from an earlier local public-sync export with fresh agent configurations. That export exposed two skills and predates the current one-skill marketplace plugin and offline wheel bundles. Use the current release workflow and host checks for acceptance.

| Route | Observation on the earlier export |
| --- | --- |
| Skills CLI 1.10.1 | Listed both skills. `--skill fulminate-reco` installed only Reco, including `run.py` and `agents/openai.yaml`, for Claude Code and Codex. |
| Claude Code 2.1.337 | The repository and extracted plugin ZIP passed `claude plugin validate`. Marketplace add and plugin install succeeded. Signed-in execution was untested. |
| Codex CLI 0.174.0 | Read `.claude-plugin/marketplace.json` and `codex plugin add fulminate-reco@fulminate` enabled the earlier `0.63.0-alpha.0` bundle. In-session execution was untested. |
| Installed skill and uv 0.13.13 | In a clean wheel environment, `doctor` and template generation worked after installing `packaging`. `uv tool run --from <wheel>` and `uv tool install <wheel>` ran the CLI. |
| Skill and plugin ZIPs | Archive, manifest, readiness, and tamper checks passed. The 1 GiB memory reserve stopped full reconciliation on the test machine. |
| GitHub sources and hosted clients | The repository was unreachable from the test machine. Claude chat / Cowork, ChatGPT, Hermes, OpenClaw, Antigravity, and Gemini CLI were untested. The earlier Gemini web upload hit the observed 100-file limit. |

Host documentation: [ChatGPT skills](https://help.openai.com/en/articles/20001066-skills-in-chatgpt), [Claude Code plugins](https://code.claude.com/docs/en/plugins/install), [Claude chat plugins](https://claude.com/docs/plugins/overview), [Claude skills](https://support.claude.com/en/articles/12512198-creating-custom-skills), [Codex plugins](https://developers.openai.com/plugins/build/plugins), [Gemini web limits](https://support.google.com/gemini/answer/18977944?hl=en), [Antigravity skills](https://antigravity.google/docs/skills), [OpenClaw skills](https://docs.openclaw.ai/tools/skills), [OpenClaw plugins](https://docs.openclaw.ai/tools/plugin), [skills CLI](https://github.com/vercel-labs/skills/blob/main/docs/commands.md), and [uv tools](https://docs.astral.sh/uv/guides/tools/).
