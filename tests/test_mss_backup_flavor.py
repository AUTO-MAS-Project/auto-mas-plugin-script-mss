"""The MAS account backup must restore the two MSS-specific queue controls."""

import json
from types import SimpleNamespace

import pytest
from app.core import Config
from httpx import ASGITransport, AsyncClient
from maafw_interface.host.backup_archive import archive_mas_backup, read_overlay_values
from maafw_interface.host.option_secrets import open_task_snapshot
from maafw_interface.interface.models import MaaFWInterface
from maafw_interface.interface.plan_rules import EMPTY_PLAN_RULES
from maafw_interface.runner.task_selection import (
    build_arranged_plan,
    expand_task_snapshot,
    inspect_task_snapshot,
)
from test_ui import NAME, mount_frontend

from mss_adapter import config_view
from mss_adapter.arrange import (
    INPUT_DIFFICULTY,
    INPUT_FIGHT_TIMES,
    OPTION_CONSUME_ALL,
    OPTION_DIFFICULTY,
    OPTION_FIGHT_TIMES,
    OPTION_SKIP_DIFFICULTY,
    OPTION_TRIBULATION_STAGE,
    mss_arrange_head,
    mss_arrange_tail,
)
from mss_adapter.config import MSSPlanConfig
from mss_adapter.manager import MSSManager
from mss_adapter.rules import ACTIVITY_ENTRY, TRIBULATION_ENTRY

# Exact native v1.13.0 87fa21f5, fight.json 33d7a44d, common.json, activity.json f6ff5d29.
TRIAL = "\u60ac\u8d4f\u8bd5\u70bc\u5feb\u901f\u6218\u6597"
ACTIVITY = "\u6d3b\u52a8\u5feb\u901f\u6218\u6597"
BASE = "\u57fa\u7840\u8bd5\u70bc"
STAGE_A = "\u664b\u5347\u8bd5\u70bc-\u602a\u8bde\u821e\u8005"
STAGE_B = "\u664b\u5347\u8bd5\u70bc-\u7ec8\u5bb5\u8424\u8f89"
COUNT_NODE = "\u901a\u7528_\u6362\u7b97\u5feb\u901f\u4f5c\u6218\u6b21\u6570"
DIFFICULTY_NODE = "\u6218\u6597_\u9009\u62e9\u96be\u5ea6"
RESOURCE = "\u5b98\u670d"
CONTROLLER = "\u684c\u9762\u7aef"
SIDECAR = "_mas_overlay.json"
FIXED = "Fixed"


def source_snapshot():
    return {
        "taskOrder": [TRIAL],
        "taskChecked": {TRIAL: True},
        "taskOptions": {
            TRIAL: {
                OPTION_TRIBULATION_STAGE: BASE,
                OPTION_SKIP_DIFFICULTY: "No",
                OPTION_DIFFICULTY: {INPUT_DIFFICULTY: "1"},
                OPTION_CONSUME_ALL: "No",
                OPTION_FIGHT_TIMES: {INPUT_FIGHT_TIMES: "1"},
            }
        },
        "keepUnchecked": True,
    }


