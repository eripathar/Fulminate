"""Verify locked Python notices and stage the canonical Purchase Reco sources."""

from pathlib import Path
import shutil
import sys
import tomllib


def verify_python_notices(stage: Path) -> None:
    from devscripts.generate_third_party_licenses import parse_notice
    from devscripts.release_dependency_inventory import parse_lock

    records = parse_notice((stage / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8"))
    missing = set()
    for filename in ("requirements.lock", "bootstrap.txt"):
        for name, pin in parse_lock(stage / "runtime-setup" / filename).items():
            version = pin["version"]
            if ("python", name, version) not in records:
                missing.add(f"{name}=={version}")
    if missing:
        raise ValueError("Third-party notices are missing for: " + ", ".join(sorted(missing)))


def stage_sources(repo: Path, stage: Path) -> None:
    inventory = tomllib.loads((repo / "packages/reco-sources.toml").read_text(encoding="utf-8"))
    modules = inventory["py-modules"]
    files = [
        Path(*module.removeprefix("fulminate.").split(".")).with_suffix(".py")
        for module in modules if module.startswith("fulminate.Application.")
    ]
    files.append(Path("Application/processing/reco/common/review_snapshot.py"))
    worker = Path("Application/standalone_reco/reco_worker.py")
    sources = {relative: relative for relative in files}
    sources[worker] = Path("packages/standalone-reco/reco_worker.py")
    for relative, source_relative in sources.items():
        source, target = repo / source_relative, stage / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if target.read_bytes() != source.read_bytes():
            raise RuntimeError(f"Staged source differs: {relative}")
    print(f"Verified {len(sources)} staged Python files.")


if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[2]
    stage = Path(sys.argv[1]).resolve(strict=True)
    sys.path.insert(0, str(repo))
    try:
        verify_python_notices(stage)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    stage_sources(repo, stage)
