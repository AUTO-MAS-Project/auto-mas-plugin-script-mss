import asyncio
from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from auto_mas_core.host.core import Notify
from auto_mas_core.host.models_task import LogRecord
from maafw_interface.host.services import ServiceClient
from test_manual_stop_period_tasks import StoppableFixture, new_worker

from mss_adapter import account_run
from mss_adapter.manager import MSSManager

CANCELLED = "\u5df2\u53d6\u6d88"
WAITING = "\u7b49\u5f85"
COMPLETED = "\u5b8c\u6210"
SKIPPED = "\u8df3\u8fc7"
ERROR = "\u5f02\u5e38"


@pytest.mark.asyncio
async def test_manual_stop_counts_active_cancelled_and_waiting(monkeypatch, tmp_path):
    # Real L3 dispatch, L4 protected stop+finalizer, and L3 finish/aggregate.
    worker, users, _, saved = await new_worker(monkeypatch, tmp_path)
    run = worker.expander
    a, b, c = run.script_info.user_list
    owner = worker.cur_user_config
    provider = StoppableFixture("before_any")
    monkeypatch.setattr(
        account_run, "service_client", lambda *_: ServiceClient(provider)
    )
    monkeypatch.setattr(Notify, "push_proxy_result", AsyncMock())
    run.spawn = type(run).spawn.__get__(run, type(run))
    run._settle = type(run)._settle.__get__(run, type(run))
    run._post_run_view_maintenance = AsyncMock()
    run._push_signal_notices = AsyncMock()

    def build(user, config, *, device=None):
        assert user is a and config is owner
        assert config.is_locked
        return worker

    run.build_worker = build
    task = asyncio.create_task(run.run())
    try:
        await asyncio.wait_for(provider.ready.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=5)
        assert (
            worker.cancelled
            and run.cancelled
            and worker.error is None
            and run.error is None
        )
        assert [u.status for u in run.script_info.user_list] == [
            CANCELLED,
            WAITING,
            WAITING,
        ]
        assert run.script_info.status == CANCELLED
        assert not owner.is_locked and not provider.table.jobs()
        assert not worker.run_complete
        worker._send_success_notify.assert_not_awaited()
        assert saved.await_count == 1
        assert [r.status for r in saved.await_args.args[0]] == ["cancelled"]
        Notify.push_proxy_result.assert_awaited_once()
        report = Notify.push_proxy_result.await_args.kwargs["report"]
        print(
            "ACTUAL L3 STOP",
            [u.status for u in run.script_info.user_list],
            "counts",
            report.completed_count,
            report.uncompleted_count,
            "result",
            ascii(report.result),
            flush=True,
        )
        assert report.completed_count == 0
        assert report.uncompleted_count == 3
        assert all(f"{n}:" in report.result for n in "ABC")
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        worker._history_temp.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("cancelled", [True, False])
async def test_mixed_report_counts_without_double_count(
    monkeypatch, tmp_path, cancelled
):
    # Actual L4 finalizer produces the active terminal status. Other users have
    # host-issued terminal rows for a completed and a deliberately skipped account.
    worker, users, _, saved = await new_worker(monkeypatch, tmp_path)
    run = worker.expander
    a, b, c = run.script_info.user_list
    monkeypatch.setattr(Notify, "push_proxy_result", AsyncMock())
    if cancelled:
        provider = StoppableFixture("before_any")
        monkeypatch.setattr(
            account_run, "service_client", lambda *_: ServiceClient(provider)
        )
        task = asyncio.create_task(worker.run())
        try:
            await asyncio.wait_for(provider.ready.wait(), timeout=5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, timeout=5)
            assert a.status == CANCELLED and worker.cancelled
            assert saved.await_count == 1
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            worker._history_temp.cleanup()
    else:
        # Existing error terminal row should still be counted; no cancelled row.
        await run.record_user_state(a, status=ERROR, reason="fixture known failure")
        worker._history_temp.cleanup()
    await b.add_log_record(
        datetime.now().astimezone(), LogRecord(status="Success!", content=["ok\n"])
    )
    await b.set_state(status=COMPLETED)
    await run.record_user_state(c, status=SKIPPED, reason="fixture quota skip")
    run._post_run_view_maintenance = AsyncMock()
    run._push_signal_notices = AsyncMock()
    run.begin_time = "12:00:00"
    run._account_admitted = True
    await MSSManager._settle(run)
    Notify.push_proxy_result.assert_awaited_once()
    report = Notify.push_proxy_result.await_args.kwargs["report"]
    print(
        "MIXED",
        cancelled,
        [u.status for u in run.script_info.user_list],
        "counts",
        report.completed_count,
        report.uncompleted_count,
        "result",
        ascii(report.result),
        flush=True,
    )
    assert report.completed_count == 1
    assert report.uncompleted_count == 1
    assert "B:" in report.result and "Success!" in report.result
    assert "C:" in report.result and "fixture quota skip" in report.result
    # Repeated settle remains a no-op and must not send another report.
    await MSSManager._settle(run)
    Notify.push_proxy_result.assert_awaited_once()
