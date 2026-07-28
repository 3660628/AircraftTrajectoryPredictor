"""Aircraft Trajectory Predictor 的主 Python 包。"""

from __future__ import annotations

from importlib import metadata

DISTRIBUTION_NAME = "aircraft-trajectory-predictor"
_SOURCE_VERSION = "0+unknown.source"


def project_version() -> tuple[str, str]:
    """Return the installed distribution version and its authority."""
    try:
        return metadata.version(DISTRIBUTION_NAME), "importlib.metadata"
    except metadata.PackageNotFoundError:
        return _SOURCE_VERSION, "source-fallback"


__version__, __version_source__ = project_version()
