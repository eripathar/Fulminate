"""Explicit local administrator recovery; never accepts passwords as arguments."""
from __future__ import annotations

from Application.credentials.database import resolve_client_database_path
from Application.credentials.database_guard import RESTORE, DatabaseValidationError, validate_existing_database
from Application.security.authentication.local_setup import display_initial_password
from Application.sidecar.config import resolve_app_root
from Application.sidecar.workspace_owner import WorkspaceBusy, WorkspaceOwner
from Application.credentials.crypto import CredentialError


def main() -> int:
    database_path = None
    database_shown = False
    try:
        database_path = resolve_client_database_path().expanduser().resolve()
        database_path.stat()
        with WorkspaceOwner(resolve_app_root(), credential_guard=True):
            validate_existing_database(database_path)
            print(f"Account database\n{database_path}\n")
            database_shown = True
            print("reset    Reset a forgotten administrator password\n"
                  "initial  Set up the first administrator\n"
                  "key      Recover credential setup after an interrupted installation\n"
                  "Q        Quit\n")
            action = input("Enter a command: ").strip().lower()
            if action == "q":
                return 0
            if action not in {"reset", "initial", "key"}:
                print("Command not recognized. Run recovery again and enter a command from the list.")
                return 1
            if action == "key":
                if input("Confirm this is a new, empty installation interrupted during initialization. Type YES: ").strip() != "YES":
                    return 1
                from Application.credentials.service import CredentialService
                credentials = CredentialService()
                credentials.cipher.recover_interrupted_initialization(credentials.database)
                print("Credential initialization recovered. Run recovery again and choose initial.")
                return 0
            from Application.credentials.service import get_credential_service
            from Application.security.authentication.service import AuthService
            service = AuthService(get_credential_service().database)
            if action == "initial":
                if input("Confirm this account-free database needs first administrator setup. Type YES: ").strip() != "YES":
                    return 1
                password = service.initialize_default_admin()
                if password is None:
                    print("An account already exists; no administrator was created.")
                    return 1
                displayed = display_initial_password(password)
                del password
                if not displayed:
                    print("The password was not confirmed as displayed. Run local recovery again.")
                    return 1
                service.confirm_initial_display()
                print("Temporary password displayed. Sign in and change it.")
            else:
                username = input("Administrator username: ").strip()
                if input("Reset this administrator password? Type YES: ").strip() != "YES":
                    return 1
                password = service.reset_admin_locally(username)
                displayed = display_initial_password(password, username)
                del password
                if not displayed:
                    print("The password was not confirmed as displayed. Run local recovery again.")
                    return 1
                service.confirm_initial_display(username)
                print("Temporary password displayed. Sign in and change it.")
        return 0
    except WorkspaceBusy:
        problem, guidance = "The workspace or account database is in use.", "Close Fulminate and run recovery again."
    except FileNotFoundError:
        problem, guidance = "The account database is missing.", RESTORE
    except PermissionError:
        problem, guidance = "Access to the workspace or account database was denied.", "Check local permissions."
    except CredentialError:
        problem = "The credential key could not be verified for this account database."
        guidance = "Restore the database and credential key from the same installation, or contact support."
    except DatabaseValidationError as error:
        problem, guidance = error.problem, error.guidance
    except (EOFError, KeyboardInterrupt):
        print("Administrator recovery was cancelled.")
        return 1
    except ValueError:
        problem, guidance = "The recovery action could not be completed.", "Check the account and requested action."
    except OSError:
        problem = "The workspace or account database could not be accessed."
        guidance = "Check local storage and permissions."
    except Exception:
        problem, guidance = "Administrator recovery could not be completed.", "Contact support if the problem persists."

    print(problem)
    if database_path is not None and not database_shown:
        print(f"\nDatabase checked\n{database_path}")
    print(f"\n{guidance}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
