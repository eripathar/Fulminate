"""Connection discovery must work during storage bootstrap, too."""
from contextlib import asynccontextmanager

from Application.sidecar.config import resolve_sidecar_address
from Application.sidecar.runtime_locator import remove_runtime_locator, write_runtime_locator


def with_runtime_locators(lifespan):
    @asynccontextmanager
    async def wrapped(app):
        paths = []
        try:
            for caller in ("browser_dev", "vite_proxy", "powertoys", "mcp"):
                token = app.state.runtime_locator_tokens.get(caller)
                if token:
                    paths.append(write_runtime_locator(base_url=resolve_sidecar_address().base_url,
                                                       bearer_token=token, caller_type=caller))
            async with lifespan(app):
                yield
        finally:
            for path in paths:
                remove_runtime_locator(path)
    return wrapped
