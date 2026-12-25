"""Local storage: key validation, atomic writes, assembly and deletion guards."""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

import pytest

from app.storage.local import LocalStorage, StorageFull, UnsafeStorageKey


@pytest.fixture()
def storage(tmp_path: Path) -> LocalStorage:
    return LocalStorage(tmp_path / "storage", min_free_bytes=0)


@pytest.mark.parametrize(
    "key",
    [
        "../escape",
        "sessions/../../escape",
        "/absolute",
        "C:/windows/system32",
        "sessions/ok/../../..",
        "sessions/bad\\segment",
        "sessions//double",
        "sessions/./dot",
        "",
        "Uppercase/Key",
    ],
)
def test_unsafe_keys_are_rejected(storage: LocalStorage, key: str) -> None:
    with pytest.raises(UnsafeStorageKey):
        storage.path_for(key)


def test_generated_keys_stay_inside_the_root(storage: LocalStorage) -> None:
    session_id = uuid.uuid4()
    asset_id = uuid.uuid4()
    key = storage.asset_key(session_id, "input", asset_id)
    assert key.startswith("sessions/")
    assert storage.path_for(key).is_relative_to(storage.root)


def test_part_write_commit_and_enumeration(storage: LocalStorage) -> None:
    session_id, upload_id = uuid.uuid4(), uuid.uuid4()
    for index in (0, 1, 2):
        key = storage.part_key(session_id, upload_id, index)
        with storage.open_part(key) as writer:
            writer.write(bytes([index]) * 10)
            writer.commit()

    assert storage.received_parts(session_id, upload_id, 4) == [0, 1, 2]
    assert storage.part_size(session_id, upload_id, 1) == 10


def test_aborted_part_write_leaves_nothing_behind(storage: LocalStorage) -> None:
    session_id, upload_id = uuid.uuid4(), uuid.uuid4()
    key = storage.part_key(session_id, upload_id, 0)
    with pytest.raises(RuntimeError):
        with storage.open_part(key) as writer:
            writer.write(b"partial")
            raise RuntimeError("client disconnected")

    assert storage.received_parts(session_id, upload_id, 1) == []
    directory = storage.path_for(storage.upload_prefix(session_id, upload_id))
    assert list(directory.glob("*")) == []


def test_assemble_returns_size_and_hash(storage: LocalStorage) -> None:
    session_id, upload_id = uuid.uuid4(), uuid.uuid4()
    payloads = [b"hello ", b"world"]
    for index, payload in enumerate(payloads):
        with storage.open_part(storage.part_key(session_id, upload_id, index)) as writer:
            writer.write(payload)
            writer.commit()

    destination = storage.asset_key(session_id, "input", uuid.uuid4())
    size, checksum = storage.assemble(
        [storage.part_key(session_id, upload_id, index) for index in range(2)],
        destination,
        max_bytes=100,
    )
    assert size == 11
    assert len(checksum) == 64
    assert storage.size(destination) == 11
    assert storage.sha256(destination) == checksum


def test_assemble_enforces_the_size_cap_and_cleans_up(storage: LocalStorage) -> None:
    session_id, upload_id = uuid.uuid4(), uuid.uuid4()
    with storage.open_part(storage.part_key(session_id, upload_id, 0)) as writer:
        writer.write(b"x" * 64)
        writer.commit()

    destination = storage.asset_key(session_id, "input", uuid.uuid4())
    with pytest.raises(StorageFull):
        storage.assemble([storage.part_key(session_id, upload_id, 0)], destination, max_bytes=10)
    assert not storage.exists(destination)


def test_assemble_rejects_an_empty_upload(storage: LocalStorage) -> None:
    session_id, upload_id = uuid.uuid4(), uuid.uuid4()
    with storage.open_part(storage.part_key(session_id, upload_id, 0)) as writer:
        writer.commit()
    destination = storage.asset_key(session_id, "input", uuid.uuid4())
    with pytest.raises(StorageFull):
        storage.assemble([storage.part_key(session_id, upload_id, 0)], destination, max_bytes=10)


