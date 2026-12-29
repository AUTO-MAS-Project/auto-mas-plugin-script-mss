import asyncio
import json
import time
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from app.config import ConfigCollection, config_manager
from auto_mas_core.host.core import Publisher
from auto_mas_core.host.utils import UTC4
from maafw_interface.host.service_calls import HandleTable
from maafw_interface.host.services import (
    PROJECT_RUN_RELEASE,
    RUNNER_FINISH,
    RUNNER_PLAN,
    Reply,
    ServiceClient,
)
from maafw_interface.interface.models import MaaFWInterface
from maafw_interface.runner.models import MaaFWRunPlan
from maafw_interface.runner.plan_transforms import period_keys
from maafw_interface.runner.run_events import MaaFWTaskEndEvent, MaaFWTaskStartEvent
from test_account_handoff import prepare

from mss_adapter import account_run
from mss_adapter.config import MSSUserConfig

TASK_NAMES = [
    "Daily",
    "Weekly",
    "Monthly",
    "ProjectStopped",
    "NotCounted",
    "Failed",
    "Unfinished",
    "Unrestricted",
]


class StoppableFixture:
    """Actual MaaFW job table and standard Operation RPC, inert native leaf."""

    def __init__(self, phase):
        self.phase = phase
        self.table = HandleTable(unknown_handle_message="fixture unknown job")
        self.ready = asyncio.Event()
        self.stop_requested = asyncio.Event()
        self.allow_terminal = asyncio.Event()
        self.calls = []
        self.started = 0

    def require(self, name):
        return {
            RUNNER_PLAN: self.start,
            "maafw.job.v2.poll": self.poll,
            "maafw.job.v2.stop": self.stop,
            "maafw.job.v2.close": self.close,
            RUNNER_FINISH: self.finish,
            PROJECT_RUN_RELEASE: self.release,
        }[name]

    def start(self, request):
        self.calls.append("start")
        self.started += 1
        plan = MaaFWRunPlan.model_validate(request["plan"])
        assert [task.name for task in plan.tasks] == TASK_NAMES

        def emit(job, idx, outcome, category=None, counted=True):
            name = plan.tasks[idx].name
            job.emit(
                "record",
                data=MaaFWTaskStartEvent(
                    index=idx, total=len(plan.tasks), name=name, at=time.time()
                ).model_dump(),
            )
            if outcome is not None:
                job.emit(
                    "record",
                    data=MaaFWTaskEndEvent(
                        index=idx,
                        name=name,
                        outcome=outcome,
                        category=category,
                        counted=counted,
                        at=time.time(),
                    ).model_dump(),
                )

        async def body(job):
            job.on_stop(lambda _: self.stop_requested.set())
            if self.phase in ("after_results", "during_drain"):
                emit(job, 0, "succeeded")
                if self.phase == "after_results":
                    emit(job, 1, "succeeded")
                    emit(job, 2, "succeeded")
            if self.phase != "before_any":
                emit(job, 3, "succeeded", "project_stopped")
                emit(job, 4, "succeeded", counted=False)
                emit(job, 5, "failed")
                emit(job, 6, None)
                emit(job, 7, "succeeded")
            self.ready.set()
            await self.stop_requested.wait()
            if self.phase == "during_drain":
                await self.allow_terminal.wait()
                # Native task end already confirmed in the shutdown poll.
                emit(job, 1, "succeeded")
                emit(job, 2, "succeeded")
            self.calls.append("provider_terminal")
            return {"ok": False, "code": "cancelled", "message": "fixture stopped"}

        result = self.table.start(RUNNER_PLAN, body)
        return {"ok": True, "job_id": result["handle"], "can_stop": True}

    async def poll(self, request):
        return await self.table.poll(
            RUNNER_PLAN, {**request, "handle": request["job_id"]}
        )

    def stop(self, request):
        self.calls.append("stop")
        return self.table.stop(RUNNER_PLAN, {**request, "handle": request["job_id"]})

    def close(self, request):
        self.calls.append("close")
        return self.table.close(RUNNER_PLAN, {**request, "handle": request["job_id"]})

    def finish(self, request):
        self.calls.append("finish")
        assert request == {"reservation_id": "fixture-reservation"}
        return {"ok": True}

    def release(self, request):
        self.calls.append("release")
        assert request == {"reservation_id": "fixture-reservation"}
        return {"ok": True}


