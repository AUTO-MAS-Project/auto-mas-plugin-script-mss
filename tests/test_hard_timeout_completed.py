import asyncio
import json
import time
from unittest.mock import AsyncMock, Mock

import pytest
from maafw_interface.host.services import Reply, ServiceFailure
from maafw_interface.runner.models import MaaFWRunPlan, MaaFWRunResult
from maafw_interface.runner.run_events import MaaFWTaskEndEvent, MaaFWTaskStartEvent
from maafw_project_update.execution.host import plan_run as native_plan
from test_account_handoff import accounts, prepare

TASKS = [
    ("Daily", "DailyEntry"),
    ("Disaster", "灾变防线_入口"),
    ("Login", "LoginEntry"),
    ("Stopped", "活动挑战_入口"),
    ("Untouched", "好友_入口"),
]


def task_events(worker, plan, index, outcome, category=None, counted=True):
    name = plan.tasks[index].name
    worker._on_service_event(
        {
            "type": "record",
            "data": MaaFWTaskStartEvent(
                index=index, total=len(plan.tasks), name=name, at=time.time()
            ).model_dump(),
        }
    )
    if outcome is not None:
        worker._on_service_event(
            {
                "type": "record",
                "data": MaaFWTaskEndEvent(
                    index=index,
                    name=name,
                    outcome=outcome,
                    category=category,
                    counted=counted,
                    at=time.time(),
                ).model_dump(),
            }
        )


async def make_worker(monkeypatch, tmp_path, attempt_limit=2, tasks=TASKS):
    users = await accounts()
    run, _, _ = await prepare(monkeypatch, users)
    await run.prepare()
    run.script_config.Run.RunTimesLimit = attempt_limit
    run.script_config.Run.RunTimeLimit = 30
    run.script_config.Run.DailyOnceTasks = '["Daily"]'
    run.script_config.Run.WeeklyOnceTasks = "[]"
    run.script_config.Run.MonthlyOnceTasks = "[]"
    worker = run.build_worker(run.script_info.user_list[0], next(iter(users.values())))
    worker.run_plan = MaaFWRunPlan(
        path=str(tmp_path),
        projectName="test",
        controllerName="test",
        controllerType="Adb",
        resourceName="test",
        resource={"name": "test"},
        tasks=[{"name": n, "entry": e} for n, e in tasks],
    )
    worker.base_run_plan = worker.run_plan
    worker.interface_model = object()
    worker._append_log = Mock()
    worker._ensure_display_hold = Mock()
    worker._ensure_workstation_unlocked = AsyncMock()
    worker._run_pretasks = AsyncMock()
    worker._pretasks_need_rerun = AsyncMock(return_value=False)
    worker._prepare_device = AsyncMock()
    worker._recover_resource_failure = AsyncMock()
    worker._reset_client_for_retry = AsyncMock(return_value=(True, True))
    worker._secret_log_variants = Mock(return_value=[])
    worker.send_notice = AsyncMock()
    return worker


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [1, 2])
async def test_hard_timeout_retains_confirmed_business_completions(
    monkeypatch, tmp_path, limit
):
    worker = await make_worker(monkeypatch, tmp_path, limit)
    observed = []
    stopped = []

    async def provider(device):
        plan = worker.run_plan
        observed.append(tuple(t.name for t in plan.tasks))
        if len(observed) == 1:
            task_events(worker, plan, 0, "succeeded")
            task_events(worker, plan, 1, "succeeded")
            task_events(worker, plan, 2, "succeeded")
            task_events(worker, plan, 3, "succeeded", "project_stopped")
            task_events(worker, plan, 4, None)
            # Actual provider deadline + stop call, with inert worker in place of native game.
            hard_run = object.__new__(native_plan.MaaFWPlanRun)

            async def hung(**kwargs):
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.append("worker_cancelled")

            hard_run._run_worker = hung
            hard_run.stop = AsyncMock(side_effect=lambda: stopped.append("stop"))
            monkeypatch.setattr(native_plan, "_RUN_DEADLINE_GRACE_SECONDS", 0)
            try:
                await hard_run._run_tracked(0.01, 0.01 / 60, time.time() + 0.01)
            except native_plan.MaaFWRunTimeoutError as exc:
                assert stopped == ["worker_cancelled", "stop"]
                raise Reply.from_result(
                    {
                        "ok": False,
                        "code": "run_timeout",
                        "message": str(exc),
                        "detail": {"exception_type": type(exc).__name__},
                    }
                ).failure()
            pytest.fail("hard timeout did not fire")
        return MaaFWRunResult(
            success=True,
            projectName="test",
            controllerName="test",
            resourceName="test",
            completedTasks=list(observed[-1]),
        )

    worker._run_maafw = AsyncMock(side_effect=provider)
    try:
        await worker.prepare_account()
        await worker.run_account()
        print(
            "EVIDENCE",
            limit,
            observed,
            worker.cur_user_config.Data.PeriodTaskRecords,
            worker.run_complete,
            worker._ledger.recorder.attempts()[0].model_dump(),
        )
        assert set(
            json.loads(worker.cur_user_config.Data.PeriodTaskRecords).get("daily", {})
        ) == {"Daily"}, "confirmed completed daily task not persisted"
        assert observed == [tuple(n for n, e in TASKS)] + (
            [("Login", "Stopped", "Untouched")] if limit == 2 else []
        )
        assert bool(worker.run_complete) == (limit == 2)
        assert worker._ledger.recorder.attempts()[0].category == "run_timeout"
        assert worker._ledger._reports[0]["completed"] == ["Daily", "Disaster", "Login"]
        assert worker._ledger._reports[0]["failure"]
    finally:
        worker._history_temp.cleanup()


