"""Human login and account administration for the application UI."""
from __future__ import annotations

from collections import deque
from hashlib import sha256
from threading import Lock
from time import monotonic

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from Application.credentials.service import get_credential_service
from Application.security.authentication.service import AuthService, UserIdentity
from Application.security.authorization.service import effective_client_ids
from Application.sidecar.security import CallerIdentity, require_scope
from Application.sidecar.change_stream import change_stream

router = APIRouter(prefix="/api/app-auth", tags=["app-auth"])
SESSION_HEADER = "x-fulminate-user-session"
FAILURE_WINDOW_SECONDS = 15 * 60
MAX_FAILURES = 5
_failures: dict[str, deque[float]] = {}
_failure_lock = Lock()
MAX_TRACKED_ACCOUNTS = 10_000
SESSION_REQUIRED = {"code": "APP_SESSION_REQUIRED", "message": "Application login required."}


def auth_service() -> AuthService:
    return AuthService(get_credential_service().database)


def app_ui_caller(request: Request) -> None:
    identity = getattr(request.state, "caller_identity", None)
    scopes = getattr(identity, "scopes", frozenset())
    if not frozenset({"ui:ordinary", "remote:business"}).intersection(scopes):
        raise HTTPException(status_code=403, detail="Caller is not permitted to use application login.")


router.dependencies.append(Depends(app_ui_caller))


def _session_required(request: Request) -> None:
    request.state.app_session_required = True
    raise HTTPException(status_code=401, detail=SESSION_REQUIRED)


def session_token(request: Request) -> str:
    values = request.headers.getlist(SESSION_HEADER)
    if len(values) != 1 or not values[0].strip():
        _session_required(request)
    return values[0].strip()


def current_user(request: Request, service: AuthService = Depends(auth_service)) -> UserIdentity:
    user = service.session(session_token(request))
    if user is None:
        _session_required(request)
    return user


def client_listing_user(
    request: Request,
    caller: CallerIdentity = Depends(require_scope("clients:read")),
    service: AuthService = Depends(auth_service),
) -> UserIdentity | None:
    """Keep the existing PowerToys picker authenticated by its caller token."""
    if caller.caller_type == "powertoys":
        return None
    return current_user(request, service)


def request_user(request: Request) -> UserIdentity:
    """Resolve the current human identity for shared route helpers."""
    user = auth_service().session(session_token(request))
    if user is None:
        _session_required(request)
    return user


def admin_user(user: UserIdentity = Depends(current_user)) -> UserIdentity:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required.")
    return user


def _text(payload: dict, field: str, default: str = "") -> str:
    value = payload.get(field, default)
    if not isinstance(value, str):
        raise HTTPException(status_code=422, detail=f"{field.capitalize()} must be text.")
    return value


def _reserve_attempt(key: str, *, verified_account: bool = False) -> float | None:
    now = monotonic()
    with _failure_lock:
        for account, timestamps in list(_failures.items()):
            while timestamps and now - timestamps[0] > FAILURE_WINDOW_SECONDS:
                timestamps.popleft()
            if not timestamps:
                del _failures[account]
        # Leave a bounded reserve for real accounts. Arbitrary usernames cannot
        # fill it or displace an active account cooldown.
        capacity = 2 * MAX_TRACKED_ACCOUNTS if verified_account else MAX_TRACKED_ACCOUNTS
        if key not in _failures and len(_failures) >= capacity:
            return None
        attempts = _failures.setdefault(key, deque())
        if len(attempts) >= MAX_FAILURES:
            return None
        attempts.append(now)
        return now


