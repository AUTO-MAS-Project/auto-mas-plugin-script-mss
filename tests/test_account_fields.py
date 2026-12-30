import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.api._config_editors import config_editor_context
from app.core import Config
from app.core.notify.bootstrap import TargetConfigView
from auto_mas_core import TagItem
from auto_mas_core.host.config import UiVisibility
from maafw_interface.host.backup_archive import archive_mas_backup
from test_ui import mount_frontend

import mss_adapter
from mss_adapter import config_view
from mss_adapter.config import MSSPlanConfig, MSSUserConfig
from mss_adapter.restore import _files, _restore

# 正式版存盘的账号：大写分组，账号还叫更早的 Account
WEBHOOK_ID = "0d1a2b3c-0000-4000-8000-000000000001"
RELEASED = {
    "Info": {
        "Name": "主号",
        "Status": False,
        "RemainedDay": 5,
        "Notes": "周末跑",
        "Account": "login",
        "Password": "secret",
        "IfScriptBeforeTask": True,
        "IfScriptAfterTask": True,
        "IfActivityFirst": False,
    },
    "Notify": {
        "Enabled": True,
        "IfSendMail": True,
        "ToAddress": "a@b.c",
        "IfServerChan": True,
        "ServerChanKey": "key",
        "IfSendStatistic": True,
    },
    "Notify_CustomWebhooks": {
        "order": [{"uid": WEBHOOK_ID, "type": "Webhook"}],
        "data": {WEBHOOK_ID: {"Info": {"Name": "钩子"}}},
    },
    "Data": {"ProxyTimes": 2},
    "Task": {"SelectedPreset": "日常"},
}


async def _released_account(monkeypatch, tmp_path):
    # 宿主不收自己目录里的脚本，工作目录另放一层
    host = tmp_path / "host"
    host.mkdir()
    monkeypatch.chdir(host)
    await mount_frontend(monkeypatch)
    before, after = tmp_path / "before.bat", tmp_path / "after.bat"
    before.touch()
    after.touch()
    scripts = {"ScriptBeforeTask": str(before), "ScriptAfterTask": str(after)}
    payload = RELEASED | {"Info": RELEASED["Info"] | scripts}
    uid, script = await Config.add_script(
        "MSS", payload={"Info": {"ProjectLabel": "Demo"}}
    )
    user_uid, user = await Config.add_user(str(uid), payload=payload)
    return str(uid), script, str(user_uid), user, (before, after)


@pytest.mark.asyncio
async def test_released_account_moves_to_lowercase(monkeypatch, tmp_path):
    _, _, _, user, (before, after) = await _released_account(monkeypatch, tmp_path)
    info, notify = user.info, user.notify
    assert (info.name, info.enabled, info.remained_day, info.notes) == (
        "主号",
        False,
        5,
        "周末跑",
    )
    assert (info.id, info.password) == ("login", "secret")
    assert info.if_script_before_task and info.if_script_after_task
    assert info.if_activity_first is False and info.plan_mode == "Fixed"
    assert (info.script_before_task, info.script_after_task) == (before, after)
    assert (notify.enabled, notify.if_send_mail, notify.to_address) == (
        True,
        True,
        "a@b.c",
    )
    assert (notify.if_server_chan, notify.server_chan_key) == (True, "key")
    assert notify.if_send_statistic
    assert [hook.Info.Name for hook in user.custom_webhooks.values()] == ["钩子"]
    assert TargetConfigView(user).get("Notify", "IfSendStatistic") is True

    stored = await user.to_dict()
    assert {"Info", "Notify", "Notify_CustomWebhooks"}.isdisjoint(stored)
    assert {"tags", "mode", "plan_id"}.isdisjoint(stored["info"])
    assert stored["info"]["id"] not in ("", "login")
    assert stored["info"]["password"] not in ("", "secret")
    assert stored["Data"]["ProxyTimes"] == 2
    assert stored["Task"]["SelectedPreset"] == "日常"

    reloaded = MSSUserConfig.build(payload=json.loads(json.dumps(stored)))
    await reloaded.activate()
    assert (reloaded.info.name, reloaded.info.id) == ("主号", "login")
    assert await reloaded.to_dict() == stored

    # Id 是后来的名字，两个都在时以它为准
    renamed = MSSUserConfig.build(payload={"Info": {"Id": "new", "Account": "old"}})
    await renamed.activate()
    assert renamed.info.id == "new"


