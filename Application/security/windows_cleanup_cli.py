"""Interactive entry point. Destructive operations have no unattended override."""
from __future__ import annotations

import argparse
from pathlib import Path

from Application.security import windows_cleanup as cleanup
from Application.sidecar.config import resolve_app_root
from Application.sidecar.workspace_owner import WorkspaceBusy
from Application.security.windows_cleanup_os import ProcessCheckUnavailable, UNCERTAIN


def show(rows: list[dict]) -> None:
    for row in rows:
        print(f"  {row['resource']}: {row['status']} [{row['scope']}]\n    {row['target']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Fulminate Windows-state cleanup")
    parser.add_argument("operation", choices=("scan", "temporary", "deep"), nargs="?", default="scan")
    args = parser.parse_args()
    try:
        try:
            sid = cleanup.verify_user()
        except Exception:
            print("Windows user identity could not be verified. Run as your ordinary Windows user, without Run as administrator.")
            return 1
        resources = cleanup.inventory(Path(resolve_app_root()))
        if args.operation == "scan":
            print("FULMINATE - WINDOWS CLEANUP\n", flush=True)
            show(cleanup.scan(resources))
        else:
            title = "Deep cleanup" if args.operation == "deep" else "Clean temporary files"
            print("\nSelected operation: " + title, flush=True)
        print("\nChecking whether Fulminate is running...", flush=True)
        try:
            cleanup.assert_stopped(sid, [r.path for r in resources if r.path is not None])
            print("\nProcess check: no relevant active process detected. Locks are checked before deletion.")
        except RuntimeError:
            print("\n" + cleanup.RUNNING)
            if args.operation != "scan": return 1
        except OSError:
            print("\n" + UNCERTAIN)
            if args.operation != "scan": return 1
        print("\nSelected storage and app-folder files are excluded, except that successful deep cleanup backs up app settings. Unknown files and legacy app-folder sessions are skipped.")
        if args.operation == "scan": return 0
        if args.operation == "deep":
            print("\n" + cleanup.BACKUP_WARNING)
            print("After successful cleanup, app settings are moved to backup files and storage must be selected again. Existing storage files are retained.")
            print("Before closing Fulminate: Manage clients > Export / backup. Select every client you need.")
            print("Client backups do not restore administrator accounts or original storage settings.")
            if input("Type DELETE FULMINATE ACCOUNTS to continue: ").strip() != "DELETE FULMINATE ACCOUNTS":
                print("Cancelled. No cleanup performed.")
                return 0
        elif input("Remove managed temporary browser files? Type YES: ").strip() != "YES":
            print("Cancelled. No cleanup performed.")
            return 0
        print("\nRechecking process and file safety before cleanup...", flush=True)
        result = cleanup.clean(resources, args.operation)
        print(f"\nCleanup {result['result']}. Resources processed: {result['processed']}.")
        for error in result["errors"]: print("  " + error)
        show(result["resources"])
        if args.operation == "deep" and result["result"] == "complete":
            print("Reopen Fulminate to set up a new administrator and select a new storage folder. Previous settings are backed up in the app folder.")
            print("After setup, use Manage clients > Import / restore for your backup ZIP.")
        return 0 if result["result"] == "complete" else 1
    except WorkspaceBusy:
        print(cleanup.RUNNING)
    except ProcessCheckUnavailable:
        print(UNCERTAIN)
    except RuntimeError:
        print(cleanup.RUNNING)
    except ValueError:
        print("Cleanup refused an unexpected, linked, protected, or unverifiable path. Nothing further was deleted.")
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled. If deletion had started, run scan to check what remains.")
    except Exception:
        print("Cleanup could not safely inspect or access the required Windows resources. No further deletion was attempted.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
