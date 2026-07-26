#!/usr/bin/env python3
"""Fetch, inventory, and verify whitelisted external data without cloning repositories."""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import os
import stat
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Iterable

DEFAULT_CATALOG = Path("docs/external-data-sources.json")


class ExternalDataError(ValueError):
    """Raised when catalog, remote metadata, or local data violates policy."""


def _strict_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ExternalDataError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def load_catalog(path: Path) -> dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_strict_object)
    except (OSError, json.JSONDecodeError) as exc:
        raise ExternalDataError(f"cannot read catalog {path}: {exc}") from exc
    if not isinstance(value, dict) or value.get("schemaVersion") != "1.0.0":
        raise ExternalDataError("catalog schemaVersion must be 1.0.0")
    sources = value.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ExternalDataError("catalog sources must be a non-empty list")
    seen: set[str] = set()
    for source in sources:
        if not isinstance(source, dict):
            raise ExternalDataError("each source must be an object")
        source_id = source.get("id")
        commit = source.get("commit")
        if not isinstance(source_id, str) or not source_id or source_id in seen:
            raise ExternalDataError(f"invalid or duplicate source id: {source_id!r}")
        seen.add(source_id)
        if (
            not isinstance(commit, str)
            or len(commit) != 40
            or any(c not in "0123456789abcdef" for c in commit)
        ):
            raise ExternalDataError(f"source {source_id}: commit must be a lowercase full SHA")
        _repository(source)
        _safe_relative(str(source.get("localDirectory", "")), allow_dot=False)
        includes = source.get("include")
        if not isinstance(includes, list) or not includes:
            raise ExternalDataError(f"source {source_id}: include must be non-empty")
        for entry in includes:
            if not isinstance(entry, dict):
                raise ExternalDataError(f"source {source_id}: include entry must be an object")
            _safe_relative(str(entry.get("upstream", "")), allow_dot=False)
            _safe_relative(str(entry.get("local", "")), allow_dot=True)
    return value


def _safe_relative(value: str, *, allow_dot: bool) -> PurePosixPath:
    path = PurePosixPath(value)
    if (
        not value
        or path.is_absolute()
        or "\\" in value
        or any(part in ("", "..") for part in path.parts)
    ):
        raise ExternalDataError(f"unsafe relative path: {value!r}")
    if path == PurePosixPath(".") and not allow_dot:
        raise ExternalDataError("dot path is not allowed here")
    return path


def _repository(source: dict[str, object]) -> tuple[str, str]:
    url = source.get("repositoryUrl")
    if not isinstance(url, str):
        raise ExternalDataError("repositoryUrl must be a string")
    parsed = urllib.parse.urlparse(url)
    parts = [part for part in parsed.path.split("/") if part]
    if parsed.scheme != "https" or parsed.netloc.lower() != "github.com" or len(parts) != 2:
        raise ExternalDataError(f"only canonical HTTPS GitHub repository URLs are allowed: {url}")
    return parts[0], parts[1].removesuffix(".git")


def _headers() -> dict[str, str]:
    result = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "AircraftTrajectoryPredictor-external-data",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        result["Authorization"] = f"Bearer {token}"
    return result


def _api_json(url: str) -> object:
    request = urllib.request.Request(url, headers=_headers())
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except (OSError, urllib.error.HTTPError, json.JSONDecodeError) as exc:
        raise ExternalDataError(f"GitHub API request failed for {url}: {exc}") from exc


def _blob(owner: str, repo: str, sha: str) -> bytes:
    value = _api_json(f"https://api.github.com/repos/{owner}/{repo}/git/blobs/{sha}")
    if (
        not isinstance(value, dict)
        or value.get("encoding") != "base64"
        or not isinstance(value.get("content"), str)
    ):
        raise ExternalDataError(f"invalid GitHub blob response for {sha}")
    try:
        content = base64.b64decode(value["content"], validate=True)
    except binascii.Error as exc:
        raise ExternalDataError(f"invalid base64 payload for GitHub blob {sha}") from exc
    git_hash = hashlib.sha1(
        b"blob " + str(len(content)).encode("ascii") + b"\0" + content, usedforsecurity=False
    ).hexdigest()
    if git_hash != sha:
        raise ExternalDataError(f"GitHub blob SHA mismatch for {sha}: received {git_hash}")
    return content


