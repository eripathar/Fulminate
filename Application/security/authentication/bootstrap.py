"""Create the first administrator from the local host console."""
from getpass import getpass

from Application.credentials.service import get_credential_service
from Application.security.authentication.service import AuthService
from Application.sidecar.config import resolve_app_root
from Application.sidecar.workspace_owner import WorkspaceBusy, WorkspaceOwner


def main() -> int:
    try:
        with WorkspaceOwner(resolve_app_root(), credential_guard=True):
            return _bootstrap()
    except WorkspaceBusy:
        print("Close the running Fulminate application before administrator setup.")
        return 1


def _bootstrap() -> int:
    service = AuthService(get_credential_service().database)
    if service.has_users():
        print("Application administrator has already been configured.")
        return 1
    username = input("Administrator username: ")
    password = getpass("Administrator password: ")
    confirmation = getpass("Confirm password: ")
    if password != confirmation:
        print("Passwords do not match.")
        return 1
    try:
        service.bootstrap_admin(username, password)
    except ValueError as error:
        print(str(error))
        return 1
    print("Administrator created. Sign in through the application login API.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