@pytest.mark.asyncio
async def test_partial_update_changes_one_field(monkeypatch, tmp_path):
    script_id, _, user_id, user, _ = await _released_account(monkeypatch, tmp_path)
    before = await user.to_dict()
    await Config.update_user(script_id, user_id, {"info": {"notes": "改过"}})
    after = await user.to_dict()
    assert after["info"].pop("notes") == "改过"
    assert before["info"].pop("notes") == "周末跑"
    assert after == before

    # 关掉通知总开关后，下面的渠道和统计信息都置灰
    await Config.update_user(script_id, user_id, {"notify": {"enabled": False}})
    for field in ("if_send_mail", "if_send_statistic"):
        assert user._ui_visibility("notify", field) == UiVisibility.DISABLE
    assert user.notify.if_send_statistic


@pytest.mark.asyncio
async def test_run_can_deduct_remaining_days(monkeypatch, tmp_path):
    from unittest.mock import AsyncMock

    from app.config import ConfigCollection, config_manager
    from app.models.task import TaskMode
    from app.task.script_expander import ScriptExpander
    from app.utils import io as config_io
    from test_account_handoff import prepare

    from mss_adapter.config import MSSConfig

    store = tmp_path / "scripts.yaml"
    scripts = ConfigCollection.build([MSSConfig], file=store)
    await scripts.activate()
    sid = scripts.add(MSSConfig)
    await scripts.commit()
    script = scripts[sid]
    uid = script.users.add(
        MSSUserConfig, payload={"info": {"enabled": True, "remained_day": 5}}
    )
    await script.users.commit()
    for count in (1, 2):
        run, _, _ = await prepare(monkeypatch, script.users)
        run.script_config = script

        async def succeed(worker):
            assert worker.user_config.is_locked
            worker.check_result = "Pass"
            worker.run_complete = True
            worker._save_user_history = AsyncMock()
            worker._send_success_notify = AsyncMock()
            worker._push_user_statistics = AsyncMock()
            try:
                await worker._settle_user()
            finally:
                worker._history_temp.cleanup()

        run.spawn = succeed
        assert run.task_info.mode == TaskMode.AUTO_PROXY
        manager = ScriptExpander(run.task_info, SimpleNamespace(manager_factories={}))
        await manager._run_plugin(run)
        assert run.error is None
        await config_manager.flush()
        row = config_io.read_dict_file(store)["data"][str(sid)]["users"]["data"][
            str(uid)
        ]
        assert (row["info"]["remained_day"], row["Data"]["ProxyTimes"]) == (4, count)


