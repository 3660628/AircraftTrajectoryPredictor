"""Fail-closed errors for unified data discovery and resolution."""


class DataError(Exception):
    """Base error for unified data operations."""


class CatalogConflictError(DataError):
    """A key was duplicated or changed after registration."""


class DataSelectionError(DataError):
    """A selection is missing, ambiguous, or uses an unsafe policy."""


class LicenseError(DataError):
    """A dataset is not licensed for the requested operation."""


class OverlayError(DataError):
    """An overlay cannot be applied reproducibly."""


class UnsafePathError(DataError):
    """A dataset path is unsafe or escapes its declared root."""
