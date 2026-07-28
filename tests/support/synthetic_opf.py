"""Project-owned complete synthetic OPF fixtures; contains no licensed BADA data."""

from pathlib import Path


def write_synthetic_opf(path: Path) -> Path:
    lines = [
        "CD TEST 2 engines Jet M /",
        "CD 64.0 39.0 77.0 20.0 0.14 /",
        "CD 350.0 0.82 39000.0 35000.0 -60.0 /",
        "CD 5 122.6 1.5 1.0 0 /",
        "CD 1 CR Clean 139.0 0.0259 0.0258 /",
        "CD 2 IC 1 113.0 0.0284 0.0376 /",
        "CD 3 TO 1+F 104.0 0.0445 0.0328 /",
        "CD 4 AP 2 107.0 0.0456 0.0358 /",
        "CD 5 LD FULL 101.0 0.0838 0.0367 /",
        "CD 0 /",
        "CD 0 /",
        "CD 0 /",
        "CD 2 DOWN 0.0235 0.0 0.0 /",
        "CD 0 /",
        "CD 0 /",
        "CD 1.0 2.0 3.0 4.0 5.0 /",
        "CD 0.10 0.20 0.30 0.13981 0.34750 /",
        "CD 0 0 0 0 0 /",
        "CD 0.63330 859.03 /",
        "CD 9.1340 79668.0 /",
        "CD 0.95423 0.0 0.0 0.0 0.0 /",
        "CD 2362.0 1555.0 44.84 54.08 0.0 /",
        "FI /",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return path
