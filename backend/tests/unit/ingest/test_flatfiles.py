from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from fixtures.fake_sources import FakeObjectStore
from fixtures.ingest_factory import (
    build_raw_archive,
    csv_gz,
    flatfile_key,
    nyse_sessions,
    snapshot_tree,
)
from noam.core.clock import FixedClock
from noam.data.ingest.flatfiles import (
    PlannedFile,
    download_one,
    list_remote,
    plan_downloads,
    run_flatfiles,
)
from noam.data.ingest.layout import Dataset, RawLayout
from noam.data.ingest.listing import RemoteObject, latest_listing, read_listing

CLOCK = FixedClock(datetime(2026, 12, 12, 9, 0, tzinfo=UTC))
LOG = logging.getLogger("test.flatfiles")
SESSIONS = nyse_sessions("2024-01-02", "2024-01-12")  # 9 sessions
START, END = date(2017, 1, 1), date(2026, 12, 31)


def no_sleep(_: float) -> None:
    return None


def remote_objects(
    datasets: tuple[Dataset, ...] = ("day", "minute"), rows: int = 3
) -> dict[str, bytes]:
    return {flatfile_key(ds, d): csv_gz(rows) for ds in datasets for d in SESSIONS}


def run(layout: RawLayout, store: FakeObjectStore, **kwargs: object) -> bool:
    params: dict[str, object] = {
        "start": START,
        "end": END,
        "workers": 2,
        "simulation": False,
        "repair": False,
        "clock": CLOCK,
        "log": LOG,
        "bucket_label": "flatfiles",
        "sleep": no_sleep,
    }
    params.update(kwargs)
    datasets = params.pop("datasets", ("day", "minute"))
    return run_flatfiles(layout, store, datasets, **params)  # type: ignore[arg-type]


def test_list_remote_ignores_non_daily_keys_and_sorts() -> None:
    objects = remote_objects(("day",))
    objects["us_stocks_sip/day_aggs_v1/README.txt"] = b"x"
    remote = list_remote(FakeObjectStore(objects), "day")
    assert [o.session for o in remote] == SESSIONS


