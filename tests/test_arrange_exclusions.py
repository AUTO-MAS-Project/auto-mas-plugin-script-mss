"""MSS automatic insertion must obey the explicit account queue."""

from copy import deepcopy

import pytest
from auto_mas_core.host.models_config_shared import schema_model
from auto_mas_core.host.utils import constants
from maafw_interface.interface.models import MaaFWInterface
from maafw_interface.interface.plan_rules import EMPTY_PLAN_RULES
from maafw_interface.interface.task_config import MaaFWTaskPresetSnapshot
from maafw_interface.runner.run_plan import (
    ALL_TASKS_SKIPPED_MESSAGE,
    MaaFWRunPlanError,
)
from maafw_interface.runner.task_selection import (
    build_arranged_plan,
    expand_task_snapshot,
    inspect_task_snapshot,
)

from mss_adapter.arrange import (
    OPTION_TRIBULATION_STAGE,
    mss_arrange_head,
    mss_arrange_tail,
)
from mss_adapter.rules import ACTIVITY_ENTRY, CLIMB_ENTRY, TRIBULATION_ENTRY

DAY = 3
DUP_ACTIVITY = "Activity__MAS_DUP__test2"
DUP_TRIAL = "Tribulation__MAS_DUP__test2"
DUP_TRIAL3 = "Tribulation__MAS_DUP__test3"
PLAN_STAGE = constants.MSS_TRIBULATION_STAGES[1]
FIXED_STAGE = constants.MSS_TRIBULATION_STAGES[0]


@pytest.fixture
def project(tmp_path):
    (tmp_path / "resource").mkdir()
    interface = MaaFWInterface.model_validate(
        {
            "interface_version": 2,
            "name": "MaaStellaSora",
            "controller": [{"name": "Desktop", "type": "Win32"}],
            "resource": [{"name": "Default", "path": ["resource"]}],
            "task": [
                {"name": "Daily", "entry": "Daily"},
                {"name": "Activity", "entry": ACTIVITY_ENTRY, "option": ["Choice"]},
                {
                    "name": "Tribulation",
                    "entry": TRIBULATION_ENTRY,
                    "option": [OPTION_TRIBULATION_STAGE, "Choice"],
                },
                {"name": "Climb", "entry": CLIMB_ENTRY},
            ],
            "option": {
                OPTION_TRIBULATION_STAGE: {
                    "type": "select",
                    "cases": [{"name": stage} for stage in (FIXED_STAGE, PLAN_STAGE)],
                    "default_case": FIXED_STAGE,
                },
                "Choice": {
                    "type": "select",
                    "cases": [{"name": choice} for choice in ("A", "B")],
                    "default_case": "A",
                },
            },
        }
    )
    return tmp_path, interface


def snapshot(order, *, disabled=(), off_day=(), options=None):
    return MaaFWTaskPresetSnapshot(
        taskOrder=order,
        taskChecked={task: task not in disabled for task in order},
        taskOptions=options or {},
        taskSchedules={task: {"weekdays": [1]} for task in off_day},
        keepUnchecked=True,
    ).model_dump(mode="json")


def arrange_plan(project, raw, *, activity_first=True, plan=False, active=True):
    root, interface = project
    previous = deepcopy(raw)
    inspection = inspect_task_snapshot(root, interface, raw, iso_weekday=DAY)
    expansion = expand_task_snapshot(
        root,
        interface,
        task_snapshot=raw,
        selected_preset=None,
        iso_weekday=DAY,
        rules=EMPTY_PLAN_RULES,
        inspection=inspection,
    )
    logs = []
    state = mss_arrange_head(
        interface,
        list(expansion.task_ids),
        dict(expansion.task_options),
        excluded_ids=expansion.excluded_task_ids,
        plan_key=(
            schema_model.MSSPlanKey(TribulationStage=PLAN_STAGE).model_dump()
            if plan
            else None
        ),
        if_activity_first=activity_first,
        log=logs.append,
    )
    ids, options = mss_arrange_tail(
        state, active, interface_model=interface, log=logs.append
    )
    run_plan = build_arranged_plan(
        root,
        interface,
        expansion=expansion,
        inspection=inspection,
        task_ids=ids,
        task_options=options,
        task_snapshot=raw,
        controller_name="Desktop",
        resource_name="Default",
        script_hotkeys=None,
        rules=EMPTY_PLAN_RULES,
        client_version="5.10.0b4",
    )
    assert raw == previous
    return expansion, state, ids, run_plan