@router.post("/login")
def login(request: Request, payload: dict = Body(...),
          service: AuthService = Depends(auth_service)) -> dict:
    username = _text(payload, "username")
    password = _text(payload, "password")
    key = username.strip().casefold()
    if len(key) > 128:
        key = "\0" + sha256(key.encode("utf-8", errors="surrogatepass")).hexdigest()
    reservation = _reserve_attempt(key)
    if reservation is None and service.has_login_account(username):
        reservation = _reserve_attempt(key, verified_account=True)
    if reservation is None:
        raise HTTPException(status_code=429, detail="Too many login attempts. Try again later.")
    result = service.authenticate(username, password)
    if result is None:
        raise HTTPException(status_code=401, detail="Invalid username or password.")
    user, token = result
    if service.setup_pending() and not user.must_change_password:
        service.revoke_session(token)
        raise HTTPException(status_code=403, detail="Administrator password setup is required.")
    with _failure_lock:
        attempts = _failures.get(key)
        if attempts is not None and reservation in attempts:
            attempts.remove(reservation)
            if not attempts:
                del _failures[key]
    return {"session_token": token, "expires_in_seconds": 12 * 60 * 60,
            "user": {"user_id": user.user_id, "username": user.username, "role": user.role,
                     "must_change_password": user.must_change_password}}


@router.get("/me")
def me(request: Request, user: UserIdentity = Depends(current_user),
       service: AuthService = Depends(auth_service)) -> dict:
    if service.setup_pending() and not user.must_change_password:
        raise HTTPException(status_code=403, detail="Administrator password setup is required.")
    return {"user_id": user.user_id, "username": user.username, "role": user.role,
            "must_change_password": user.must_change_password,
            "client_ids": [] if user.must_change_password else sorted(effective_client_ids(user)),
            "expires_in_seconds": service.session_remaining_seconds(session_token(request))}


@router.post("/change-initial-password")
def change_initial_password(request: Request, payload: dict = Body(...),
                            service: AuthService = Depends(auth_service)) -> dict:
    try:
        service.change_initial_password(session_token(request), _text(payload, "password"), _text(payload, "confirmation"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"changed": True}


@router.post("/logout")
def logout(request: Request, _user: UserIdentity = Depends(current_user),
           service: AuthService = Depends(auth_service)) -> dict:
    service.revoke_session(session_token(request))
    return {"logged_out": True}


@router.get("/users")
def list_users(_admin: UserIdentity = Depends(admin_user),
               service: AuthService = Depends(auth_service)) -> dict:
    return {"users": service.list_users()}


@router.post("/users", status_code=201)
def create_user(payload: dict = Body(...), _admin: UserIdentity = Depends(admin_user),
                service: AuthService = Depends(auth_service)) -> dict:
    try:
        user = service.create_user(_text(payload, "username"),
                                   _text(payload, "password"),
                                   _text(payload, "role", "user"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"user_id": user.user_id, "username": user.username, "role": user.role}


@router.get("/users/{user_id}/grants")
def get_grants(user_id: str, _admin: UserIdentity = Depends(admin_user),
               service: AuthService = Depends(auth_service)) -> dict:
    try:
        return service.grants(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/users/{user_id}")
def update_user(user_id: str, payload: dict = Body(...), _admin: UserIdentity = Depends(admin_user),
                service: AuthService = Depends(auth_service)) -> dict:
    try:
        user = service.update_user(
            user_id,
            username=_text(payload, "username"),
            role=_text(payload, "role", "user"),
            password=_text(payload, "password"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    change_stream.publish(client_access=True)
    return {"user_id": user.user_id, "username": user.username, "role": user.role}


@router.put("/users/{user_id}/grants")
def replace_grants(user_id: str, payload: dict = Body(...),
                   _admin: UserIdentity = Depends(admin_user),
                   service: AuthService = Depends(auth_service)) -> dict:
    client_ids, segment_ids = payload.get("client_ids"), payload.get("segment_ids")
    if not isinstance(client_ids, list) or not isinstance(segment_ids, list) or not all(
        isinstance(value, str) for value in [*client_ids, *segment_ids]
    ):
        raise HTTPException(status_code=422, detail="Client and segment IDs must be lists of text IDs.")
    try:
        service.replace_grants(user_id, client_ids, segment_ids)
        change_stream.publish(client_access=True)
        return service.grants(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/users/{user_id}/disable")
def disable_user(user_id: str, _admin: UserIdentity = Depends(admin_user),
                 service: AuthService = Depends(auth_service)) -> dict:
    try:
        service.disable(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    change_stream.publish(client_access=True)
    return {"disabled": True}
