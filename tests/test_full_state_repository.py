from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from Home.Persistence.full_state import (
    ArtifactCorruptError,
    FullStateRepository,
    build_full_state_index,
    index_path,
)


def _write_artifact(path: Path, total: int, *, trailing_newline: bool = True) -> None:
    with path.open("w", encoding="utf-8") as stream:
        stream.write('{"record_type":"metadata","schema_version":"test"}\n')
        for row in range(total):
            stream.write(f'{{"row":{row}}}')
            if trailing_newline or row + 1 < total:
                stream.write("\n")


@pytest.mark.parametrize("total", [10_000, 100_000, 1_000_000])
def test_indexed_pages_scale_to_large_artifacts_with_bounded_parsing(tmp_path, total):
    path = tmp_path / "state.jsonl"
    _write_artifact(path, total)
    build_full_state_index(path, stride=1000)

    for offset in (0, total // 2, total - 3, total + 1):
        parsed = 0

        def observed():
            nonlocal parsed
            parsed += 1

        page = FullStateRepository(on_line_parsed=observed).page(path, offset=offset, limit=3)
        expected = list(range(offset, min(offset + 3, total)))
        assert [item["row"] for item in page.items] == expected
        assert page.total == total
        assert page.next_offset == (offset + 3 if offset + 3 < total else None)
        assert parsed <= 1004


def test_unindexed_artifact_falls_back_to_streaming_and_ignores_metadata(tmp_path):
    path = tmp_path / "legacy.jsonl"
    _write_artifact(path, 10)
    page = FullStateRepository().page(path, offset=8, limit=10)
    assert page.metadata["record_type"] == "metadata"
    assert [item["row"] for item in page.items] == [8, 9]
    assert page.total == 10
    assert page.next_offset is None


def test_indexed_artifact_accepts_missing_trailing_newline(tmp_path):
    path = tmp_path / "state.jsonl"
    _write_artifact(path, 10, trailing_newline=False)
    build_full_state_index(path, stride=4)
    page = FullStateRepository().page(path, offset=8, limit=10)
    assert [item["row"] for item in page.items] == [8, 9]
    assert page.total == 10 and page.next_offset is None


def test_index_contains_integrity_and_sparse_offset_contract(tmp_path):
    path = tmp_path / "state.jsonl"
    _write_artifact(path, 10)
    sidecar = build_full_state_index(path, stride=4)
    value = json.loads(sidecar.read_text())
    assert set(value) == {"schemaVersion", "total", "stride", "byteOffsets", "fileSize", "sha256"}
    assert value["schemaVersion"] == "full-state-index-v1"
    assert value["total"] == 10 and value["stride"] == 4
    assert len(value["byteOffsets"]) == 3
    assert value["fileSize"] == path.stat().st_size
    assert len(value["sha256"]) == 64


def test_corrupt_row_and_digest_mismatch_are_typed(tmp_path):
    corrupt = tmp_path / "corrupt.jsonl"
    corrupt.write_text('{"record_type":"metadata"}\n{bad}', encoding="utf-8")
    with pytest.raises(ArtifactCorruptError):
        FullStateRepository().page(corrupt, offset=0, limit=1)

    path = tmp_path / "indexed.jsonl"
    _write_artifact(path, 3)
    build_full_state_index(path)
    path.write_text(path.read_text() + '{"row":3}\n', encoding="utf-8")
    with pytest.raises(ArtifactCorruptError, match="digest"):
        FullStateRepository().page(path, offset=0, limit=1)


def test_concurrent_readers_share_immutable_index(tmp_path):
    path = tmp_path / "state.jsonl"
    _write_artifact(path, 10_000)
    build_full_state_index(path, stride=128)
    before = index_path(path).read_bytes()

    def read(offset):
        return FullStateRepository().page(path, offset=offset, limit=2)

    with ThreadPoolExecutor(max_workers=8) as pool:
        pages = list(pool.map(read, range(0, 8000, 1000)))
    assert [[item["row"] for item in page.items] for page in pages] == [[x, x + 1] for x in range(0, 8000, 1000)]
    assert index_path(path).read_bytes() == before
