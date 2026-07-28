import importlib.util
import io
import stat
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "check_distribution.py"
SPEC = importlib.util.spec_from_file_location("check_distribution", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_built_distribution_manifests() -> None:
    artifacts = sorted(Path("dist").glob("*.whl")) + sorted(Path("dist").glob("*.tar.gz"))
    if not artifacts:
        pytest.skip("build artifacts are checked by the release job")
    failures = {
        artifact.name: errors for artifact in artifacts if (errors := MODULE.validate(artifact))
    }
    assert not failures


def test_pytest_excludes_external_bada_data() -> None:
    import tomllib

    with Path("pyproject.toml").open("rb") as stream:
        pytest_options = tomllib.load(stream)["tool"]["pytest"]["ini_options"]

    excluded = pytest_options.get("norecursedirs", [])
    assert "FlightDynamics/Home/Bada381DataFiles" in excluded
    assert "FlightDynamics/Home/Tests" not in excluded
    assert "tests" not in excluded


def test_local_agent_state_is_gitignored() -> None:
    result = subprocess.run(
        ["git", "check-ignore", "--quiet", ".omc/state/subagent-tracking.json"],
        cwd=Path(__file__).parents[1],
        check=False,
    )
    assert result.returncode == 0


def test_uas_raw_cache_and_large_formats_are_forbidden() -> None:
    assert MODULE._is_forbidden("Home/UAS/PublicData/raw/source/log.ulg")
    assert MODULE._is_forbidden("datasets/terrain.tif")
    assert MODULE._is_forbidden("datasets/telemetry.hdf5")


def test_source_distribution_requires_canonical_and_compatibility_tutorials() -> None:
    assert "docs/TUTORIAL.md" in MODULE.REQUIRED_PATH_SUFFIXES
    assert "docs/TUTORIAL.zh-CN.md" in MODULE.REQUIRED_PATH_SUFFIXES


def _wheel(path: Path, entries: list[tuple[str, int]]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, mode in entries:
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = mode << 16
            archive.writestr(info, b"x")
    return path


def _sdist(path: Path, entries: list[tarfile.TarInfo]) -> Path:
    with tarfile.open(path, "w:gz") as archive:
        for info in entries:
            archive.addfile(info, io.BytesIO(b"x" * info.size) if info.isfile() else None)
    return path


@pytest.mark.parametrize(
    "name",
    [
        "pkg/BADA.GPF",
        "pkg/bada.gpf",
        "pkg/A320.OpF",
        "pkg/ReLeAsEsUmMaRy.txt",
        "pkg/sYnOnYm-extra.LsT",
        "pkg/output.tmp",
        "pkg/ResultsFiles/result.kml",
    ],
)
def test_known_private_generated_and_backup_payloads_are_forbidden(name: str) -> None:
    assert MODULE._is_forbidden(name)


@pytest.mark.parametrize(
    "name, reason",
    [
        ("/absolute/file.py", "absolute path"),
        ("C:/absolute/file.py", "absolute path"),
        ("pkg/../file.py", "parent component"),
        ("pkg\\file.py", "non-POSIX separator"),
        ("pkg/file.py\x00hidden", "NUL byte"),
        ("pkg//file.py", "empty"),
    ],
)
def test_scanner_rejects_unsafe_member_names_without_echoing_them(name: str, reason: str) -> None:
    _, errors = MODULE.scan_names([name])
    joined = " ".join(errors)
    assert reason in joined
    assert name not in joined


def test_scanner_rejects_case_and_unicode_normalized_duplicates() -> None:
    _, errors = MODULE.scan_names(
        ["pkg/Caf\N{LATIN SMALL LETTER E WITH ACUTE}.txt", "PKG/Cafe\u0301.txt"]
    )
    assert any("normalized duplicate" in error for error in errors)


def test_wheel_rejects_symlink_and_unsafe_path(tmp_path: Path) -> None:
    artifact = _wheel(
        tmp_path / "malicious.whl",
        [
            ("pkg/link", stat.S_IFLNK | 0o777),
            ("pkg/../escape.py", stat.S_IFREG | 0o644),
        ],
    )
    errors = MODULE.validate(artifact)
    assert any("non-regular" in error for error in errors)
    assert any("unsafe member paths" in error for error in errors)
    assert all("escape.py" not in error for error in errors)


@pytest.mark.parametrize(
    "entry_type", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE, tarfile.CHRTYPE]
)
def test_sdist_rejects_links_fifo_and_devices(tmp_path: Path, entry_type: bytes) -> None:
    info = tarfile.TarInfo("project/special")
    info.type = entry_type
    if entry_type in {tarfile.SYMTYPE, tarfile.LNKTYPE}:
        info.linkname = "project/target"
    artifact = _sdist(tmp_path / "malicious.tar.gz", [info])
    errors = MODULE.validate(artifact)
    assert any("link, device, FIFO" in error for error in errors)


def test_repository_policy_rejects_all_generated_outputs_and_backups() -> None:
    tracked = MODULE.tracked_paths(Path(__file__).parents[1])
    assert not MODULE.validate_repository_paths(tracked)
    assert MODULE.validate_repository_paths(tracked + ["FlightDynamics/Home/ResultsFiles/new.kml"])
    assert MODULE.validate_repository_paths(tracked + ["src/new-file.py.bak"])


def test_tracked_tree_cli_succeeds_without_artifacts() -> None:
    result = subprocess.run(
        ["python", str(SCRIPT), "--tracked-tree"],
        cwd=Path(__file__).parents[1],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert result.stdout == "tracked-tree: OK\n"
    assert result.stderr == ""


def test_tracked_tree_cli_remains_composable_with_artifacts(tmp_path: Path) -> None:
    artifact = _wheel(tmp_path / "unsafe.whl", [("pkg/output.bak", stat.S_IFREG | 0o644)])
    result = subprocess.run(
        ["python", str(SCRIPT), "--tracked-tree", str(artifact)],
        cwd=Path(__file__).parents[1],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "tracked-tree: OK" in result.stdout
    assert "unsafe.whl: ERROR:" in result.stdout
    assert "output.bak" not in result.stdout


def test_artifact_cli_remains_compatible_without_tracked_tree(tmp_path: Path) -> None:
    artifact = _wheel(tmp_path / "unsafe.whl", [("pkg/output.bak", stat.S_IFREG | 0o644)])
    result = subprocess.run(
        ["python", str(SCRIPT), str(artifact)],
        cwd=Path(__file__).parents[1],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert result.stdout.startswith("unsafe.whl: ERROR:")
    assert "tracked-tree" not in result.stdout
    assert "output.bak" not in result.stdout
