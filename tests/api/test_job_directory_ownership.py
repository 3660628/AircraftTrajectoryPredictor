from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import pytest
from Home.api.jobs import JobNotFoundError, SerialJobManager
from Home.api.schemas import Artifact, SimulationOutput, SimulationRequest, SimulationSummary

pytestmark = pytest.mark.api


class DirectoryOwningService:
    def simulate(self, request: SimulationRequest, artifact_dir: Path) -> SimulationOutput:
        assert not artifact_dir.exists()
        artifact_dir.mkdir(parents=True, exist_ok=False)
        artifact = artifact_dir / "trajectory.json"
        artifact.write_text("{}\n", encoding="utf-8")
        (artifact_dir / "manifest.json").write_text(
            json.dumps({"schemaVersion": "2.0.0", "artifacts": []}) + "\n",
            encoding="utf-8",
        )
        return SimulationOutput(
            summary=SimulationSummary(
                elapsed_time_seconds=1,
                distance_meters=1,
                initial_mass_kg=request.mass_kg,
                final_mass_kg=request.mass_kg,
                flight_type=request.vehicle_family,
                sample_count=0,
            ),
            artifacts=[
                Artifact(
                    id=artifact.name.encode().hex(),
                    name=artifact.name,
                    media_type="application/json",
                    size_bytes=artifact.stat().st_size,
                )
            ],
        )


def _wait(manager: SerialJobManager, job_id: str):
    for _ in range(100):
        job = manager.get(job_id)
        if job.state.value not in {"queued", "running"}:
            return job
        time.sleep(0.01)
    raise AssertionError("job did not finish")


def test_job_metadata_and_run_artifacts_have_separate_directory_owners(tmp_path):
    request = SimulationRequest(route="ADEP/LFBO-ADES/LFPO")
    manager = SerialJobManager(DirectoryOwningService(), tmp_path, explicit_root=True)
    job_id = manager.submit(request).id
    assert _wait(manager, job_id).state.value == "succeeded"

    job_directory = tmp_path / job_id
    run_directory = job_directory / "run"
    assert (job_directory / "job.json").is_file()
    assert (run_directory / "manifest.json").is_file()

    output = manager.result(job_id)
    artifact = output.artifacts[0]
    assert manager.artifact(job_id, artifact.id)[0] == run_directory / artifact.name
    assert manager.manifest(job_id)["schemaVersion"] == "2.0.0"
    assert manager.report(job_id)["id"] == job_id
    manager.close()

    restarted = SerialJobManager(DirectoryOwningService(), tmp_path, explicit_root=True)
    assert restarted.result(job_id).summary.distance_meters == 1
    assert restarted.artifact(job_id, artifact.id)[0] == run_directory / artifact.name
    restarted.delete(job_id)
    assert not job_directory.exists()
    restarted.close()


def test_restart_reads_legacy_flat_artifact_layout(tmp_path):
    request = SimulationRequest(route="ADEP/LFBO-ADES/LFPO")
    manager = SerialJobManager(DirectoryOwningService(), tmp_path, explicit_root=True)
    job_id = manager.submit(request).id
    assert _wait(manager, job_id).state.value == "succeeded"
    output = manager.result(job_id)
    manager.close()

    job_directory = tmp_path / job_id
    run_directory = job_directory / "run"
    for path in run_directory.iterdir():
        path.replace(job_directory / path.name)
    run_directory.rmdir()

    restarted = SerialJobManager(DirectoryOwningService(), tmp_path, explicit_root=True)
    artifact = output.artifacts[0]
    assert restarted.artifact(job_id, artifact.id)[0] == job_directory / artifact.name
    assert restarted.manifest(job_id)["schemaVersion"] == "2.0.0"
    assert restarted.report(job_id)["id"] == job_id
    restarted.close()


def test_artifact_download_rejects_tampering_and_symlink(tmp_path):
    request = SimulationRequest(route="ADEP/LFBO-ADES/LFPO")
    manager = SerialJobManager(DirectoryOwningService(), tmp_path, explicit_root=True)
    job_id = manager.submit(request).id
    assert _wait(manager, job_id).state.value == "succeeded"
    artifact = manager.result(job_id).artifacts[0]
    path = manager.artifact(job_id, artifact.id)[0]

    path.write_text("tampered", encoding="utf-8")
    with pytest.raises(JobNotFoundError, match="artifact not found"):
        manager.artifact(job_id, artifact.id)

    path.unlink()
    outside = tmp_path / "outside.json"
    outside.write_text("{}\n", encoding="utf-8")
    path.symlink_to(outside)
    with pytest.raises(JobNotFoundError, match="artifact not found"):
        manager.artifact(job_id, artifact.id)
    manager.close()


def test_persisted_artifact_digest_survives_restart(tmp_path):
    request = SimulationRequest(route="ADEP/LFBO-ADES/LFPO")
    manager = SerialJobManager(DirectoryOwningService(), tmp_path, explicit_root=True)
    job_id = manager.submit(request).id
    assert _wait(manager, job_id).state.value == "succeeded"
    artifact = manager.result(job_id).artifacts[0]
    path = manager.artifact(job_id, artifact.id)[0]
    expected = hashlib.sha256(path.read_bytes()).hexdigest()
    manager.close()

    stored = json.loads((tmp_path / job_id / "job.json").read_text())
    assert stored["artifact_integrity"][artifact.id]["sha256"] == expected
    path.write_text("same-size-bad", encoding="utf-8")
    restarted = SerialJobManager(DirectoryOwningService(), tmp_path, explicit_root=True)
    with pytest.raises(JobNotFoundError, match="artifact not found"):
        restarted.artifact(job_id, artifact.id)
    restarted.close()