def native_interface():
    return MaaFWInterface.model_validate(
        {
            "name": "MaaStellaSora",
            "interface_version": 2,
            "controller": [{"name": CONTROLLER, "type": "Win32"}],
            "resource": [{"name": RESOURCE, "path": ["resource"]}],
            "task": [
                {
                    "name": TRIAL,
                    "entry": TRIBULATION_ENTRY,
                    "option": [
                        OPTION_TRIBULATION_STAGE,
                        OPTION_SKIP_DIFFICULTY,
                        OPTION_CONSUME_ALL,
                    ],
                },
                {"name": ACTIVITY, "entry": ACTIVITY_ENTRY},
            ],
            "option": {
                OPTION_TRIBULATION_STAGE: {
                    "type": "select",
                    "default_case": BASE,
                    "cases": [{"name": stage} for stage in (BASE, STAGE_A, STAGE_B)],
                },
                OPTION_SKIP_DIFFICULTY: {
                    "type": "switch",
                    "default_case": "No",
                    "cases": [
                        {"name": "No", "option": [OPTION_DIFFICULTY]},
                        {"name": "Yes"},
                    ],
                },
                OPTION_DIFFICULTY: {
                    "type": "input",
                    "inputs": [
                        {
                            "name": INPUT_DIFFICULTY,
                            "pipeline_type": "string",
                            "default": "1",
                            "verify": r"^\d+$",
                        }
                    ],
                    "pipeline_override": {
                        DIFFICULTY_NODE: {
                            "recognition": {
                                "param": {
                                    "expected": [
                                        "Difficulty"
                                        + r"\s*{"
                                        + INPUT_DIFFICULTY
                                        + "}(?!\\d)"
                                    ]
                                }
                            }
                        }
                    },
                },
                OPTION_CONSUME_ALL: {
                    "type": "switch",
                    "default_case": "No",
                    "cases": [
                        {"name": "No", "option": [OPTION_FIGHT_TIMES]},
                        {"name": "Yes"},
                    ],
                },
                OPTION_FIGHT_TIMES: {
                    "type": "input",
                    "inputs": [
                        {
                            "name": INPUT_FIGHT_TIMES,
                            "pipeline_type": "int",
                            "default": "1",
                            "verify": r"^[1-9]\d*$",
                        }
                    ],
                    "pipeline_override": {
                        COUNT_NODE: {
                            "action": {
                                "type": "Custom",
                                "param": {
                                    "custom_action": "utool_calc_repeat",
                                    "custom_action_param": "{"
                                    + INPUT_FIGHT_TIMES
                                    + "}",
                                },
                            }
                        }
                    },
                },
            },
        }
    )