def remote_plan(source: dict[str, object]) -> list[dict[str, object]]:
    owner, repo = _repository(source)
    commit = str(source["commit"])
    value = _api_json(f"https://api.github.com/repos/{owner}/{repo}/git/trees/{commit}?recursive=1")
    if (
        not isinstance(value, dict)
        or value.get("truncated") is True
        or not isinstance(value.get("tree"), list)
    ):
        raise ExternalDataError(f"source {source['id']}: GitHub tree is missing or truncated")
    planned: list[dict[str, object]] = []
    for item in value["tree"]:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            continue
        upstream = _safe_relative(item["path"], allow_dot=False)
        matches: list[tuple[PurePosixPath, PurePosixPath]] = []
        for entry in source["include"]:  # type: ignore[index]
            prefix = _safe_relative(str(entry["upstream"]), allow_dot=False)
            try:
                suffix = upstream.relative_to(prefix)
            except ValueError:
                continue
            local_prefix = _safe_relative(str(entry["local"]), allow_dot=True)
            matches.append((local_prefix, suffix))
        if not matches:
            continue
        if len(matches) != 1:
            raise ExternalDataError(f"source {source['id']}: overlapping whitelist for {upstream}")
        kind = item.get("type")
        if kind == "tree":
            continue
        if kind != "blob" or not isinstance(item.get("sha"), str):
            raise ExternalDataError(
                f"source {source['id']}: symlink/submodule/non-blob rejected: {upstream}"
            )
        mode = str(item.get("mode", ""))
        if mode == "120000":
            raise ExternalDataError(f"source {source['id']}: symbolic link rejected: {upstream}")
        local = matches[0][0] / matches[0][1]
        _safe_relative(local.as_posix(), allow_dot=False)
        planned.append(
            {
                "upstream": upstream.as_posix(),
                "path": local.as_posix(),
                "sha": item["sha"],
                "size": item.get("size"),
            }
        )
    if not planned:
        raise ExternalDataError(f"source {source['id']}: whitelist matched no files")
    paths = [str(item["path"]) for item in planned]
    if len(paths) != len(set(paths)):
        raise ExternalDataError(f"source {source['id']}: duplicate local paths")
    return sorted(planned, key=lambda item: str(item["path"]))


def _safe_target(root: Path, relative: str) -> Path:
    rel = _safe_relative(relative, allow_dot=False)
    absolute_root = root.absolute()
    cursor = Path(absolute_root.anchor)
    for part in absolute_root.parts[1:]:
        cursor /= part
        if cursor.is_symlink():
            raise ExternalDataError(f"symbolic-link parent rejected: {cursor}")
    target = absolute_root.joinpath(*rel.parts)
    cursor = absolute_root
    for index, part in enumerate(rel.parts):
        cursor /= part
        if cursor.is_symlink():
            label = "target" if index == len(rel.parts) - 1 else "parent"
            raise ExternalDataError(f"symbolic-link {label} rejected: {cursor}")
    resolved_parent = target.parent.resolve(strict=False)
    try:
        resolved_parent.relative_to(absolute_root.resolve(strict=False))
    except ValueError as exc:
        raise ExternalDataError(f"target escapes source root: {target}") from exc
    return target


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def fetch_sources(
    catalog: dict[str, object], data_lake: Path, selected: set[str], *, dry_run: bool
) -> list[dict[str, object]]:
    known = {str(source["id"]) for source in catalog["sources"]}  # type: ignore[index]
    unknown = sorted(selected - known)
    if unknown:
        raise ExternalDataError("unknown source id(s): " + ", ".join(unknown))
    result: list[dict[str, object]] = []
    for source in catalog["sources"]:  # type: ignore[index]
        if selected and source["id"] not in selected:
            continue
        plan = remote_plan(source)
        result.append({"id": source["id"], "fileCount": len(plan), "files": plan})
        if dry_run:
            continue
        owner, repo = _repository(source)
        source_root = data_lake / str(source["localDirectory"])
        source_root.mkdir(parents=True, exist_ok=True)
        if source_root.is_symlink():
            raise ExternalDataError(f"source root must not be a symbolic link: {source_root}")
        for item in plan:
            target = _safe_target(source_root, str(item["path"]))
            content = _blob(owner, repo, str(item["sha"]))
            if item["size"] is not None and len(content) != item["size"]:
                raise ExternalDataError(f"size mismatch from GitHub for {item['upstream']}")
            if target.exists() and target.is_file() and target.read_bytes() == content:
                continue
            _atomic_write(target, content)
    return result


