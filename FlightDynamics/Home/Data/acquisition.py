"""Fail-closed acquisition of immutable, catalog-allowlisted public data."""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import os
import shutil
import stat
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable, Mapping


class AcquisitionError(ValueError):
    pass


@dataclass(frozen=True)
class Response:
    body: bytes
    headers: Mapping[str, str]
    url: str | None = None


Transport = Callable[[str, Mapping[str, str], int], Response]


def strict_json(path: Path) -> dict[str, object]:
    def hook(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise AcquisitionError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    try:
        value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=hook)
    except (OSError, json.JSONDecodeError) as exc:
        raise AcquisitionError(f"cannot read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise AcquisitionError("catalog must be an object")
    return value


def safe_relative(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if (
        not value
        or path.is_absolute()
        or "\\" in value
        or any(p in ("", ".", "..") for p in path.parts)
    ):
        raise AcquisitionError(f"unsafe relative path: {value!r}")
    return path


def validate_catalog(value: dict[str, object]) -> dict[str, object]:
    if (
        set(value) != {"schemaVersion", "catalogId", "defaults", "sources"}
        or value.get("schemaVersion") != "1.0.0"
    ):
        raise AcquisitionError("catalog root/schemaVersion is invalid")
    defaults = value.get("defaults")
    keys = {"maxFiles", "maxFileBytes", "maxTotalBytes"}
    if (
        not isinstance(defaults, dict)
        or set(defaults) != keys
        or any(not isinstance(defaults[k], int) or defaults[k] <= 0 for k in keys)
    ):
        raise AcquisitionError("catalog defaults are invalid")
    sources = value.get("sources")
    if not isinstance(sources, list) or not sources:
        raise AcquisitionError("sources must be non-empty")
    common = {
        "id",
        "kind",
        "title",
        "upstream",
        "revision",
        "tree",
        "include",
        "license",
        "purpose",
        "download",
        "limits",
        "notes",
        "allowedHosts",
        "provenance",
    }
    descriptor_keys = {
        "dataType",
        "evidenceGrade",
        "observationLevel",
        "automaticPass",
        "sparseDiffSemantics",
        "attribution",
    }
    descriptor_keys_with_schema = descriptor_keys | {"schemaExpectation"}
    license_keys = {
        "spdx",
        "termsUrl",
        "attribution",
        "access",
        "runtime",
        "derivative",
        "redistribution",
    }
    github_item_keys = {"path", "gitBlob", "sha256", "size", "mediaType"}
    release_item_keys = {"path", "assetId", "releaseId", "tag", "sha256", "size", "mediaType"}
    archive_keys = {"format", "members", "totalUncompressedSize"}
    archive_member_keys = {"path", "size", "sha256"}
    provenance_keys = {"publisher", "retrievedAt", "immutableReference"}
    seen = set()
    for source in sources:
        allowed_source_shapes = (
            common,
            common | {"descriptor"},
            common | {"archive"},
            common | {"descriptor", "archive"},
        )
        if not isinstance(source, dict) or set(source) not in allowed_source_shapes:
            raise AcquisitionError("source fields violate strict schema")
        descriptor = source.get("descriptor")
        if descriptor is not None:
            if not isinstance(descriptor, dict) or set(descriptor) not in (
                descriptor_keys,
                descriptor_keys_with_schema,
            ):
                raise AcquisitionError(f"{source.get('id')}: invalid descriptor")
            if (
                descriptor["evidenceGrade"] != "direct-observational"
                or descriptor["automaticPass"] is not False
            ):
                raise AcquisitionError(
                    f"{source.get('id')}: observational evidence cannot automatically pass"
                )
        sid = source["id"]
        if not isinstance(sid, str) or not sid or sid in seen:
            raise AcquisitionError(f"invalid source id: {sid!r}")
        seen.add(sid)
        if source["kind"] not in {"github", "github-release", "https"}:
            raise AcquisitionError(f"{sid}: invalid kind")
        for name in ("revision", "tree"):
            digest = source[name]
            if (
                not isinstance(digest, str)
                or len(digest) != 40
                or any(c not in "0123456789abcdef" for c in digest)
            ):
                raise AcquisitionError(f"{sid}: invalid {name}")
        parsed = urllib.parse.urlparse(str(source["upstream"]))
        if (
            parsed.scheme != "https"
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise AcquisitionError(f"{sid}: credential-free immutable HTTPS required")
        if source["kind"] in {"github", "github-release"} and parsed.netloc.lower() != "github.com":
            raise AcquisitionError(f"{sid}: github.com required")
        hosts = source["allowedHosts"]
        if (
            not isinstance(hosts, list)
            or not hosts
            or any(not isinstance(host, str) or host != host.lower() or not host for host in hosts)
            or len(hosts) != len(set(hosts))
            or parsed.hostname not in hosts
        ):
            raise AcquisitionError(f"{sid}: invalid HTTPS host allowlist")
        provenance = source["provenance"]
        if (
            not isinstance(provenance, dict)
            or set(provenance) != provenance_keys
            or any(not isinstance(provenance[key], str) or not provenance[key] for key in provenance_keys)
        ):
            raise AcquisitionError(f"{sid}: invalid provenance")
        license_ = source["license"]
        if not isinstance(license_, dict) or set(license_) != license_keys:
            raise AcquisitionError(f"{sid}: invalid license")
        if any(
            license_[k] not in {"allowed", "prohibited", "unknown"}
            for k in ("access", "runtime", "derivative", "redistribution")
        ):
            raise AcquisitionError(f"{sid}: invalid permission")
        include = source["include"]
        if not isinstance(include, list) or (source["download"] and not include):
            raise AcquisitionError(f"{sid}: invalid include")
        archive = source.get("archive")
        if archive is not None:
            if (
                not isinstance(archive, dict)
                or set(archive) != archive_keys
                or archive.get("format") != "zip"
                or not isinstance(archive.get("members"), list)
                or not archive["members"]
                or not isinstance(archive.get("totalUncompressedSize"), int)
                or archive["totalUncompressedSize"] <= 0
            ):
                raise AcquisitionError(f"{sid}: invalid archive declaration")
            member_paths = set()
            member_total = 0
            for member in archive["members"]:
                if not isinstance(member, dict) or set(member) != archive_member_keys:
                    raise AcquisitionError(f"{sid}: invalid archive member")
                member_path = safe_relative(str(member["path"])).as_posix()
                if member_path in member_paths:
                    raise AcquisitionError(f"{sid}: duplicate archive member")
                member_paths.add(member_path)
                if not isinstance(member["size"], int) or member["size"] < 0:
                    raise AcquisitionError(f"{sid}: invalid archive member size")
                member_sha = member["sha256"]
                if (
                    not isinstance(member_sha, str)
                    or len(member_sha) != 64
                    or any(c not in "0123456789abcdef" for c in member_sha)
                ):
                    raise AcquisitionError(f"{sid}: invalid archive member sha256")
                member_total += member["size"]
            if member_total != archive["totalUncompressedSize"]:
                raise AcquisitionError(f"{sid}: archive uncompressed size mismatch")
        item_keys = release_item_keys if source["kind"] == "github-release" else github_item_keys
        paths = set()
        for item in include:
            if not isinstance(item, dict) or set(item) != item_keys:
                raise AcquisitionError(f"{sid}: invalid include fields")
            path = safe_relative(str(item["path"])).as_posix()
            if path in paths:
                raise AcquisitionError(f"{sid}: duplicate include")
            paths.add(path)
            if not isinstance(item["size"], int) or item["size"] < 0:
                raise AcquisitionError(f"{sid}: invalid size")
            if not isinstance(item["mediaType"], str) or "/" not in item["mediaType"]:
                raise AcquisitionError(f"{sid}: invalid mediaType")
            sha = item["sha256"]
            if (
                not isinstance(sha, str)
                or len(sha) != 64
                or any(c not in "0123456789abcdef" for c in sha)
            ):
                raise AcquisitionError(f"{sid}: invalid sha256")
            if source["kind"] == "github-release":
                if any(
                    not isinstance(item[k], int) or item[k] <= 0 for k in ("assetId", "releaseId")
                ):
                    raise AcquisitionError(f"{sid}: invalid release identifiers")
                if not isinstance(item["tag"], str) or not item["tag"]:
                    raise AcquisitionError(f"{sid}: invalid release tag")
            else:
                blob = item["gitBlob"]
                if (
                    not isinstance(blob, str)
                    or len(blob) != 40
                    or any(c not in "0123456789abcdef" for c in blob)
                ):
                    raise AcquisitionError(f"{sid}: invalid gitBlob")
        limits = source["limits"]
        if not isinstance(limits, dict) or set(limits) != keys:
            raise AcquisitionError(f"{sid}: invalid limits")

        def cap(key: str) -> int:
            return min(limits[key], defaults[key])

        if (
            len(include) > cap("maxFiles")
            or sum(i["size"] for i in include) > cap("maxTotalBytes")
            or any(i["size"] > cap("maxFileBytes") for i in include)
        ):
            raise AcquisitionError(f"{sid}: acquisition limit exceeded")
    return value


def validate_source(source: object) -> dict[str, object]:
    """Validate one source before any direct acquisition API reads its fields."""
    if not isinstance(source, dict):
        raise AcquisitionError("source must be an object")
    limits = source.get("limits")
    if not isinstance(limits, dict):
        raise AcquisitionError("source limits are required")
    validated = validate_catalog(
        {
            "schemaVersion": "1.0.0",
            "catalogId": "direct-source-validation",
            "defaults": dict(limits),
            "sources": [source],
        }
    )
    return validated["sources"][0]


def load_catalog(path: Path):
    return validate_catalog(strict_json(path))


def redact_url(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((p.scheme, p.hostname or "", p.path, "", ""))


def _validate_https_url(url: str, allowed_hosts: Iterable[str]) -> None:
    parsed = urllib.parse.urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or parsed.hostname not in set(allowed_hosts)
    ):
        raise AcquisitionError(f"HTTPS redirect host is not allowlisted: {redact_url(url)}")


def default_transport(url: str, headers: Mapping[str, str], limit: int) -> Response:
    try:
        with urllib.request.urlopen(
            urllib.request.Request(url, headers=dict(headers)), timeout=60
        ) as r:
            declared = r.headers.get("Content-Length")
            if declared and int(declared) > limit:
                raise AcquisitionError("declared response exceeds size limit")
            body = r.read(limit + 1)
            if len(body) > limit:
                raise AcquisitionError("response exceeds size limit")
            return Response(body, dict(r.headers.items()), r.geturl())
    except (OSError, urllib.error.HTTPError, ValueError) as exc:
        if isinstance(exc, AcquisitionError):
            raise
        raise AcquisitionError(f"HTTPS request failed for {redact_url(url)}: {exc}") from exc


def git_blob_digest(content: bytes) -> str:
    return hashlib.sha1(
        b"blob " + str(len(content)).encode() + b"\0" + content, usedforsecurity=False
    ).hexdigest()


def tree_digest(files: Iterable[Mapping[str, object]]) -> str:
    inv = [[i["path"], i["size"], i.get("gitBlob"), i.get("assetId"), i["sha256"]] for i in files]
    return hashlib.sha256(
        json.dumps(inv, separators=(",", ":"), ensure_ascii=True).encode()
    ).hexdigest()


def _github_parts(source):
    parts = [p for p in urllib.parse.urlparse(str(source["upstream"])).path.split("/") if p]
    if len(parts) != 2:
        raise AcquisitionError("GitHub URL must contain owner/repository")
    return parts[0], parts[1].removesuffix(".git")


def _json(source, url, transport, limit):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "AircraftTrajectoryPredictor-uas-data",
    }
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    response = _request(source, url, headers, limit, transport)
    try:
        return json.loads(response.body), response.headers
    except json.JSONDecodeError as exc:
        raise AcquisitionError("invalid GitHub JSON") from exc


def check_archive(content: bytes, path: str, max_files: int, max_total: int) -> None:
    def check(items):
        count = total = 0
        for name, size in items:
            safe_relative(name.rstrip("/"))
            count += 1
            total += size
            if count > max_files or total > max_total:
                raise AcquisitionError(f"archive bomb limits exceeded: {path}")

    try:
        if zipfile.is_zipfile(io.BytesIO(content)):
            with zipfile.ZipFile(io.BytesIO(content)) as a:
                check((i.filename, i.file_size) for i in a.infolist() if not i.is_dir())
        elif tarfile.is_tarfile(io.BytesIO(content)):
            with tarfile.open(fileobj=io.BytesIO(content)) as a:
                for i in a.getmembers():
                    if i.issym() or i.islnk() or i.isdev():
                        raise AcquisitionError(f"unsafe archive member: {i.name}")
                check((i.name, i.size) for i in a.getmembers() if i.isfile())
    except (tarfile.TarError, zipfile.BadZipFile) as exc:
        raise AcquisitionError(f"invalid archive: {path}") from exc


def extract_declared_zip(source, archive_path: Path, destination: Path) -> dict[str, object]:
    """Safely extract an exactly declared ZIP into a private content-addressed directory."""
    source = validate_source(source)
    declaration = source.get("archive")
    if not isinstance(declaration, dict) or declaration.get("format") != "zip":
        raise AcquisitionError(f"{source.get('id')}: ZIP declaration required")
    expected = {member["path"]: member for member in declaration["members"]}
    content_key = hashlib.sha256(
        json.dumps(declaration, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    target = destination / content_key
    receipt_path = target / "receipt.json"
    if receipt_path.exists():
        receipt = strict_json(receipt_path)
        for name, member in expected.items():
            path = safe_target(target, name)
            if (
                not path.is_file()
                or path.is_symlink()
                or path.stat().st_size != member["size"]
                or hashlib.sha256(path.read_bytes()).hexdigest() != member["sha256"]
            ):
                raise AcquisitionError(f"extracted archive member drift: {name}")
        return receipt
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    stage = destination / f".{content_key}.partial"
    if stage.exists():
        raise AcquisitionError("partial archive extraction exists")
    stage.mkdir(mode=0o700)
    extracted = []
    try:
        with zipfile.ZipFile(archive_path) as archive:
            infos = [info for info in archive.infolist() if not info.is_dir()]
            actual = {safe_relative(info.filename).as_posix(): info for info in infos}
            if set(actual) != set(expected):
                raise AcquisitionError("archive member inventory drift")
            if sum(info.file_size for info in infos) != declaration["totalUncompressedSize"]:
                raise AcquisitionError("archive uncompressed size drift")
            for name, member in expected.items():
                info = actual[name]
                if info.file_size != member["size"] or info.flag_bits & 0x1:
                    raise AcquisitionError(f"unsafe or size-drifted archive member: {name}")
                target_path = safe_target(stage, name)
                digest = hashlib.sha256()
                total = 0
                target_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with archive.open(info) as src, target_path.open("xb") as dst:
                    while chunk := src.read(1024 * 1024):
                        total += len(chunk)
                        if total > member["size"]:
                            raise AcquisitionError(f"archive member exceeds declared size: {name}")
                        digest.update(chunk)
                        dst.write(chunk)
                if total != member["size"] or digest.hexdigest() != member["sha256"]:
                    raise AcquisitionError(f"archive member digest drift: {name}")
                extracted.append({"path": name, "size": total, "sha256": digest.hexdigest()})
        receipt = {
            "schemaVersion": "1.0.0",
            "source": source["id"],
            "archiveSha256": hashlib.sha256(archive_path.read_bytes()).hexdigest(),
            "contentKey": content_key,
            "totalUncompressedSize": declaration["totalUncompressedSize"],
            "members": extracted,
        }
        atomic_write(
            stage / "receipt.json", (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode()
        )
        os.replace(stage, target)
        return receipt
    except BaseException:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
        raise


def atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def safe_target(root: Path, relative: str) -> Path:
    rel = safe_relative(relative)
    root = root.absolute()
    cursor = Path(root.anchor)
    for part in root.parts[1:]:
        cursor /= part
        if cursor.is_symlink():
            raise AcquisitionError(f"symbolic-link parent rejected: {cursor}")
    target = root.joinpath(*rel.parts)
    cursor = root
    for part in rel.parts:
        cursor /= part
        if cursor.is_symlink():
            raise AcquisitionError(f"symbolic link rejected: {cursor}")
    return target


def _request(source, url: str, headers: Mapping[str, str], limit: int, transport: Transport) -> Response:
    _validate_https_url(url, source["allowedHosts"])
    response = transport(url, headers, limit)
    _validate_https_url(response.url or url, source["allowedHosts"])
    if len(response.body) > limit:
        raise AcquisitionError("response exceeds size limit")
    return response


def fetch_source(source, raw_root: Path, transport: Transport = default_transport):
    source = validate_source(source)
    if not source["download"]:
        raise AcquisitionError(f"source {source['id']} is metadata-only")
    digest = tree_digest(source["include"])
    destination = raw_root / str(source["id"]) / str(source["revision"]) / digest
    if destination.exists():
        return verify_source(source, destination)
    stage = destination.parent / f".{digest}.partial"
    if stage.exists():
        raise AcquisitionError(f"partial acquisition exists: {source['id']}")
    stage.mkdir(parents=True, mode=0o700)
    receipts = []
    try:
        owner = repo = ""
        remote = {}
        if source["kind"] == "github":
            owner, repo = _github_parts(source)
            commit, _ = _json(
                source,
                f"https://api.github.com/repos/{owner}/{repo}/git/commits/{source['revision']}",
                transport,
                1024 * 1024,
            )
            if (
                not isinstance(commit, dict)
                or commit.get("sha") != source["revision"]
                or not isinstance(commit.get("tree"), dict)
                or commit["tree"].get("sha") != source["tree"]
            ):
                raise AcquisitionError("GitHub commit/tree digest drift")
            value, _ = _json(
                source,
                f"https://api.github.com/repos/{owner}/{repo}/git/trees/{source['tree']}?recursive=1",
                transport,
                8 * 1024 * 1024,
            )
            if (
                not isinstance(value, dict)
                or value.get("truncated")
                or value.get("sha") != source["tree"]
                or not isinstance(value.get("tree"), list)
            ):
                raise AcquisitionError("GitHub tree digest drift or truncation")
            remote = {i.get("path"): i for i in value["tree"] if isinstance(i, dict)}
        elif source["kind"] == "github-release":
            owner, repo = _github_parts(source)
        for item in source["include"]:
            path = str(item["path"])
            if source["kind"] == "github":
                meta = remote.get(path)
                if (
                    not isinstance(meta, dict)
                    or meta.get("type") != "blob"
                    or meta.get("mode") == "120000"
                ):
                    raise AcquisitionError(f"symlink/submodule/non-blob rejected: {path}")
                if meta.get("sha") != item["gitBlob"] or meta.get("size") != item["size"]:
                    raise AcquisitionError(f"GitHub metadata drift: {path}")
                if len(source["include"]) > 50:
                    response = _request(
                        source,
                        f"https://raw.githubusercontent.com/{owner}/{repo}/{source['revision']}/{urllib.parse.quote(path)}",
                        {"User-Agent": "AircraftTrajectoryPredictor-observation-data"},
                        int(item["size"]),
                        transport,
                    )
                    content, headers = response.body, response.headers
                else:
                    value, headers = _json(
                        source,
                        f"https://api.github.com/repos/{owner}/{repo}/git/blobs/{item['gitBlob']}",
                        transport,
                        int(item["size"]) * 2 + 4096,
                    )
                    if (
                        not isinstance(value, dict)
                        or value.get("encoding") != "base64"
                        or not isinstance(value.get("content"), str)
                    ):
                        raise AcquisitionError(f"invalid blob: {path}")
                    try:
                        content = base64.b64decode("".join(value["content"].split()), validate=True)
                    except binascii.Error as exc:
                        raise AcquisitionError(f"invalid base64: {path}") from exc
            elif source["kind"] == "github-release":
                release, _ = _json(
                    source,
                    f"https://api.github.com/repos/{owner}/{repo}/releases/tags/{urllib.parse.quote(item['tag'])}",
                    transport,
                    4 * 1024 * 1024,
                )
                assets = release.get("assets", []) if isinstance(release, dict) else []
                meta = next((a for a in assets if a.get("id") == item["assetId"]), None)
                expected_digest = "sha256:" + item["sha256"]
                if (
                    release.get("id") != item["releaseId"]
                    or not isinstance(meta, dict)
                    or meta.get("name") != path
                    or meta.get("size") != item["size"]
                    or (meta.get("digest") not in (None, "", expected_digest))
                ):
                    raise AcquisitionError(f"GitHub release metadata drift: {path}")
                response = _request(
                    source,
                    f"https://api.github.com/repos/{owner}/{repo}/releases/assets/{item['assetId']}",
                    {
                        "Accept": "application/octet-stream",
                        "User-Agent": "AircraftTrajectoryPredictor-observation-data",
                    },
                    int(item["size"]),
                    transport,
                )
                content, headers = response.body, response.headers
            else:
                response = _request(
                    source,
                    str(source["upstream"]),
                    {"User-Agent": "AircraftTrajectoryPredictor-observation-data"},
                    int(item["size"]),
                    transport,
                )
                content, headers = response.body, response.headers
            sha = hashlib.sha256(content).hexdigest()
            if (
                len(content) != item["size"]
                or sha != item["sha256"]
                or ("gitBlob" in item and git_blob_digest(content) != item["gitBlob"])
            ):
                raise AcquisitionError(f"content digest drift: {path}")
            check_archive(
                content,
                path,
                int(source["limits"]["maxFiles"]),
                int(source["limits"]["maxTotalBytes"]),
            )
            atomic_write(safe_target(stage, path), content)
            receipts.append(
                {
                    "path": path,
                    "size": len(content),
                    **(
                        {"gitBlob": item["gitBlob"]}
                        if "gitBlob" in item
                        else {"assetId": item["assetId"]}
                    ),
                    "sha256": sha,
                    "etag": headers.get("ETag"),
                    "lastModified": headers.get("Last-Modified"),
                }
            )
        receipt = {
            "schemaVersion": "1.0.0",
            "source": source["id"],
            "revision": source["revision"],
            "tree": source["tree"],
            "treeSha256": digest,
            "files": receipts,
        }
        atomic_write(
            stage / "receipt.json", (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode()
        )
        os.replace(stage, destination)
        return receipt
    except BaseException:
        if stage.exists():
            for directory, _, files in os.walk(stage, topdown=False):
                for name in files:
                    Path(directory, name).unlink()
                Path(directory).rmdir()
        raise


def verify_source(source, destination: Path):
    source = validate_source(source)
    if destination.is_symlink() or not destination.is_dir():
        raise AcquisitionError(f"source directory missing: {source['id']}")
    receipt = strict_json(destination / "receipt.json")
    digest = tree_digest(source["include"])
    if (
        receipt.get("source") != source["id"]
        or receipt.get("revision") != source["revision"]
        or receipt.get("treeSha256") != digest
    ):
        raise AcquisitionError(f"receipt drift: {source['id']}")
    expected = {i["path"]: i for i in source["include"]}
    actual = set()
    for directory, names, files in os.walk(destination, followlinks=False):
        if any(Path(directory, n).is_symlink() for n in names):
            raise AcquisitionError("symbolic-link directory rejected")
        for name in files:
            path = Path(directory, name)
            if stat.S_ISLNK(path.lstat().st_mode) or not stat.S_ISREG(path.lstat().st_mode):
                raise AcquisitionError("non-regular file rejected")
            rel = path.relative_to(destination).as_posix()
            if rel == "receipt.json":
                continue
            actual.add(rel)
            item = expected.get(rel)
            if (
                item is None
                or path.stat().st_size != item["size"]
                or hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]
            ):
                raise AcquisitionError(f"content digest drift: {rel}")
    if actual != set(expected):
        raise AcquisitionError(f"file inventory drift: {source['id']}")
    return receipt
