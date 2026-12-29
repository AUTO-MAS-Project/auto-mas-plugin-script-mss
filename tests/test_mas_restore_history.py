"""Manual account restore must not destroy the history it is restoring."""

from datetime import datetime, timedelta

import pytest
from app.core import Config
from auto_mas_core.host.utils_common_config import archive
from maafw_interface.host.backup_archive import (
    archive_mas_backup,
    mas_backup_root,
    read_overlay_values,
    restore_mas_backup,
)
from test_ui import mount_frontend

from mss_adapter.config_view import overlay_values


async def _new_account(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    await mount_frontend(monkeypatch)
    script_id, _ = await Config.add_script("MSS")
    script_id = str(script_id)
    user_id, user = await Config.add_user(script_id)
    return script_id, str(user_id), user


async def _notes(script_id, user_id, value):
    await Config.update_user(script_id, user_id, {"info": {"notes": value}})


def _contents(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file()
    }


async def _seed(script_id, user_id, user, number=10, *, overlay=overlay_values):
    times = []
    for index in range(number):
        await _notes(script_id, user_id, f"synthetic-history-{index}")
        path = archive_mas_backup(script_id, user_id, overlay(user))
        assert path is not None
        times.append(path.name)
    return times


@pytest.mark.asyncio
async def test_restore_full_history_preserves_selected_oldest_and_current_preimage(
    monkeypatch, tmp_path
):
    script_id, user_id, user = await _new_account(monkeypatch, tmp_path)
    times = await _seed(script_id, user_id, user)
    root = mas_backup_root(script_id, user_id)
    assert len(archive.list_times(root)) == 10
    before = _contents(root)
    await _notes(script_id, user_id, "synthetic-current")
    await Config.restore_config_backup(script_id, user_id, times[0], "mas")
    assert user.info.notes == "synthetic-history-0"
    after = _contents(root)
    assert (root / times[0]).is_dir(), (
        "restoring the selected history must not evict that history"
    )
    assert {key: after.get(key) for key in before} == before
    assert len(archive.list_times(root)) == 11
    assert (
        sum(
            restore_mas_backup(script_id, user_id, ts)["Notes"] == "synthetic-current"
            for ts in archive.list_times(root)
        )
        == 1
    )


@pytest.mark.asyncio
async def test_restore_when_current_matches_middle_history_does_not_duplicate(
    monkeypatch, tmp_path
):
    script_id, user_id, user = await _new_account(monkeypatch, tmp_path)
    times = await _seed(script_id, user_id, user)
    root = mas_backup_root(script_id, user_id)
    await _notes(script_id, user_id, "synthetic-history-4")
    before = _contents(root)
    await Config.restore_config_backup(script_id, user_id, times[0], "mas")
    assert user.info.notes == "synthetic-history-0"
    assert _contents(root) == before
    assert len(archive.list_times(root)) == 10


@pytest.mark.asyncio
async def test_repeated_manual_restore_keeps_all_history_and_preimage(
    monkeypatch, tmp_path
):
    script_id, user_id, user = await _new_account(monkeypatch, tmp_path)
    times = await _seed(script_id, user_id, user)
    root = mas_backup_root(script_id, user_id)
    before = _contents(root)
    await _notes(script_id, user_id, "synthetic-current")
    await Config.restore_config_backup(script_id, user_id, times[0], "mas")
    first = _contents(root)
    assert len(archive.list_times(root)) == 11
    await _notes(script_id, user_id, "synthetic-new-current")
    await Config.restore_config_backup(script_id, user_id, times[4], "mas")
    assert user.info.notes == "synthetic-history-4"
    second = _contents(root)
    assert len(archive.list_times(root)) == 12
    assert {key: second.get(key) for key in first} == first
    assert {key: second.get(key) for key in before} == before


@pytest.mark.asyncio
async def test_ordinary_backup_retention_is_still_ten(monkeypatch, tmp_path):
    # Periodic backups have distinct times; same-second host name reuse is
    # outside the manual-restore regression covered here.
    class StepClock(datetime):
        current = datetime(2026, 1, 1)

        @classmethod
        def now(cls, tz=None):
            cls.current += timedelta(seconds=1)
            return cls.current

    monkeypatch.setattr(archive, "datetime", StepClock)
    script_id, user_id, user = await _new_account(monkeypatch, tmp_path)
    times = await _seed(script_id, user_id, user, 12)
    root = mas_backup_root(script_id, user_id)
    assert len(archive.list_times(root)) == 10
    assert not (root / times[0]).exists()
    assert not (root / times[1]).exists()


@pytest.mark.asyncio
async def test_missing_restore_does_not_touch_history_or_account(monkeypatch, tmp_path):
    script_id, user_id, user = await _new_account(monkeypatch, tmp_path)
    await _seed(script_id, user_id, user)
    root = mas_backup_root(script_id, user_id)
    before = _contents(root)
    await _notes(script_id, user_id, "synthetic-current")
    with pytest.raises(ValueError):
        await Config.restore_config_backup(script_id, user_id, "20000101-000000", "mas")
    assert user.info.notes == "synthetic-current"
    assert _contents(root) == before


@pytest.mark.asyncio
async def test_manual_restore_only_touches_selected_account(monkeypatch, tmp_path):
    script_id, user_id, user = await _new_account(monkeypatch, tmp_path)
    times = await _seed(script_id, user_id, user, 3)
    other_id, other = await Config.add_user(script_id)
    other_id = str(other_id)
    await _seed(script_id, other_id, other, 3)
    other_root = mas_backup_root(script_id, other_id)
    other_before = _contents(other_root)
    other_notes = other.info.notes
    await _notes(script_id, user_id, "synthetic-current")
    await Config.restore_config_backup(script_id, user_id, times[0], "mas")
    assert user.info.notes == "synthetic-history-0"
    assert other.info.notes == other_notes
    assert _contents(other_root) == other_before


@pytest.mark.asyncio
async def test_legacy_history_preserves_new_format_preimage(monkeypatch, tmp_path):
    script_id, user_id, user = await _new_account(monkeypatch, tmp_path)
    times = await _seed(script_id, user_id, user, overlay=read_overlay_values)
    root = mas_backup_root(script_id, user_id)
    before = _contents(root)
    await _notes(script_id, user_id, "synthetic-history-4")
    await Config.update_user(script_id, user_id, {"info": {"if_activity_first": False}})
    preimage = overlay_values(user)

    # A legacy copy with the same old fields is not a full recovery snapshot:
    # its missing plan and activity fields cannot restore the current state.
    await Config.restore_config_backup(script_id, user_id, times[0], "mas")
    assert user.info.notes == "synthetic-history-0"
    assert user.info.if_activity_first is False
    after = _contents(root)
    assert {key: after.get(key) for key in before} == before
    assert len(archive.list_times(root)) == 11
    assert (
        sum(
            restore_mas_backup(script_id, user_id, ts) == preimage
            for ts in archive.list_times(root)
        )
        == 1
    )

    # The now-existing full preimage does deduplicate on the next identical
    # explicit restore, without pruning the original legacy history.
    await _notes(script_id, user_id, "synthetic-history-4")
    await Config.restore_config_backup(script_id, user_id, times[0], "mas")
    assert _contents(root) == after
