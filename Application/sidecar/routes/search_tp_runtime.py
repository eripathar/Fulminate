from Application.business_workflows.settings_workflow import as_bool_setting, load_settings, resolve_saved_browser_choice
from Application.sidecar.browser_runtime import resolve_browser_runtime_choice
from Application.sidecar.config import resolve_app_root

_APP_ROOT = resolve_app_root()
_SETTINGS_FILE = _APP_ROOT / "app_settings.txt"
_LEGACY_SETTINGS_FILE = _APP_ROOT / "app_settings.json"


def resolve_search_tp_browser_choice() -> str:
    settings = dict(load_settings(_SETTINGS_FILE, _LEGACY_SETTINGS_FILE).values)
    browser_choice, _use_system_edge = resolve_browser_runtime_choice(
        resolve_saved_browser_choice(settings),
        as_bool_setting(settings, "use_system_edge", False),
    )
    return browser_choice
