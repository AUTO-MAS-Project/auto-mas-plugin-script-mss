import asyncio
import json
from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from auto_mas_core.host.core import Notify, Publisher
from auto_mas_core.host.models_task import LogRecord
from auto_mas_core.host.utils import UTC4
from maafw_interface.runner.models import MaaFWRunPlan
from maafw_interface.runner.plan_transforms import period_keys
from test_account_handoff import accounts, prepare

from mss_adapter.manager import MSSManager

QUOTA = "今日代理次数已达上限，跳过该账号"
PERIOD = "MaaFW 队列里的周期任务都已在今日完成，跳过本次运行"


async def report(run):
    # Real L3 aggregate, not a synthetic formatter; only intercept outgoing notification.
    run._post_run_view_maintenance = AsyncMock()
    run._push_signal_notices = AsyncMock()
    run.begin_time = "12:00:00"
    run._account_admitted = True
    await MSSManager._settle(run)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["quota", "period", "plan_error"])
async def test_preflight_reason_survives_mixed_account_report(
    monkeypatch, tmp_path, kind
):
    users = await accounts()
    run, _, _ = await prepare(monkeypatch, users)
    run.script_config.Run.ProxyTimesLimit = 1
    run.script_config.Run.DailyOnceTasks = '["Daily"]'
    run.script_config.Run.WeeklyOnceTasks = "[]"
    run.script_config.Run.MonthlyOnceTasks = "[]"
    run.limit_reached = lambda owner: MSSManager.limit_reached(run, owner)
    monkeypatch.setattr(Notify, "push_proxy_result", AsyncMock())
    monkeypatch.setattr(Publisher, "send", AsyncMock())
    a, b, c = run.script_info.user_list
    owner = next(iter(users.values()))
    if kind == "quota":
        owner.Data.ProxyTimes = 1
        owner.Data.LastProxyDate = datetime.now(tz=UTC4)
    elif kind == "period":
        owner.Data.PeriodTaskRecords = json.dumps(
            {"daily": {"Daily": period_keys(datetime.now(tz=UTC4))["daily"]}}
        )
    await owner.commit()
    await run.prepare()
    run.project_update_logs = ["project update marker\n"]
    worker = run.build_worker(a, owner)
    worker._try_enter_project_path = AsyncMock(return_value=None)
    worker._release_project_path = AsyncMock()
    base_plan = MaaFWRunPlan(
        path=str(tmp_path),
        projectName="test",
        controllerName="test",
        controllerType="Win32",
        resourceName="test",
        resource={"name": "test"},
        tasks=[{"name": "Daily", "entry": "DailyEntry"}],
    )

    async def load_plan(log):
        if kind == "plan_error":
            raise ValueError("fixture invalid task option")
        filtered = worker._filter_period_once_tasks(base_plan)
        assert not filtered.tasks
        return object(), base_plan, filtered, None

    worker._load_run_state = AsyncMock(side_effect=load_plan)
    # Real host/AccountWorker check, main_logic, finalizer and MSS collect_account.
    # No runtime or game launch is reachable for these preflight outcomes.
    worker.run_account = AsyncMock(
        side_effect=AssertionError("preflight must not launch")
    )
    prior_data = owner.Data.model_dump(context={"audience": "persist"})
    before_days = owner.info.remained_day
    await worker.run()
    worker.run_account.assert_not_awaited()
    if kind == "quota":
        worker._try_enter_project_path.assert_not_awaited()
        worker._load_run_state.assert_not_awaited()
    else:
        worker._try_enter_project_path.assert_awaited_once()
        worker._load_run_state.assert_awaited_once()
    assert owner.Data.model_dump(context={"audience": "persist"}) == prior_data
    assert owner.info.remained_day == before_days
    # Skipped preflights do not generate fake run logs/history and update logs must reach a later real account.
    assert worker.cur_user_log is None
    assert not a.log_record
    assert run.project_update_logs == ["project update marker\n"]
    assert a.status == ("异常" if kind == "plan_error" else "跳过")
    expected = {
        "quota": QUOTA,
        "period": PERIOD,
        "plan_error": "无法构建 MaaFW 运行计划，请检查项目和任务配置: fixture invalid task option",
    }[kind]
    assert worker.check_result == expected
    # Real host result of a completed account, captured without running a game.
    await b.add_log_record(
        datetime.now().astimezone(), LogRecord(status="Success!", content=["ok\n"])
    )
    await b.set_state(status="完成")
    # This account never entered L4; don't assign it a fabricated preflight outcome.
    await c.set_state(status="等待")
    await report(run)
    Notify.push_proxy_result.assert_awaited_once()
    output = Notify.push_proxy_result.await_args.kwargs["report"]
    print(
        "ACTUAL REPORT", kind, a.status, a.result, run._user_report_lines, repr(output)
    )
    # Report is the actual notification object, not just a helper string.
    text = output.result
    assert output.completed_count == 1
    assert output.uncompleted_count == (2 if kind == "plan_error" else 1)
    assert expected in text
    assert "A: 未开始运行" not in text
    assert "B:" in text and "Success!" in text and "C: 未开始运行" in text