async def new_worker(monkeypatch, tmp_path):
    store = tmp_path / "accounts.yaml"
    users = ConfigCollection.build(MSSUserConfig, file=store)
    await users.activate()
    for name in "ABC":
        users.add(
            MSSUserConfig,
            payload={"info": {"name": name, "enabled": True, "remained_day": 4}},
        )
    await users.commit()
    run, _, _ = await prepare(monkeypatch, users)
    await run.prepare()
    run._runtime.root = tmp_path
    cfg = run.script_config
    cfg.Run.RunTimesLimit = 3
    cfg.Run.RunTimeLimit = 30
    cfg.Run.TaskTimeLimit = 0
    cfg.Run.TaskTimeLimitOverrides = "{}"
    cfg.Run.DailyOnceTasks = json.dumps(
        ["Daily", "ProjectStopped", "NotCounted", "Failed", "Unfinished"]
    )
    cfg.Run.WeeklyOnceTasks = '["Weekly"]'
    cfg.Run.MonthlyOnceTasks = '["Monthly"]'
    cfg.Game = SimpleNamespace(WaitTime=0)
    worker = run.build_worker(run.script_info.user_list[0], next(iter(users.values())))
    worker.project_path = tmp_path
    worker.run_plan = MaaFWRunPlan(
        path=str(tmp_path),
        projectName="test",
        controllerName="test",
        controllerType="Adb",
        resourceName="test",
        resource={"name": "test"},
        tasks=[{"name": n, "entry": n + "Entry"} for n in TASK_NAMES],
    )
    worker.base_run_plan = worker.run_plan
    worker.interface_model = MaaFWInterface(interface_version=2, name="test")
    worker.project_lock_key = "fixture-reservation"
    # Only project/device/native and notification boundaries are inert.
    worker.check_account = AsyncMock(return_value="Pass")
    worker._project_context = AsyncMock(
        return_value=Reply.from_result({"ok": True, "proxy_url": None})
    )
    worker._script_adb_env = AsyncMock(return_value={})
    worker._append_log = Mock()
    worker._ensure_display_hold = Mock()
    worker._ensure_workstation_unlocked = AsyncMock()
    worker._run_pretasks = AsyncMock()
    worker._pretasks_need_rerun = AsyncMock(return_value=False)
    worker._prepare_device = AsyncMock(return_value={})
    worker._secret_log_variants = Mock(return_value=[])
    worker._push_user_statistics = AsyncMock()
    worker._send_success_notify = AsyncMock()
    worker.send_notice = AsyncMock()
    monkeypatch.setattr(Publisher, "send", AsyncMock())
    saved = AsyncMock()
    monkeypatch.setattr(account_run, "save_history", saved)
    return worker, users, store, saved


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "phase", ["after_results", "during_drain", "before_any", "unconfirmed_only"]
)
async def test_manual_stop_retains_confirmed_period_task_completions(
    monkeypatch, tmp_path, phase
):
    worker, users, store, saved = await new_worker(monkeypatch, tmp_path)
    provider = StoppableFixture(phase)
    client = ServiceClient(provider)
    monkeypatch.setattr(account_run, "service_client", lambda *_: client)
    # Existing different account has a record; never touch its data.
    other = list(users.values())[1]
    other.Data.PeriodTaskRecords = json.dumps({"daily": {"Other": "keep"}})
    await other.commit()
    old_other = other.Data.PeriodTaskRecords
    owner = worker.cur_user_config
    owner_id = owner.uid
    daily_before = owner.Data.ProxyTimes
    days_before = owner.info.remained_day

    task = asyncio.create_task(worker.run())
    try:
        await asyncio.wait_for(provider.ready.wait(), timeout=5)
        if phase != "before_any":

            async def delivered():
                while True:
                    record = worker._ledger.recorder.current
                    if record is not None and record.tasks[3].endedAt is not None:
                        break
                    await asyncio.sleep(0)

            await asyncio.wait_for(delivered(), timeout=5)
        task.cancel()
        if phase == "during_drain":
            await asyncio.wait_for(provider.stop_requested.wait(), timeout=5)
            task.cancel()
            provider.allow_terminal.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=5)
        assert worker.cancelled and worker.error is None
        assert worker.cur_user_item.status == "\u5df2\u53d6\u6d88"
        assert provider.calls == [
            "start",
            "stop",
            "provider_terminal",
            "close",
            "finish",
            "release",
        ]
        assert worker._plan_op is None and not provider.table.jobs()
        assert not worker.run_complete
        worker._send_success_notify.assert_not_awaited()
        assert owner.Data.ProxyTimes == daily_before
        assert owner.info.remained_day == days_before
        assert other.Data.PeriodTaskRecords == old_other
        assert saved.await_count == 1
        assert [record.status for record in saved.await_args.args[0]] == ["cancelled"]
        record = worker._ledger.recorder.attempts()[0]
        assert record.outcome == "stopped"
        confirmed = {
            row.name
            for row in record.tasks
            if row.endedAt is not None
            and row.outcome == "succeeded"
            and row.category is None
            and row.counted
        }
        expected_confirmed = (
            set()
            if phase == "before_any"
            else {"Unrestricted"}
            if phase == "unconfirmed_only"
            else {"Daily", "Weekly", "Monthly", "Unrestricted"}
        )
        assert confirmed == expected_confirmed
        prior = json.loads(owner.Data.PeriodTaskRecords)
        print(
            "STOP EVIDENCE",
            phase,
            prior,
            provider.calls,
            store.exists(),
            worker._ledger.recorder.attempts()[0].outcome,
            flush=True,
        )

        await config_manager.flush()
        # Re-load a fresh config collection from the actual committed host file.
        reloaded_path = tmp_path / "reloaded.yaml"
        reloaded_path.write_bytes(store.read_bytes())
        reloaded = ConfigCollection.build(MSSUserConfig, file=reloaded_path)
        await reloaded.activate()
        assert reloaded[owner_id].Data.PeriodTaskRecords == owner.Data.PeriodTaskRecords
        assert list(reloaded.values())[1].Data.PeriodTaskRecords == old_other
        worker.cur_user_config = reloaded[owner_id]
        expected = (
            {}
            if phase in ("before_any", "unconfirmed_only")
            else {
                "daily": {"Daily": period_keys(datetime.now(tz=UTC4))["daily"]},
                "weekly": {"Weekly": period_keys(datetime.now(tz=UTC4))["weekly"]},
                "monthly": {"Monthly": period_keys(datetime.now(tz=UTC4))["monthly"]},
            }
        )
        next_plan = worker._filter_period_once_tasks(worker.base_run_plan)
        skipped = (
            set()
            if phase in ("before_any", "unconfirmed_only")
            else {"Daily", "Weekly", "Monthly"}
        )
        next_names = [item.name for item in next_plan.tasks]
        print("RELOADED PLAN", next_names, "CONFIRMED", sorted(confirmed), flush=True)
        assert prior == expected
        assert next_names == [name for name in TASK_NAMES if name not in skipped]
    finally:
        if not task.done():
            provider.allow_terminal.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        worker._history_temp.cleanup()