@pytest.mark.asyncio
async def test_list_and_editor_projection(monkeypatch, tmp_path):
    _, script, _, user, _ = await _released_account(monkeypatch, tmp_path)
    assert script.model_dump(mode="json")["info"]["project_label"] == "Demo"

    info = user.model_dump(mode="json", context={"audience": "api"})["info"]
    assert [tag["text"].split("：")[0] for tag in info["tags"]] == [
        "上次",
        "任务",
        "剩余天数",
        "备注",
    ]
    assert (info["id"], info["password"]) == ("login", "secret")
    # 没有配置来源和计划表：列表不显示「共享配置 · 覆写」，账号页也没有对应的字段
    unused = {"config_path", "mode", "if_quick_config", "plan_id"}
    assert not any(info.get(field) for field in unused)
    hints = {hint["field"]: hint for hint in user.ui.hints["info"]}
    assert unused.isdisjoint(hints)
    # 说明会显示成问号，只有这三项有
    shown = {"name", "enabled", "notes", "id", "password"}
    shown |= {"plan_mode", "if_activity_first"}
    explained = {"remained_day", "if_script_before_task", "if_script_after_task"}
    assert not any(hints[field].get("description") for field in shown)
    assert all(hints[field].get("description") for field in explained)
    # 宿主的通知字段自带说明，用空的 tip 词条盖掉；词表按插件、宿主、说明的顺序取
    notify = {h["field"] for h in user.ui.hints["notify"] if h.get("description")}
    for path in (Path(mss_adapter.__file__).parent / "i18n").glob("*.json"):
        texts = json.loads(path.read_text(encoding="utf-8"))
        for field in notify:
            key = f"plugins.mss_adapter.user.config.notify.{field}.tip"
            assert texts[key] == "", (path.name, field)
        # 这两项宿主词表里没有，宿主画预设界面或提示保存失败时只能用插件的词条
        for key in (
            "plan_mode.label",
            "plan_mode.options.Fixed",
            "if_activity_first.label",
        ):
            assert texts.get(f"plugins.mss_adapter.user.config.info.{key}"), (
                path.name,
                key,
            )
    assert config_editor_context(user).blocks is None


@pytest.mark.asyncio
async def test_released_backup_restores_account(monkeypatch, tmp_path):
    script_id, script, user_id, user, _ = await _released_account(monkeypatch, tmp_path)
    ctx = SimpleNamespace(
        script_id=script_id, user_id=user_id, script_config=script, config=Config
    )
    files = await _files(ctx)
    assert json.loads(files["_mas_overlay.json"])["Id"] == "login"
    saved = archive_mas_backup(script_id, user_id, {"Id": "old", "Notes": "旧备注"})
    await _restore(ctx, saved.name)
    assert (user.info.id, user.info.notes, user.info.name) == ("old", "旧备注", "主号")


@pytest.mark.asyncio
async def test_released_plan_and_reference(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    await mount_frontend(monkeypatch)
    names = ("Monday", "Day1", "Day2", "Day3")
    released = {
        "Info": {"Name": "周常", "Mode": "Rotate", "RotateDays": 3},
        **{name: {"Key": {"FightTimes": i}} for i, name in enumerate(names, 2)},
    }
    plan_id = Config.PlanConfig.add(MSSPlanConfig, payload=released)
    await Config.PlanConfig.commit()
    plan = Config.PlanConfig[plan_id]
    assert plan.info.model_dump() == {
        "name": "周常",
        "mode": "Rotate",
        "rotate_days": 3,
    }
    assert "Info" not in await plan.to_dict()

    # 2026-12-21 是周一
    day = datetime(2026, 12, 21)
    assert plan.current_group(day) == f"Day{day.toordinal() % 3 + 1}"
    monkeypatch.setattr(
        "mss_adapter.config.datetime", SimpleNamespace(now=lambda tz: day)
    )

    script_id, _ = await Config.add_script("MSS")
    _, user = await Config.add_user(
        str(script_id), payload={"Info": {"PlanMode": str(plan_id)}}
    )
    assert user.info.plan_mode == plan_id
    monkeypatch.setattr(
        MSSUserConfig, "related_config", {"PlanConfig": Config.PlanConfig}
    )
    today = names.index(plan.current_group(day)) + 2
    assert config_view.plan_slot(user, pytest.fail)["FightTimes"] == today
    plan.info.mode = "Weekly"
    await plan.commit()
    assert config_view.plan_slot(user, pytest.fail)["FightTimes"] == 2

    reloaded = MSSUserConfig.build(payload=json.loads(json.dumps(await user.to_dict())))
    await reloaded.activate()
    assert reloaded.info.plan_mode == plan_id


def test_list_tag_error_is_shown(monkeypatch):
    def fail(self):
        raise ValueError("标签生成失败")

    monkeypatch.setattr(MSSUserConfig, "getTags", fail)
    assert MSSUserConfig().info.tags == [TagItem(text="标签生成失败", color="red")]