async def fixture(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    app, frontend = await mount_frontend(monkeypatch)
    plans = []
    for name, stage, difficulty, times in (
        ("Plan A", STAGE_A, 2, 3),
        ("Plan B", STAGE_B, 4, 7),
    ):
        pid = Config.PlanConfig.add(
            MSSPlanConfig,
            payload={
                "info": {"name": name, "mode": "ALL"},
                "ALL": {
                    "Key": {
                        "TribulationStage": stage,
                        "Difficulty": difficulty,
                        "FightTimes": times,
                    }
                },
            },
        )
        plans.append(pid)
    await Config.PlanConfig.commit()
    sid, script = await Config.add_script("MSS")
    uid, user = await Config.add_user(
        str(sid),
        payload={
            "info": {"name": "Fixture"},
            "Task": {"TaskSnapshot": json.dumps(source_snapshot(), ensure_ascii=False)},
            "Data": {"ProxyTimes": 4},
        },
    )
    root = tmp_path / "synthetic-native-project"
    (root / "resource").mkdir(parents=True)
    headers = {
        "X-Plugin-Ui-Provider": NAME,
        "X-Plugin-Ui-Activation": frontend.activation_id,
        "X-Plugin-Ui-Page": "user",
    }
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    return SimpleNamespace(
        sid=str(sid),
        uid=str(uid),
        script=script,
        user=user,
        plans=plans,
        root=root,
        interface=native_interface(),
        client=client,
        headers=headers,
        url=f"/api/plugin/{NAME}/editor/user/{sid}/{uid}/flavor",
    )


async def set_flavor(ctx, pid, activity):
    response = await ctx.client.put(
        ctx.url,
        headers=ctx.headers,
        json={"planMode": str(pid), "activityFirst": activity},
    )
    assert response.status_code == 200, response.text
    assert response.json()["planMode"] == str(pid)
    assert response.json()["activityFirst"] is activity


def actual_plan(ctx):
    """Original account_run's inspection -> arrangement -> build pipeline."""
    raw = json.loads(ctx.user.Task.TaskSnapshot)
    raw = open_task_snapshot(raw, ctx.interface)
    inspection = inspect_task_snapshot(ctx.root, ctx.interface, raw, iso_weekday=3)
    expansion = expand_task_snapshot(
        ctx.root,
        ctx.interface,
        task_snapshot=raw,
        selected_preset=None,
        iso_weekday=3,
        rules=EMPTY_PLAN_RULES,
        inspection=inspection,
    )
    state = mss_arrange_head(
        ctx.interface,
        list(expansion.task_ids),
        dict(expansion.task_options),
        excluded_ids=expansion.excluded_task_ids,
        plan_key=config_view.plan_slot(ctx.user, pytest.fail),
        if_activity_first=config_view.if_activity_first_raw(ctx.user),
        log=lambda _: None,
    )
    ids, options = mss_arrange_tail(
        state,
        True,
        interface_model=ctx.interface,
        log=lambda _: None,
    )
    run = build_arranged_plan(
        ctx.root,
        ctx.interface,
        expansion=expansion,
        inspection=inspection,
        task_ids=ids,
        task_options=options,
        task_snapshot=raw,
        controller_name=CONTROLLER,
        resource_name=RESOURCE,
        script_hotkeys=None,
        rules=EMPTY_PLAN_RULES,
        client_version="5.10.0b4",
    )
    trial = next(task for task in run.tasks if task.name == TRIAL)
    return (
        [task.entry for task in run.tasks],
        trial.options[OPTION_TRIBULATION_STAGE],
        trial.options[OPTION_DIFFICULTY][INPUT_DIFFICULTY],
        trial.pipelineOverride[COUNT_NODE]["action"]["param"]["custom_action_param"],
    )


@pytest.mark.asyncio
async def test_restore_restores_plan_execution_and_activity_switch(
    monkeypatch, tmp_path
):
    ctx = await fixture(monkeypatch, tmp_path)
    async with ctx.client:
        await set_flavor(ctx, ctx.plans[0], True)
        before = actual_plan(ctx)
        assert before == ([ACTIVITY_ENTRY, TRIBULATION_ENTRY], STAGE_A, "2", 3)
        backup = await Config.ensure_config_backup(ctx.sid, ctx.uid, "mas")
        assert backup["created"]
        await set_flavor(ctx, ctx.plans[1], False)
        changed = actual_plan(ctx)
        assert changed == ([TRIBULATION_ENTRY], STAGE_B, "4", 7)
        await Config.restore_config_backup(ctx.sid, ctx.uid, backup["time"], "mas")
        assert actual_plan(ctx) == before
        current = await ctx.client.get(ctx.url, headers=ctx.headers)
        assert current.status_code == 200
        assert current.json()["planMode"] == str(ctx.plans[0])
        assert current.json()["activityFirst"] is True
        assert ctx.user.Data.ProxyTimes == 4
        assert json.loads(ctx.user.Task.TaskSnapshot) == source_snapshot()
        # Current B was automatically saved before restoring A.
        items = (await Config.list_config_backups(ctx.sid, ctx.uid, "mas"))["items"]
        second = next(row["time"] for row in items if row["time"] != backup["time"])
        await Config.restore_config_backup(ctx.sid, ctx.uid, second, "mas")
        assert actual_plan(ctx) == changed


@pytest.mark.asyncio
async def test_plan_only_and_activity_only_edits_create_distinct_backups(
    monkeypatch, tmp_path
):
    ctx = await fixture(monkeypatch, tmp_path)
    async with ctx.client:
        await set_flavor(ctx, ctx.plans[0], True)
        first = await Config.ensure_config_backup(ctx.sid, ctx.uid, "mas")
        assert first["created"]
        assert not (await Config.ensure_config_backup(ctx.sid, ctx.uid, "mas"))[
            "created"
        ]
        await set_flavor(ctx, ctx.plans[1], True)
        second = await Config.ensure_config_backup(ctx.sid, ctx.uid, "mas")
        assert second["created"]
        await set_flavor(ctx, ctx.plans[1], False)
        third = await Config.ensure_config_backup(ctx.sid, ctx.uid, "mas")
        assert third["created"]
        assert len({first["time"], second["time"], third["time"]}) == 3


@pytest.mark.asyncio
async def test_runtime_backup_and_preview_restore_same_queue_controls(
    monkeypatch, tmp_path
):
    ctx = await fixture(monkeypatch, tmp_path)
    async with ctx.client:
        await set_flavor(ctx, ctx.plans[0], True)
        worker = object.__new__(MSSManager)
        worker.script_info = SimpleNamespace(script_id=ctx.sid)
        worker.archive_user(ctx.user, ctx.uid)
        (item,) = (await Config.list_config_backups(ctx.sid, ctx.uid, "mas"))["items"]
        preview = (
            await Config.get_config_backup_preview(
                ctx.sid, ctx.uid, item["time"], "mas"
            )
        )["data"]
        await set_flavor(ctx, FIXED, False)
        await Config.restore_config_backup(ctx.sid, ctx.uid, item["time"], "mas")
        assert actual_plan(ctx) == (
            [ACTIVITY_ENTRY, TRIBULATION_ENTRY],
            STAGE_A,
            "2",
            3,
        )
        section = next(item for item in preview["sections"] if item["name"] == "mss")
        assert [row["value"] for row in section["rows"]] == ["Plan A", "开启"]
        # The restore preimage is the explicit Fixed / disabled state, so it too
        # can be recovered and previewed, rather than being treated as absent.
        items = (await Config.list_config_backups(ctx.sid, ctx.uid, "mas"))["items"]
        fixed_time = next(row["time"] for row in items if row["time"] != item["time"])
        fixed_preview = (
            await Config.get_config_backup_preview(ctx.sid, ctx.uid, fixed_time, "mas")
        )["data"]
        section = next(i for i in fixed_preview["sections"] if i["name"] == "mss")
        assert [row["value"] for row in section["rows"]] == ["固定配置", "关闭"]
        await Config.restore_config_backup(ctx.sid, ctx.uid, fixed_time, "mas")
        assert actual_plan(ctx) == ([TRIBULATION_ENTRY], BASE, "1", 1)
        assert ctx.user.info.plan_mode == FIXED
        assert ctx.user.info.if_activity_first is False


@pytest.mark.asyncio
async def test_old_overlay_without_new_keys_keeps_current_flavor(monkeypatch, tmp_path):
    ctx = await fixture(monkeypatch, tmp_path)
    async with ctx.client:
        await set_flavor(ctx, ctx.plans[1], False)
        previous = actual_plan(ctx)
        legacy = read_overlay_values(ctx.user)
        assert "PlanMode" not in legacy and "IfActivityFirst" not in legacy
        legacy["Notes"] = "legacy notes"
        backup = archive_mas_backup(ctx.sid, ctx.uid, legacy)
        assert backup is not None
        await Config.restore_config_backup(ctx.sid, ctx.uid, backup.name, "mas")
        assert ctx.user.info.notes == "legacy notes"
        assert (str(ctx.user.info.plan_mode), ctx.user.info.if_activity_first) == (
            str(ctx.plans[1]),
            False,
        )
        assert actual_plan(ctx) == previous


@pytest.mark.asyncio
async def test_deleted_plan_uses_existing_reference_correction(monkeypatch, tmp_path):
    ctx = await fixture(monkeypatch, tmp_path)
    async with ctx.client:
        await set_flavor(ctx, ctx.plans[0], False)
        backup = await Config.ensure_config_backup(ctx.sid, ctx.uid, "mas")
        assert backup["created"]
        await set_flavor(ctx, ctx.plans[1], True)
        Config.PlanConfig.remove(ctx.plans[0])
        await Config.PlanConfig.commit()
        preview = (
            await Config.get_config_backup_preview(
                ctx.sid, ctx.uid, backup["time"], "mas"
            )
        )["data"]
        section = next(i for i in preview["sections"] if i["name"] == "mss")
        assert section["rows"][0]["value"] == "原计划表不可用"

        # Establish how the original model handles a deleted reference; restoration
        # must not invent another reference or resurrect the removed plan.
        await Config.update_user(
            ctx.sid, ctx.uid, {"info": {"plan_mode": str(ctx.plans[0])}}
        )
        assert ctx.user.info.plan_mode == FIXED
        await set_flavor(ctx, ctx.plans[1], True)
        await Config.restore_config_backup(ctx.sid, ctx.uid, backup["time"], "mas")
        assert ctx.user.info.plan_mode == FIXED
        assert ctx.user.info.if_activity_first is False
        assert actual_plan(ctx) == ([TRIBULATION_ENTRY], BASE, "1", 1)


@pytest.mark.asyncio
async def test_account_backup_restores_reference_not_shared_plan_contents(
    monkeypatch, tmp_path
):
    ctx = await fixture(monkeypatch, tmp_path)
    async with ctx.client:
        await set_flavor(ctx, ctx.plans[0], False)
        backup = await Config.ensure_config_backup(ctx.sid, ctx.uid, "mas")
        assert backup["created"]
        await set_flavor(ctx, ctx.plans[1], True)
        plan = Config.PlanConfig[ctx.plans[0]]
        await Config.update_plan(
            str(ctx.plans[0]),
            {"ALL": {"Key": plan.ALL.Key.model_dump() | {"FightTimes": 9}}},
        )
        after_edit = await plan.to_dict()
        await Config.restore_config_backup(ctx.sid, ctx.uid, backup["time"], "mas")
        assert await plan.to_dict() == after_edit
        assert ctx.user.info.plan_mode == ctx.plans[0]
        assert actual_plan(ctx) == ([TRIBULATION_ENTRY], STAGE_A, "2", 9)
