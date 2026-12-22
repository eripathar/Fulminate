from importlib import import_module

_EXPORTS = {
    "fetch_gstin_from_portal": ("Application.browser_core.gstin", "fetch_gstin_from_portal"),
    "GSTScheduledDowntimeError": ("Application.browser_core.login", "GSTScheduledDowntimeError"),
    "check_login_status": ("Application.browser_core.login", "check_login_status"),
    "handle_access_denied_error": ("Application.browser_core.login", "handle_access_denied_error"),
    "perform_login": ("Application.browser_core.login", "perform_login"),
    "ProfileCapture": ("Application.browser_core.profile", "ProfileCapture"),
    "dismiss_portal_popups": ("Application.browser_core.popup", "dismiss_portal_popups"),
    "install_portal_popup_hooks": ("Application.browser_core.popup", "install_portal_popup_hooks"),
    "GSTPortalRecoveryError": ("Application.browser_core.portal_health", "GSTPortalRecoveryError"),
    "detect_portal_failure": ("Application.browser_core.portal_health", "detect_portal_failure"),
    "ensure_portal_healthy": ("Application.browser_core.portal_health", "ensure_portal_healthy"),
    "hard_reset_portal": ("Application.browser_core.portal_health", "hard_reset_portal"),
    "safe_action": ("Application.browser_core.portal_health", "safe_action"),
    "safe_goto": ("Application.browser_core.portal_health", "safe_goto"),
    "BrowserSession": ("Application.browser_core.session", "BrowserSession"),
    "NavigationHelper": ("Application.browser_core.navigateto", "NavigationHelper"),
    "ProfileCaptureModal": ("Application.browser_core.client_profile_store", "ProfileCaptureModal"),
    "filter_periods_before_registration": ("Application.browser_core.client_profile_store", "filter_periods_before_registration"),
    "get_store_profile_on_first_login_setting": ("Application.browser_core.client_profile_store", "get_store_profile_on_first_login_setting"),
    "load_profile_snapshot": ("Application.browser_core.client_profile_store", "load_profile_snapshot"),
    "registration_date_from_snapshot": ("Application.browser_core.client_profile_store", "registration_date_from_snapshot"),
    "save_profile_snapshot": ("Application.browser_core.client_profile_store", "save_profile_snapshot"),
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str):
    try:
        module_name, attr_name = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(name) from exc
    module = import_module(module_name)
    value = getattr(module, attr_name)
    globals()[name] = value
    return value