def _walk_files(root: Path) -> Iterable[Path]:
    if root.is_symlink():
        raise ExternalDataError(f"source root must not be a symbolic link: {root}")
    if not root.is_dir():
        raise ExternalDataError(f"source directory is missing: {root}")
    for directory, names, files in os.walk(root, followlinks=False):
        base = Path(directory)
        for name in names:
            path = base / name
            if path.is_symlink():
                raise ExternalDataError(f"symbolic-link directory rejected: {path}")
        for name in files:
            path = base / name
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
                raise ExternalDataError(f"non-regular file rejected: {path}")
            yield path


def build_lock(catalog: dict[str, object], data_lake: Path) -> dict[str, object]:
    sources: list[dict[str, object]] = []
    for source in catalog["sources"]:  # type: ignore[index]
        root = data_lake / str(source["localDirectory"])
        files = []
        for path in sorted(_walk_files(root), key=lambda p: p.relative_to(root).as_posix()):
            digest = hashlib.sha256()
            size = 0
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
                    size += len(block)
            files.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "size": size,
                    "sha256": digest.hexdigest(),
                }
            )
        sources.append(
            {
                "id": source["id"],
                "repositoryUrl": source["repositoryUrl"],
                "commit": source["commit"],
                "localDirectory": source["localDirectory"],
                "fileCount": len(files),
                "files": files,
            }
        )
    return {"schemaVersion": "2.0.0", "catalog": DEFAULT_CATALOG.as_posix(), "sources": sources}


def _dumps(value: object) -> str:
    return json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"


def verify_lock(expected: dict[str, object], actual: dict[str, object]) -> None:
    if expected == actual:
        return

    def entries(lock: dict[str, object]) -> dict[tuple[str, str], tuple[int, str]]:
        result = {}
        for source in lock.get("sources", []):  # type: ignore[union-attr]
            for item in source.get("files", []):
                result[(source["id"], item["path"])] = (item["size"], item["sha256"])
        return result

    old, new = entries(expected), entries(actual)
    missing = sorted(set(old) - set(new))
    unexpected = sorted(set(new) - set(old))
    changed = sorted(key for key in old.keys() & new.keys() if old[key] != new[key])
    details = []
    if missing:
        details.append("missing: " + ", ".join(f"{a}/{b}" for a, b in missing[:10]))
    if unexpected:
        details.append("unexpected: " + ", ".join(f"{a}/{b}" for a, b in unexpected[:10]))
    if changed:
        details.append("modified: " + ", ".join(f"{a}/{b}" for a, b in changed[:10]))
    if not details:
        details.append("lock metadata or source provenance differs")
    raise ExternalDataError("external data lock verification failed; " + "; ".join(details))


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("command", choices=("fetch", "manifest", "verify"))
    result.add_argument("--project-root", type=Path, default=Path.cwd())
    result.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    result.add_argument("--lock-file", type=Path)
    result.add_argument("--source", action="append", default=[])
    result.add_argument("--dry-run", action="store_true")
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        project = args.project_root.expanduser().resolve(strict=True)
        catalog_path = args.catalog if args.catalog.is_absolute() else project / args.catalog
        catalog = load_catalog(catalog_path)
        data_lake = project / str(catalog["dataLake"])
        lock_file = args.lock_file or data_lake / str(catalog["lockFile"])
        if args.command == "fetch":
            print(
                _dumps(fetch_sources(catalog, data_lake, set(args.source), dry_run=args.dry_run)),
                end="",
            )
        else:
            actual = build_lock(catalog, data_lake)
            if args.command == "manifest":
                if args.dry_run:
                    print(_dumps(actual), end="")
                else:
                    _atomic_write(lock_file, _dumps(actual).encode())
            else:
                expected = json.loads(
                    lock_file.read_text(encoding="utf-8"), object_pairs_hook=_strict_object
                )
                verify_lock(expected, actual)
    except (ExternalDataError, OSError, json.JSONDecodeError) as exc:
        print(f"external data error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