@pytest.mark.parametrize(
    "name,task,plan",
    [
        ("Activity", DUP_ACTIVITY, False),
        ("Tribulation", DUP_TRIAL, True),
    ],
)
@pytest.mark.parametrize("exclusion", ["disabled", "off_day"])
def test_excluded_duplicate_is_not_reinserted(project, name, task, plan, exclusion):
    # The user duplicated a task, deleted the original, and disabled or
    # scheduled the remaining copy for another day. Daily still runs.
    raw = snapshot(["Daily", task], **{exclusion: [task]})
    expansion, state, ids, run_plan = arrange_plan(
        project, raw, activity_first=not plan, plan=plan
    )
    assert expansion.excluded_task_ids == {task}
    assert [t.name for t in run_plan.tasks] == ["Daily"]
    assert ids == ["Daily"]
    assert not state.probe_needed
    assert any(t.name == name for t in run_plan.skippedTasks)


def test_disabled_plain_names_still_block_automatic_insertion(project):
    raw = snapshot(
        ["Daily", "Activity", "Tribulation"],
        disabled=["Activity", "Tribulation"],
    )
    _, state, ids, run_plan = arrange_plan(project, raw, plan=True)
    assert not state.probe_needed
    assert ids == ["Daily"]
    assert [t.name for t in run_plan.tasks] == ["Daily"]


def test_unconfigured_tasks_are_still_automatically_inserted(project):
    raw = snapshot(["Daily", "Climb"])
    _, state, ids, run_plan = arrange_plan(project, raw, plan=True)
    assert state.probe_needed
    assert ids == ["Daily", "Activity", "Tribulation", "Climb"]
    assert [t.name for t in run_plan.tasks] == ids
    assert run_plan.tasks[2].options[OPTION_TRIBULATION_STAGE] == PLAN_STAGE


@pytest.mark.parametrize("exclusion", ["disabled", "off_day"])
def test_enabled_activity_copy_is_not_suppressed(project, exclusion):
    raw = snapshot(
        ["Daily", "Climb", "Activity", DUP_ACTIVITY, "Tribulation"],
        options={"Activity": {"Choice": "A"}, DUP_ACTIVITY: {"Choice": "B"}},
        **{exclusion: ["Activity"]},
    )
    _, state, ids, run_plan = arrange_plan(project, raw)
    assert state.probe_needed
    assert ids == ["Daily", DUP_ACTIVITY, "Tribulation", "Climb"]
    assert [t.name for t in run_plan.tasks] == [
        "Daily",
        "Activity",
        "Tribulation",
        "Climb",
    ]
    assert run_plan.tasks[1].options["Choice"] == "B"


@pytest.mark.parametrize("exclusion", ["disabled", "off_day"])
def test_trial_plan_only_overwrites_first_enabled_copy(project, exclusion):
    raw = snapshot(
        ["Daily", "Tribulation", DUP_TRIAL, "Climb", DUP_TRIAL3],
        options={
            DUP_TRIAL: {OPTION_TRIBULATION_STAGE: FIXED_STAGE, "Choice": "B"},
            DUP_TRIAL3: {OPTION_TRIBULATION_STAGE: FIXED_STAGE, "Choice": "A"},
        },
        **{exclusion: ["Tribulation"]},
    )
    _, state, ids, run_plan = arrange_plan(
        project, raw, activity_first=False, plan=True
    )
    assert not state.probe_needed
    assert ids == ["Daily", DUP_TRIAL, DUP_TRIAL3, "Climb"]
    assert [t.name for t in run_plan.tasks] == [
        "Daily",
        "Tribulation",
        "Tribulation",
        "Climb",
    ]
    assert run_plan.tasks[1].options[OPTION_TRIBULATION_STAGE] == PLAN_STAGE
    assert run_plan.tasks[1].options["Choice"] == "B"
    assert run_plan.tasks[2].options[OPTION_TRIBULATION_STAGE] == FIXED_STAGE
    assert run_plan.tasks[2].options["Choice"] == "A"


def test_all_explicit_tasks_disabled_still_rejected(project):
    raw = snapshot(
        ["Daily", DUP_ACTIVITY, DUP_TRIAL], disabled=["Daily", DUP_ACTIVITY, DUP_TRIAL]
    )
    with pytest.raises(MaaFWRunPlanError) as error:
        arrange_plan(project, raw, plan=True)
    assert str(error.value) == ALL_TASKS_SKIPPED_MESSAGE


def test_activity_unknown_and_explicitly_disabled_priority_not_added(project):
    raw = snapshot(["Daily", "Climb"])
    for active, priority in ((None, True), (False, True), (True, False)):
        _, _, ids, run_plan = arrange_plan(
            project, raw, active=active, activity_first=priority
        )
        assert ids == ["Daily", "Climb"]
        assert [t.name for t in run_plan.tasks] == ids
