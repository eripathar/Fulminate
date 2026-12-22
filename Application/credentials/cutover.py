from __future__ import annotations

import argparse
import json
from pathlib import Path

from Application.credentials.importer import ClientWorkbookImporter
from Application.credentials.service import get_credential_service


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Offline Fulminate client-store cutover.")
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--commit", action="store_true")
    parser.add_argument("--expected-hash", default="")
    parser.add_argument("--acknowledgements", type=Path)
    parser.add_argument("--backup", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.dry_run == args.commit:
        raise SystemExit("Choose exactly one of --dry-run or --commit.")
    importer = ClientWorkbookImporter(get_credential_service())
    if args.dry_run:
        result = importer.dry_run(args.workbook)
    else:
        if not args.expected_hash or args.acknowledgements is None or args.backup is None:
            raise SystemExit("Commit requires --expected-hash, --acknowledgements, and --backup.")
        raw = json.loads(args.acknowledgements.read_text(encoding="utf-8"))
        acknowledgements = {int(key): str(value) for key, value in dict(raw).items()}
        result = importer.cutover(
            args.workbook,
            expected_hash=args.expected_hash,
            acknowledgements=acknowledgements,
            backup_path=args.backup,
        )
    print(json.dumps(result, ensure_ascii=True, separators=(",", ":"), sort_keys=True))
    return 0 if not result.get("errors") else 2


if __name__ == "__main__":
    raise SystemExit(main())
