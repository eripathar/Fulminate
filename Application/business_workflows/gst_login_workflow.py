"""Transport-neutral saved GST login; credentials and sessions stay in the app."""
from __future__ import annotations

from dataclasses import dataclass

from Application.resource_coordination import ResourceKey, local_resource_coordinator


@dataclass(frozen=True)
class GstLoginOutcome:
    status: str
    message: str
    reused: bool = False


async def login_saved_gst_client(
    *, login_id: str, expected_client_id: str, expected_gstin: str,
) -> GstLoginOutcome:
    """Use the shared fetch session, owning its lease; return no private handles.

    API adapters may call this after their own caller/client authorization. Never
    accept credentials here or expose the underlying ConnectedGstClient.
    """
    from Application.browser_core.auth_conditions import PortalAuthRequiredError
    from Application.business_workflows.gst_portal_session_workflow import connect_saved_gst_client

    if not login_id or not expected_client_id or not expected_gstin:
        return GstLoginOutcome("failed", "A resolved saved GST login is required.")
    try:
        resource = await local_resource_coordinator.try_acquire(ResourceKey.portal(login_id, "GST"))
        if resource is None:
            return GstLoginOutcome("busy", "Another operation is using this GST login. Try again when it finishes.")
        async with resource:
            connected = await connect_saved_gst_client(
                login_id=login_id, expected_client_id=expected_client_id,
                expected_gstin=expected_gstin,
            )
            if connected.auth_condition != "authenticated":
                return GstLoginOutcome("user_action_required", "Complete GST sign-in or update the saved password in Fulminate, then start GST login again.")
            if (connected.client_id, connected.login_id, connected.gstin) != (
                expected_client_id, login_id, expected_gstin,
            ):
                return GstLoginOutcome("failed", "The GST session identity could not be confirmed.")
            return GstLoginOutcome("authenticated", "GST login confirmed. Subsequent fetches reuse this app session.", connected.reused)
    except PortalAuthRequiredError:
        return GstLoginOutcome("user_action_required", "Complete GST sign-in in Fulminate, then start GST login again.")
    except Exception:
        # Raw browser/credential exceptions must never reach transport task errors.
        return GstLoginOutcome("failed", "GST login could not be confirmed. Review the login in Fulminate before trying again.")