def test_fresh_download_writes_files_and_appends_listing(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    store = FakeObjectStore(remote_objects())
    assert run(layout, store)
    for ds in ("day", "minute"):
        for d in SESSIONS:
            assert layout.local_path(ds, flatfile_key(ds, d)).read_bytes() == csv_gz(3)
        listing = latest_listing(layout, ds)
        assert listing is not None
        assert listing.parent.name == "_listings"
        assert listing.name == "listing_20261212T090000Z.csv"
        assert [o.session for o in read_listing(listing)] == SESSIONS
    assert not list(tmp_path.rglob("*.part"))


def test_second_run_is_idempotent(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    store = FakeObjectStore(remote_objects())
    assert run(layout, store)
    first = len(store.downloads)
    data_files = {k: v for k, v in snapshot_tree(layout.raw).items() if "_listings" not in k}
    later = FakeObjectStore(remote_objects())
    assert run(layout, later, clock=FixedClock(datetime(2026, 12, 13, tzinfo=UTC)))
    assert first == 2 * len(SESSIONS)
    assert later.downloads == []
    assert {
        k: v for k, v in snapshot_tree(layout.raw).items() if "_listings" not in k
    } == data_files


def test_kit_listing_and_existing_files_are_never_modified(tmp_path: Path) -> None:
    archive = build_raw_archive(tmp_path, SESSIONS[:5], with_side_sources=False)
    before = snapshot_tree(archive.layout.raw)
    store = FakeObjectStore(remote_objects())
    assert run(archive.layout, store)
    after = snapshot_tree(archive.layout.raw)
    for path, stat in before.items():
        assert after[path] == stat  # kit listing and the 5 existing sessions untouched
    assert len(store.downloads) == 2 * (len(SESSIONS) - 5)


def test_simulation_writes_nothing(tmp_path: Path) -> None:
    archive = build_raw_archive(tmp_path, SESSIONS[:3], with_side_sources=False)
    before = snapshot_tree(tmp_path)
    store = FakeObjectStore(remote_objects())
    assert run(archive.layout, store, simulation=True)
    assert store.downloads == []
    assert snapshot_tree(tmp_path) == before
    assert not archive.layout.listings_dir("day").exists()


def test_simulation_on_empty_root_creates_no_directory(tmp_path: Path) -> None:
    store = FakeObjectStore(remote_objects())
    assert run(RawLayout(tmp_path), store, simulation=True)
    assert list(tmp_path.iterdir()) == []


def test_size_mismatch_is_refused_without_repair(tmp_path: Path) -> None:
    archive = build_raw_archive(tmp_path, SESSIONS, datasets=("day",), with_side_sources=False)
    bad = archive.path("day", SESSIONS[0])
    bad.write_bytes(b"corrupted")
    store = FakeObjectStore(remote_objects(("day",)))
    assert not run(archive.layout, store, datasets=("day",))
    assert bad.read_bytes() == b"corrupted"
    assert store.downloads == []


def test_repair_replaces_size_mismatch(tmp_path: Path) -> None:
    archive = build_raw_archive(tmp_path, SESSIONS, datasets=("day",), with_side_sources=False)
    bad = archive.path("day", SESSIONS[0])
    bad.write_bytes(b"corrupted")
    store = FakeObjectStore(remote_objects(("day",)))
    assert run(archive.layout, store, datasets=("day",), repair=True)
    assert bad.read_bytes() == csv_gz(3)
    assert store.downloads == [flatfile_key("day", SESSIONS[0])]


def test_plan_respects_period(tmp_path: Path) -> None:
    store = FakeObjectStore(remote_objects(("day",)))
    remote = list_remote(store, "day")
    plan = plan_downloads(
        RawLayout(tmp_path), "day", remote, SESSIONS[2], SESSIONS[4], repair=False
    )
    assert plan.targets == 3
    assert [p.obj.session for p in plan.todo] == SESSIONS[2:5]


def test_denied_files_are_reported_not_fatal(tmp_path: Path) -> None:
    objects = remote_objects(("day",))
    denied = {flatfile_key("day", SESSIONS[0])}
    store = FakeObjectStore(objects, denied=denied)
    assert run(RawLayout(tmp_path), store, datasets=("day",))
    layout = RawLayout(tmp_path)
    assert not layout.local_path("day", flatfile_key("day", SESSIONS[0])).exists()
    assert not list(tmp_path.rglob("*.part"))


def test_transient_errors_are_retried(tmp_path: Path) -> None:
    key = flatfile_key("day", SESSIONS[0])
    store = FakeObjectStore(remote_objects(("day",)), fail_times={key: 2})
    assert run(RawLayout(tmp_path), store, datasets=("day",))
    assert RawLayout(tmp_path).local_path("day", key).exists()


def test_persistent_size_error_fails_and_leaves_no_part(tmp_path: Path) -> None:
    key = flatfile_key("day", SESSIONS[0])
    store = FakeObjectStore(remote_objects(("day",)), wrong_size={key})
    assert not run(RawLayout(tmp_path), store, datasets=("day",))
    assert not RawLayout(tmp_path).local_path("day", key).exists()
    assert not list(tmp_path.rglob("*.part"))


def test_download_one_refuses_to_overwrite_without_repair(tmp_path: Path) -> None:
    key = flatfile_key("day", SESSIONS[0])
    store = FakeObjectStore({key: csv_gz(3)})
    local = RawLayout(tmp_path).local_path("day", key)
    local.parent.mkdir(parents=True)
    local.write_bytes(b"existing")
    item = PlannedFile(RemoteObject(key, len(csv_gz(3)), SESSIONS[0]), local, replace=False)
    with pytest.raises(FileExistsError):
        download_one(store, item, sleep=no_sleep)
    assert local.read_bytes() == b"existing"


def test_overnight_daily_change_is_logged(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    sessions = nyse_sessions("2026-12-03", "2026-12-09")  # 3, 4, 7, 8, 9 December
    objects = {flatfile_key(ds, d): csv_gz(3) for ds in ("day", "minute") for d in sessions}
    log = logging.getLogger("test.flatfiles.overnight")
    with caplog.at_level(logging.WARNING, logger=log.name):
        assert run(RawLayout(tmp_path), FakeObjectStore(objects), simulation=True, log=log)
    warnings = [r.getMessage() for r in caplog.records if "overnight" in r.getMessage()]
    assert warnings == [
        "Attention : depuis le 2026-12-07, la barre daily Massive commence à 21 h ET la veille "
        "(session overnight incluse). 3 fichier(s) day concerné(s) ici "
        "(2026-12-07, 2026-12-08, 2026-12-09) : NON comparables à l'historique RTH. "
        "Le daily RTH devra être reconstruit depuis la minute (P1-02). "
        "Les fichiers bruts sont conservés tels quels."
    ]


def test_no_overnight_warning_before_the_change(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    log = logging.getLogger("test.flatfiles.no_overnight")
    with caplog.at_level(logging.WARNING, logger=log.name):
        assert run(RawLayout(tmp_path), FakeObjectStore(remote_objects()), simulation=True, log=log)
    assert not [r for r in caplog.records if "overnight" in r.getMessage()]
