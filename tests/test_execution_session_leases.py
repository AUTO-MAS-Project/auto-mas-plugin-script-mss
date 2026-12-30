from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.execution_session.remote_runner import RemoteL3Runner
from remote_account_support import host_accounts
from test_account_handoff import accounts, prepare

from mss_adapter.config import MSSUserConfig


@pytest.mark.parametrize("mounted", [False, True])
def test_child_import_without_global_script_registry(tmp_path, mounted):
    import os
    import subprocess
    import sys

    code = "from types import SimpleNamespace; from auto_mas_core.host.core import Config; "
    code += (
        "Config.ScriptConfig = SimpleNamespace(); "
        if mounted
        else "del Config.ScriptConfig; "
    )
    code += "import mss_adapter.plugin"
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", [False, True])
async def test_account_lease_reaches_worker_and_history(monkeypatch, fail):
    users = await accounts()
    run, acquire, observed = await prepare(monkeypatch, users)
    run.script_config.users = run.script_config.UserData = {}
    host = RemoteL3Runner(run.script_info, SimpleNamespace(users=users, _lock_x=None))
    active = []

    @asynccontextmanager
    async def lease(item):
        assert not active
        owner = users.get(item.user_id)
        assert not owner.is_locked
        async with open_account(item) as entry:
            assert owner.is_locked and entry.uid == owner.uid
            active.append(item)
            try:
                yield entry
            finally:
                assert owner.is_locked
                active.clear()
        assert not owner.is_locked

    run.account_scope = lease

    async def saved(records, **kwargs):
        assert active == [kwargs["user"]]
        assert kwargs["script"] is run.script_info
        assert (
            records[0].status == "error"
            and "resource unavailable" in records[0].message
        )

    run.history = SimpleNamespace(save_user_history=AsyncMock(side_effect=saved))
    if fail:
        acquire.side_effect = RuntimeError("resource unavailable")
    async with host_accounts(host, MSSUserConfig, monkeypatch) as open_account:
        await run.main_task()
    assert observed == ([] if fail else ["A", "B", "C"])
    assert not active and run._account_snapshot is None
    assert run.history.save_user_history.await_count == (3 if fail else 0)
    assert [u.status for u in run.script_info.user_list] == (
        ["异常"] * 3 if fail else ["完成"] * 3
    )
