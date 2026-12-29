"""把现有的 MSS 账号快照接入宿主的配置恢复块。"""

import asyncio
import json
from functools import partial

from auto_mas_core import ConfigRestorePool, RestoreContext
from auto_mas_core.host.utils_common_config import archive
from auto_mas_core.services import run_in_worker
from maafw_interface.host.backup_archive import (
    archive_mas_backup,
    build_native_preview,
    build_overlay_preview,
    collect_native_files,
    group_overlay,
    mas_backup_root,
    native_backup_root,
    restore_mas_backup,
    restore_native_backup,
)
from maafw_interface.host.services import (
    PROJECT_RUN_RELEASE,
    PROJECT_RUN_RESERVE,
)
from maafw_interface.native.layout import view_dir

from .config import MSSPlanConfig
from .config_view import overlay_values
from .rules import PLAN_MODE_FIXED
from .services import client

_MSS_OVERLAY_INFO = {
    "PlanMode": "plan_mode",
    "IfActivityFirst": "if_activity_first",
}


def _user_overlay(ctx: RestoreContext) -> dict:
    assert ctx.user_id is not None
    return overlay_values(ctx.script_config.users[ctx.user_id])


async def _files(ctx: RestoreContext):
    return {
        archive.OVERLAY_SIDECAR_NAME: json.dumps(
            _user_overlay(ctx), ensure_ascii=False, indent=2
        )
    }


async def _root(ctx: RestoreContext):
    assert ctx.user_id is not None
    return mas_backup_root(ctx.script_id, ctx.user_id)


async def _preview(ctx: RestoreContext, timestamp: str):
    assert ctx.user_id is not None
    overlay = await asyncio.to_thread(
        restore_mas_backup, ctx.script_id, ctx.user_id, timestamp
    )
    if overlay is None:
        raise ValueError("备份缺少 MSS 账号快照")
    preview = build_overlay_preview(overlay)
    rows = []
    if "PlanMode" in overlay:
        mode = str(overlay["PlanMode"])
        if mode == PLAN_MODE_FIXED:
            value = "固定配置"
        else:
            plan = ctx.config.PlanConfig.get(mode)
            value = (
                plan.info.name if isinstance(plan, MSSPlanConfig) else "原计划表不可用"
            )
        rows.append({"key": "计划表（引用）", "value": value})
    if "IfActivityFirst" in overlay:
        rows.append(
            {
                "key": "活动优先",
                "value": "开启" if overlay["IfActivityFirst"] else "关闭",
            }
        )
    if rows:
        preview["sections"].append(
            {"name": "mss", "label": "MSS 任务编排", "rows": rows}
        )
    return preview


async def _restore(ctx: RestoreContext, timestamp: str):
    assert ctx.user_id is not None
    overlay = await asyncio.to_thread(
        restore_mas_backup, ctx.script_id, ctx.user_id, timestamp
    )
    if overlay is None:
        raise ValueError("备份缺少 MSS 账号快照")
    await asyncio.to_thread(
        archive_mas_backup, ctx.script_id, ctx.user_id, _user_overlay(ctx), force=True
    )
    # Restore only the saved account reference, not the shared plan's contents.
    # Older snapshots lack these keys; leave the corresponding current fields alone.
    payload = group_overlay(
        {key: value for key, value in overlay.items() if key not in _MSS_OVERLAY_INFO}
    )
    info = {
        field: overlay[key]
        for key, field in _MSS_OVERLAY_INFO.items()
        if key in overlay
    }
    if info:
        payload.setdefault("info", {}).update(info)
    await ctx.config.update_user(ctx.script_id, ctx.user_id, payload)


async def _native_files(ctx: RestoreContext):
    return await asyncio.to_thread(collect_native_files, view_dir(ctx.script_id))


async def _native_root(ctx: RestoreContext):
    return native_backup_root(ctx.script_id, view_dir(ctx.script_id))


async def _preview_native(ctx: RestoreContext, timestamp: str):
    return await asyncio.to_thread(
        build_native_preview, ctx.script_id, view_dir(ctx.script_id), timestamp
    )


async def _restore_native(ctx: RestoreContext, timestamp: str):
    root = view_dir(ctx.script_id)
    if not root.is_dir():
        raise ValueError("请先导入 MaaStellaSora 项目")
    service = client("恢复项目配置")
    reservation = (
        await service.call(
            PROJECT_RUN_RESERVE, {"script_id": ctx.script_id, "purpose": "restore"}
        )
    ).expect_ok()
    if reservation.skipped:
        raise ValueError(reservation.message)
    try:
        # 取消时也须等文件写入真正退出，再把预约交还项目服务。
        await run_in_worker(
            partial(restore_native_backup, ctx.script_id, root, timestamp)
        )
    finally:
        (
            await service.call(
                PROJECT_RUN_RELEASE, {"reservation_id": reservation["reservation_id"]}
            )
        ).expect_ok()


RESTORE_POOLS = (
    ConfigRestorePool(
        key="mas",
        kind="user",
        editor_scope="user",
        mas_base="user_only",
        files=_files,
        backup_root=_root,
        preview=_preview,
        restore=_restore,
    ),
    ConfigRestorePool(
        key="native",
        kind="script",
        editor_scope="user",
        files=_native_files,
        backup_root=_native_root,
        preview=_preview_native,
        restore=_restore_native,
    ),
)
