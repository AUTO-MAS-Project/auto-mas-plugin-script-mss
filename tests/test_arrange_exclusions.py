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
        controller_name=interface.controller[0].name,
        resource_name=interface.resource[0].name,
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


# Official MaaStellaSora v1.13.0 (9300d09e), imported in this order:
# assets/interface/tasks/climb_tower.json, climb_tower_neural.json,
# climb_tower_vita.json. Normal and Vita share the documented newer-climb entry.
NORMAL = "自动爬塔"
NEURAL = "爬塔（神经网络）"
VITA = "自动爬塔（维塔）"
NEURAL_ENTRY = "星塔_神经网络_入口"
DUP_NORMAL = f"{NORMAL}__MAS_DUP__test2"
DUP_VITA = f"{VITA}__MAS_DUP__test2"
COUNT_OPTION = "新版爬塔_爬塔次数"
COUNT_FIELD = "爬塔次数"


@pytest.fixture
def official_climbs(project):
    root, interface = project
    data = interface.model_dump(mode="json")
    data["resource"] = [{"name": "官服", "path": ["resource"]}]
    data["task"] = [task for task in data["task"] if task["name"] != "Climb"]
    data["task"].extend(
        [
            {"name": "Later", "entry": "Later"},
            {
                "name": NORMAL,
                "entry": CLIMB_ENTRY,
                "group": ["ascension"],
                "option": [COUNT_OPTION],
            },
            {"name": NEURAL, "entry": NEURAL_ENTRY, "group": ["ascension"]},
            {
                "name": VITA,
                "entry": CLIMB_ENTRY,
                "resource": ["官服", "台服", "国际服", "日服"],
                "group": ["ascension"],
                "option": [COUNT_OPTION],
            },
        ]
    )
    data["option"][COUNT_OPTION] = {
        "type": "input",
        "inputs": [{"name": COUNT_FIELD, "pipeline_type": "int", "default": "1"}],
        "pipeline_override": {
            "星塔_循环用节点_agent": {"attach": {"loop_count": "{爬塔次数}"}}
        },
    }
    return root, MaaFWInterface.model_validate(data)


@pytest.mark.parametrize("climb", [NORMAL, VITA])
def test_each_new_climb_moves_to_tail(official_climbs, climb):
    raw = snapshot([climb, "Daily", "Later"])
    _, _, ids, run_plan = arrange_plan(official_climbs, raw, activity_first=False)
    assert ids == ["Daily", "Later", climb]
    assert [t.name for t in run_plan.tasks] == ids


def test_all_climb_copies_keep_relative_order_and_options(official_climbs):
    order = [VITA, "Daily", NORMAL, DUP_VITA, NEURAL, "Later", DUP_NORMAL]
    counts = {VITA: "2", NORMAL: "3", DUP_VITA: "4", DUP_NORMAL: "5"}
    raw = snapshot(
        order,
        options={
            task: {COUNT_OPTION: {COUNT_FIELD: count}} for task, count in counts.items()
        },
    )
    _, _, ids, run_plan = arrange_plan(official_climbs, raw, activity_first=False)
    assert ids == ["Daily", NEURAL, "Later", VITA, NORMAL, DUP_VITA, DUP_NORMAL]
    assert [t.name for t in run_plan.tasks] == [
        "Daily",
        NEURAL,
        "Later",
        VITA,
        NORMAL,
        VITA,
        NORMAL,
    ]
    assert [t.options[COUNT_OPTION][COUNT_FIELD] for t in run_plan.tasks[3:]] == [
        "2",
        "3",
        "4",
        "5",
    ]


@pytest.mark.parametrize("off_day", [False, True])
def test_excluded_climb_copy_is_not_reintroduced(official_climbs, off_day):
    raw = snapshot(
        [DUP_VITA, "Daily", VITA, NORMAL],
        **({"off_day": [DUP_VITA]} if off_day else {"disabled": [DUP_VITA]}),
    )
    expansion, _, ids, run_plan = arrange_plan(
        official_climbs, raw, activity_first=False
    )
    assert expansion.excluded_task_ids == {DUP_VITA}
    assert ids == ["Daily", VITA, NORMAL]
    assert [t.name for t in run_plan.tasks] == ids


@pytest.mark.parametrize(
    "plan,activity_first", [(True, False), (False, True), (True, True)]
)
def test_insertions_use_first_new_climb_as_anchor(
    official_climbs, plan, activity_first
):
    raw = snapshot(["Daily", VITA, "Later", NORMAL])
    _, state, ids, run_plan = arrange_plan(
        official_climbs, raw, plan=plan, activity_first=activity_first
    )
    if plan:
        assert state.ids == ["Daily", "Tribulation", VITA, "Later", NORMAL]
    added = (["Activity"] if activity_first else []) + (["Tribulation"] if plan else [])
    assert ids == ["Daily", *added, "Later", VITA, NORMAL]
    assert [t.name for t in run_plan.tasks] == ids


def test_neural_entry_is_not_automatically_reordered(official_climbs):
    raw = snapshot([NEURAL, "Daily", "Later"])
    _, _, ids, run_plan = arrange_plan(official_climbs, raw, activity_first=False)
    assert ids == [NEURAL, "Daily", "Later"]
    assert [t.name for t in run_plan.tasks] == ids
