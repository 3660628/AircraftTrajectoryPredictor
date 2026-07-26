from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class KauBlueSkyReference:
    metadata: dict
    role: str = "reference-only"

    def as_runtime_authority(self):
        raise ValueError("KAU/BlueSky parser is reference-only")