def test_delete_prefix_refuses_broad_prefixes(storage: LocalStorage) -> None:
    with pytest.raises(UnsafeStorageKey):
        storage.delete_prefix("sessions")
    with pytest.raises(UnsafeStorageKey):
        storage.delete_prefix("sessions/abc")


def test_delete_prefix_removes_only_the_upload(storage: LocalStorage) -> None:
    session_id = uuid.uuid4()
    first, second = uuid.uuid4(), uuid.uuid4()
    for upload_id in (first, second):
        with storage.open_part(storage.part_key(session_id, upload_id, 0)) as writer:
            writer.write(b"x")
            writer.commit()

    storage.delete_prefix(storage.upload_prefix(session_id, first))
    assert storage.received_parts(session_id, first, 1) == []
    assert storage.received_parts(session_id, second, 1) == [0]


def test_promote_moves_the_blob_atomically(storage: LocalStorage) -> None:
    session_id = uuid.uuid4()
    work = f"sessions/{session_id.hex}/work/tmp.bin"
    storage.write_bytes(work, b"payload")
    final = storage.asset_key(session_id, "output", uuid.uuid4())
    storage.promote(work, final)
    assert storage.exists(final)
    assert not storage.exists(work)


def test_capacity_check_refuses_to_cross_the_reserve(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path / "storage", min_free_bytes=10**18)
    with pytest.raises(StorageFull):
        storage.ensure_capacity(1)


def test_ready_probe_creates_and_cleans_up(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path / "storage")
    storage.ensure_ready()
    assert storage.root.is_dir()
    assert not any(storage.root.glob(".ready-*"))


def test_sweep_stale_files_removes_old_work_and_tmp_only(storage: LocalStorage) -> None:
    session_id = uuid.uuid4()
    now = time.time()
    old_ts = now - 7200
    fresh_ts = now - 60

    stale_work = storage.path_for(f"sessions/{session_id.hex}/work/stale.bin")
    fresh_work = storage.path_for(f"sessions/{session_id.hex}/work/active.bin")
    stale_work.parent.mkdir(parents=True, exist_ok=True)
    stale_work.write_bytes(b"orphaned-work")
    fresh_work.write_bytes(b"active-work")
    os.utime(stale_work, (old_ts, old_ts))
    os.utime(fresh_work, (fresh_ts, fresh_ts))

    live_input = storage.path_for(storage.asset_key(session_id, "input", uuid.uuid4()))
    live_input.parent.mkdir(parents=True, exist_ok=True)
    live_input.write_bytes(b"live-input")
    os.utime(live_input, (old_ts, old_ts))

    stale_tmp = live_input.with_name(f".{live_input.name}.deadbeef.tmp")
    stale_tmp.write_bytes(b"partial-assembly")
    os.utime(stale_tmp, (old_ts, old_ts))

    removed = storage.sweep_stale_files(max_age_seconds=3600, now=now)

    assert removed == 2
    assert not stale_work.exists()
    assert not stale_tmp.exists()
    assert fresh_work.exists()
    assert live_input.exists()


def test_sweep_stale_files_prunes_empty_session_directories(storage: LocalStorage) -> None:
    session_id = uuid.uuid4()
    now = time.time()
    old_ts = now - 7200

    stale_work = storage.path_for(f"sessions/{session_id.hex}/work/crashed.bin")
    stale_work.parent.mkdir(parents=True, exist_ok=True)
    stale_work.write_bytes(b"crashed")
    os.utime(stale_work, (old_ts, old_ts))

    removed = storage.sweep_stale_files(max_age_seconds=3600, now=now)

    assert removed == 1
    assert not stale_work.exists()
    assert not (storage.root / "sessions" / session_id.hex).exists()
