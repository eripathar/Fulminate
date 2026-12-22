"""Keep configuration/path imports independent of application construction."""

__all__ = ["create_app"]


def __getattr__(name: str):
    if name == "create_app":
        from .app import create_app
        return create_app
    raise AttributeError(name)

__all__ = ["create_app"]
