"""What goes when the disk fills up is a closed list. Above all, what stays."""

import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app import disk_room
from app.disk_room import DiskRoom
from app.settings import Settings
from structlog.testing import capture_logs

pytestmark = pytest.mark.asyncio

STATUSES = ("queued", "downloading", "transcribing", "analyzing", "rendering",
            "completed", "failed", "canceled")
OVER = {"completed", "failed", "canceled"}
FILE = 1_000_000


class Mac:
    """A worker's folder on a disk whose free room is what its files leave. Floor: 10 MB."""

    def __init__(self, pool, account, root, settings):
        self.pool, self.account, self.root, self.settings = pool, account, root, settings
        self.others = 0  # bytes taken on the disk by everything that is not ours

    async def video(self, status: str) -> str:
        async with self.pool.acquire() as conn:
            return str(await conn.fetchval(
                """insert into jobs (user_id, campaign_id, source_url, target_clip_count,
                   credits_estimated, status) values ($1, $2, 'https://youtu.be/test', 3, 3, $3)
                   returning id""", *self.account, status))

    def file(self, *parts: str, age: int = 0):
        path = self.root.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"0" * FILE)
        os.utime(path.parent, (0, 1_700_000_000 - age))
        return path

    def free(self) -> int:
        ours = sum(f.lstat().st_size for f in self.root.rglob("*") if f.is_file())
        return 1_000 * FILE - ours - self.others

    def leave(self, files: int) -> None:
        """Somebody else takes room, until that many files would fit."""
        self.others += self.free() - files * FILE


@pytest.fixture
def mac(db_pool, account, tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    settings = SimpleNamespace(
        worker_tmp_dir=str(work), kept_sources_dir="", min_free_disk_gb=0.01, worker_concurrency=1,
        disk_cleaning_enabled=True)
    bench = Mac(db_pool, account, work, settings)
    monkeypatch.setattr(disk_room, "get_settings", lambda: settings)
    monkeypatch.setattr(
        disk_room.shutil, "disk_usage", lambda _path: SimpleNamespace(free=bench.free()))
    return bench


@pytest.mark.parametrize("where", [
    ("{video}", "{attempt}", "source.mp4"),
    ("{video}", "memory", "transcript.json"),
    ("kept-sources", "{video}", "{attempt}", "source.mp4"),
])
async def test_what_a_video_left_goes_once_it_is_over_and_never_before(mac, where):
    left = {}
    for status in STATUSES:
        names = {"video": await mac.video(status), "attempt": str(uuid4())}
        left[status] = mac.file(*(part.format(**names) for part in where))
    mac.leave(5)
    with capture_logs() as told:
        assert await DiskRoom(mac.pool).is_low() is True  # not enough, and it says so
    assert {status for status, path in left.items() if not path.exists()} == OVER
    # Written down one by one, with what it gave back; an emptied folder goes too.
    assert sorted(line["mb"] for line in told if line["event"] == "worker.disk.removed") == [1] * 3
    assert not any(left[status].parents[1].exists() for status in OVER)


@pytest.mark.parametrize(("at_once", "low"), [(1, False), (2, True), (3, True)])
async def test_there_must_be_room_for_each_video_made_at_once(mac, at_once, low):
    """They start one after the other: the first must not count on the room of the second."""
    mac.settings.worker_concurrency = at_once
    mac.leave(15)  # the floor is 10 for a video
    assert await DiskRoom(mac.pool).is_low() is low


async def test_a_kept_source_is_also_found_where_the_setting_puts_it(mac, tmp_path):
    aside = tmp_path / "aside"
    mac.settings.kept_sources_dir = str(aside)
    kept = mac.file("..", "aside", await mac.video("completed"), str(uuid4()), "source.mp4")
    mac.leave(5)
    await DiskRoom(mac.pool).is_low()
    assert not kept.exists() and aside.exists()


async def test_everything_else_stays(mac, tmp_path):
    over, attempt = await mac.video("completed"), str(uuid4())
    somewhere_else = mac.file("..", "library", "episode.mp4")
    stays = [
        somewhere_else,
        mac.file(str(uuid4()), attempt, "source.mp4"),          # no such video here
        mac.file("benchmark.mp3"),                              # put here by hand
        mac.file("notes", attempt, "source.mp4"),
        mac.file(over, "notes", "source.mp4"),
        mac.file(over, "by-hand.mp4"),
        mac.file(".state", "attempt.json"),                     # the journal of the worker
        mac.file("clips", str(mac.account[0]), over, "1.mp4"),  # a delivered clip
        mac.file(str(mac.account[0]), over, "1.mp4"),
    ]
    (mac.root / over / str(uuid4())).symlink_to(tmp_path / "library")
    (mac.root / over / "memory").symlink_to(tmp_path / "library")
    linked = await mac.video("completed")
    (tmp_path / "library" / attempt).mkdir()
    stays.append(mac.file("..", "library", attempt, "source.mp4"))
    (mac.root / linked).symlink_to(tmp_path / "library")
    mac.leave(5)
    assert await DiskRoom(mac.pool).is_low() is True
    assert [path for path in stays if not path.exists()] == []


async def test_it_removes_no_more_than_needed_the_oldest_first(mac):
    ages = {}
    for age in (10, 30, 20):
        ages[age] = mac.file(
            "kept-sources", await mac.video("completed"), str(uuid4()), "source.mp4", age=age)
        os.utime(ages[age].parents[1], (0, 1_700_000_000 - age))
    mac.leave(18)
    assert await DiskRoom(mac.pool).is_low() is False
    assert {age for age, path in ages.items() if path.exists()} == {10}


async def test_with_room_nothing_is_touched_nor_asked(mac):
    left = mac.file(await mac.video("completed"), str(uuid4()), "source.mp4")
    mac.leave(20)
    with capture_logs() as told:
        assert await DiskRoom(None).is_low() is False
    assert left.exists() and told == []


async def test_nothing_goes_until_somebody_switches_the_cleaning_on(mac):
    assert Settings.model_fields["disk_cleaning_enabled"].default is False
    mac.settings.disk_cleaning_enabled = False
    left = mac.file(await mac.video("completed"), str(uuid4()), "source.mp4")
    mac.leave(5)
    with capture_logs() as told:
        assert await DiskRoom(None).is_low() is True  # the videos wait all the same
    assert left.exists() and told == []


async def test_without_the_answer_of_the_database_nothing_goes(mac):
    left = mac.file(await mac.video("completed"), str(uuid4()), "source.mp4")
    mac.leave(15)
    room = DiskRoom(None)
    assert await room.is_low() is False
    mac.leave(5)
    assert await room.is_low() is True
    assert left.exists()


async def test_a_folder_that_resists_does_not_hold_the_others(mac, monkeypatch):
    stuck, goes = [
        mac.file(await mac.video("failed"), str(uuid4()), "source.mp4") for _ in range(2)]
    remove = disk_room.shutil.rmtree

    def rmtree(folder):
        if folder == stuck.parent:
            raise PermissionError
        remove(folder)

    monkeypatch.setattr(disk_room.shutil, "rmtree", rmtree)
    mac.leave(5)
    assert await DiskRoom(mac.pool).is_low() is True
    assert stuck.exists() and not goes.exists()


async def test_the_list_is_read_again_only_after_a_while(mac, monkeypatch):
    room = DiskRoom(mac.pool)
    mac.leave(5)
    await room.is_low()
    late = mac.file(await mac.video("completed"), str(uuid4()), "source.mp4")
    await room.is_low()
    assert late.exists()
    monkeypatch.setattr(room, "_next_cleaning", 0.0)
    await room.is_low()
    assert not late.exists()
