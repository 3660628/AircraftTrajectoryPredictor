#!/usr/bin/env python3
"""Verify release identity before provenance attestation or publication."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tarfile
import tomllib
import zipfile
from email.parser import BytesParser
from pathlib import Path

TAG_PATTERN = re.compile(r"v(?P<version>[0-9]+(?:\.[0-9]+){2}(?:[a-zA-Z0-9._-]+)?)")
PROJECT_NAME = "aircraft-trajectory-predictor"


def project_version(pyproject: Path = Path("pyproject.toml")) -> str:
    with pyproject.open("rb") as stream:
        return str(tomllib.load(stream)["project"]["version"])


def verify_tag(tag: str, pyproject: Path = Path("pyproject.toml")) -> str:
    match = TAG_PATTERN.fullmatch(tag)
    if match is None:
        raise ValueError("release tag must match v<package-version>")
    version = project_version(pyproject)
    if match.group("version") != version:
        raise ValueError(f"release tag {tag!r} does not match package version {version!r}")
    return version


def _wheel_version(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        metadata_names = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
        if len(metadata_names) != 1:
            raise ValueError(f"{path.name} must contain exactly one METADATA file")
        message = BytesParser().parsebytes(archive.read(metadata_names[0]))
    return str(message["Version"])


def _sdist_version(path: Path) -> str:
    with tarfile.open(path, "r:gz") as archive:
        members = [member for member in archive.getmembers() if member.name.endswith("/PKG-INFO")]
        if len(members) != 1:
            raise ValueError(f"{path.name} must contain exactly one top-level PKG-INFO")
        stream = archive.extractfile(members[0])
        if stream is None:
            raise ValueError(f"cannot read metadata from {path.name}")
        message = BytesParser().parsebytes(stream.read())
    return str(message["Version"])


def distribution_files(dist: Path) -> list[Path]:
    wheels = sorted(dist.glob("*.whl"))
    sdists = sorted(dist.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        raise ValueError("release must contain exactly one wheel and one source distribution")
    unexpected = sorted(path.name for path in dist.iterdir() if path.is_file() and path not in wheels + sdists)
    if unexpected:
        raise ValueError("distribution directory contains unexpected files")
    return wheels + sdists


def verify_distributions(dist: Path, version: str) -> list[Path]:
    files = distribution_files(dist)
    for path in files:
        artifact_version = _wheel_version(path) if path.suffix == ".whl" else _sdist_version(path)
        if artifact_version != version:
            raise ValueError(f"{path.name} metadata version does not match {version}")
    return files


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_manifest(bundle: Path, version: str, output: Path) -> None:
    files = sorted(path for path in bundle.rglob("*") if path.is_file() and path != output)
    records = {path.relative_to(bundle).as_posix(): sha256(path) for path in files}
    checksum_lines = [f"{digest}  {name}" for name, digest in records.items() if name.startswith("dist/")]
    (bundle / "SHA256SUMS").write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")
    records["SHA256SUMS"] = sha256(bundle / "SHA256SUMS")
    output.write_text(
        json.dumps({"project": PROJECT_NAME, "version": version, "sha256": records}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def verify_manifest(bundle: Path, manifest: Path, version: str) -> None:
    document = json.loads(manifest.read_text(encoding="utf-8"))
    if document.get("project") != PROJECT_NAME or document.get("version") != version:
        raise ValueError("release manifest project/version identity mismatch")
    records = document.get("sha256")
    if not isinstance(records, dict) or not records:
        raise ValueError("release manifest has no artifacts")
    actual_names = {
        path.relative_to(bundle).as_posix()
        for path in bundle.rglob("*")
        if path.is_file() and path != manifest
    }
    if set(records) != actual_names:
        raise ValueError("release manifest file identity mismatch")
    for name, expected in records.items():
        if not isinstance(expected, str) or sha256(bundle / name) != expected:
            raise ValueError(f"release artifact digest mismatch: {name}")
    verify_distributions(bundle / "dist", version)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--pyproject", type=Path, default=Path("pyproject.toml"))
    parser.add_argument("--dist", type=Path)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--create-manifest", type=Path)
    parser.add_argument("--verify-manifest", type=Path)
    args = parser.parse_args()
    version = verify_tag(args.tag, args.pyproject)
    if args.dist is not None:
        verify_distributions(args.dist, version)
    if args.create_manifest is not None:
        if args.bundle is None:
            parser.error("--create-manifest requires --bundle")
        create_manifest(args.bundle, version, args.create_manifest)
    if args.verify_manifest is not None:
        if args.bundle is None:
            parser.error("--verify-manifest requires --bundle")
        verify_manifest(args.bundle, args.verify_manifest, version)
    print(version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