@pytest.mark.asyncio
async def test_all_confirmed_then_hard_timeout_not_false_success(monkeypatch, tmp_path):
    worker = await make_worker(
        monkeypatch,
        tmp_path,
        3,
        tasks=[("Daily", "DailyEntry"), ("Disaster", "灾变防线_入口")],
    )
    observed = []

    async def provider(device):
        plan = worker.run_plan
        observed.append(tuple(t.name for t in plan.tasks))
        for i in range(len(plan.tasks)):
            task_events(worker, plan, i, "succeeded")
        raise ServiceFailure("run_timeout", "test: terminal cleanup timed out")

    worker._run_maafw = AsyncMock(side_effect=provider)
    try:
        await worker.prepare_account()
        await worker.run_account()
        print(
            "ALL CONFIRMED",
            observed,
            worker.run_complete,
            worker.cur_user_config.Data.PeriodTaskRecords,
        )
        assert observed == [("Daily", "Disaster")]
        assert not worker.run_complete
        assert set(
            json.loads(worker.cur_user_config.Data.PeriodTaskRecords)["daily"]
        ) == {"Daily"}
        assert worker._ledger.recorder.attempts()[0].category == "run_timeout"
    finally:
        worker._history_temp.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_code", ["run_timeout", "pretask_failed"])
async def test_unconfirmed_and_other_failure_not_skipped(
    monkeypatch, tmp_path, failure_code
):
    tasks = [
        ("Daily", "DailyEntry"),
        ("Disaster", "灾变防线_入口"),
        ("Ignored", "采购_入口"),
    ]
    worker = await make_worker(monkeypatch, tmp_path, 2, tasks=tasks)
    observed = []

    async def provider(device):
        plan = worker.run_plan
        observed.append(tuple(t.name for t in plan.tasks))
        if len(observed) == 1:
            task_events(worker, plan, 0, "succeeded", "project_stopped")
            task_events(worker, plan, 1, "succeeded", counted=False)
            task_events(worker, plan, 2, "failed")
            raise ServiceFailure(failure_code, "test: no authoritative completion")
        return MaaFWRunResult(
            success=True,
            projectName="test",
            controllerName="test",
            resourceName="test",
            completedTasks=[t.name for t in plan.tasks],
        )

    worker._run_maafw = AsyncMock(side_effect=provider)
    try:
        await worker.prepare_account()
        await worker.run_account()
        assert observed == [tuple(n for n, e in tasks)] * 2
        assert worker.run_complete
    finally:
        worker._history_temp.cleanup()


@pytest.mark.asyncio
async def test_confirmed_duplicate_nonperiod_task_is_still_rerun(monkeypatch, tmp_path):
    tasks = [
        ("Disaster", "灾变防线_入口"),
        ("Disaster", "灾变防线_入口"),
        ("Remaining", "好友_入口"),
    ]
    worker = await make_worker(monkeypatch, tmp_path, 2, tasks=tasks)
    observed = []

    async def provider(device):
        plan = worker.run_plan
        observed.append(tuple(t.name for t in plan.tasks))
        if len(observed) == 1:
            task_events(worker, plan, 0, "succeeded")
            task_events(worker, plan, 1, None)
            raise ServiceFailure("run_timeout", "test: one of two occurrences finished")
        return MaaFWRunResult(
            success=True,
            projectName="test",
            controllerName="test",
            resourceName="test",
            completedTasks=[t.name for t in plan.tasks],
        )

    worker._run_maafw = AsyncMock(side_effect=provider)
    try:
        await worker.prepare_account()
        await worker.run_account()
        assert observed == [tuple(n for n, e in tasks)] * 2
        assert worker.run_complete
    finally:
        worker._history_temp.cleanup()