@pytest.mark.asyncio
async def test_all_quota_does_not_create_proxy_report(monkeypatch):
    users = await accounts()
    run, _, _ = await prepare(monkeypatch, users)
    run.script_config.Run.ProxyTimesLimit = 1
    run.limit_reached = lambda owner: MSSManager.limit_reached(run, owner)
    monkeypatch.setattr(Notify, "push_proxy_result", AsyncMock())
    for owner in users.values():
        owner.Data.ProxyTimes = 1
        owner.Data.LastProxyDate = datetime.now(tz=UTC4)
        await owner.commit()
    await run.prepare()
    assert not run._prepared
    run.before_run.assert_not_awaited()
    await report(run)
    Notify.push_proxy_result.assert_not_awaited()


@pytest.mark.asyncio
async def test_existing_binding_reason_still_uses_host_log(monkeypatch):
    users = await accounts()
    run, _, _ = await prepare(monkeypatch, users)
    monkeypatch.setattr(Notify, "push_proxy_result", AsyncMock())
    monkeypatch.setattr(Publisher, "send", AsyncMock())
    await run.prepare()
    a = run.script_info.user_list[0]
    # A stale device passed for an explicitly unbound account is already logged by shared check().
    worker = run.build_worker(a, next(iter(users.values())), device=object())
    worker.run_account = AsyncMock(side_effect=AssertionError("must not run"))
    await worker.run()
    worker.run_account.assert_not_awaited()
    assert a.status == "异常"
    assert len(a.log_record) == 1
    assert "账号未选择游戏，不能使用传入的设备" in a.result
    assert worker.proxy_report_line() is None
    await report(run)
    result = Notify.push_proxy_result.await_args.kwargs["report"].result
    assert result.count("账号未选择游戏，不能使用传入的设备") == 1


@pytest.mark.asyncio
async def test_cancel_after_quota_decision_does_not_report_skipped_reason(monkeypatch):
    users = await accounts()
    run, _, _ = await prepare(monkeypatch, users)
    run.script_config.Run.ProxyTimesLimit = 1
    run.limit_reached = lambda owner: MSSManager.limit_reached(run, owner)
    monkeypatch.setattr(Notify, "push_proxy_result", AsyncMock())
    owner = next(iter(users.values()))
    owner.Data.ProxyTimes = 1
    owner.Data.LastProxyDate = datetime.now(tz=UTC4)
    await owner.commit()
    await run.prepare()
    a = run.script_info.user_list[0]
    worker = run.build_worker(a, owner)
    worker.run_account = AsyncMock(side_effect=AssertionError("must not run"))
    # The decision is already made; cancel during the shared check's final script-log publication.
    original = type(run.script_info).set_log

    async def cancel_on_quota(item, message, *args, **kwargs):
        if message == QUOTA:
            raise asyncio.CancelledError
        return await original(item, message, *args, **kwargs)

    monkeypatch.setattr(type(run.script_info), "set_log", cancel_on_quota)
    with pytest.raises(asyncio.CancelledError):
        await worker.run()
    worker.run_account.assert_not_awaited()
    assert worker.check_result == QUOTA and worker.cancelled
    assert a.status == "已取消"
    assert a.user_id not in run._user_report_lines
    assert worker.proxy_report_line() is None
    assert not a.log_record
