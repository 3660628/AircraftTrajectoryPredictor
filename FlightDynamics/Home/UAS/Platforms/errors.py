"""Typed failures for platform capability construction."""


class PlatformCapabilityError(RuntimeError):
    """A requested platform capability is unavailable without explicit calibration."""

    def __init__(self, platform_id: str, capability: str, missing_parameters=()):
        self.platform_id = platform_id
        self.capability = capability
        self.missing_parameters = tuple(sorted(missing_parameters))
        detail = ", ".join(self.missing_parameters) or "incompatible platform"
        super().__init__(f"{platform_id} cannot provide {capability}: {detail}")
