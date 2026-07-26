"""Local FastAPI backend for AircraftTrajectoryPredictor."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from Home.api.app import create_app as create_app

__all__ = ["create_app"]


def __getattr__(name: str) -> Any:
    if name != "create_app":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    try:
        from Home.api.app import create_app
    except ModuleNotFoundError as exc:
        if exc.name in {"fastapi", "starlette"}:
            raise ModuleNotFoundError(
                "Home.api.create_app requires the optional web dependencies; "
                'install them with `pip install -e ".[web]"` or '
                '`pip install aircraft-trajectory-predictor[web]`.'
            ) from exc
        raise

    globals()[name] = create_app
    return create_app
