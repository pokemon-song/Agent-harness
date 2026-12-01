"""Distance partial credit stays separate from ordered, confirmed task success."""
from copy import deepcopy
from dataclasses import replace
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from go2_demo.ordered_evaluation import OrderedStandoffEvaluator
from go2_demo import general_episode_run as runner
from test_general_run import run_stubs
from test_ordered_evaluation import sample


POLICY = "ordered_distance_tiers_v2"


def evaluator():
    return OrderedStandoffEvaluator([0., 0.], [10., 0.], scoring_policy=POLICY)


def pose(label, distance=1., **kwargs):
    return sample((0. if label == "A" else 10.) - distance, 0., **kwargs)


def points(result, label):
    return result["distance_scoring"]["checkpoints"][label]


DISTANCE_TIERS = [
    (0., 50), (.1, 50), (.100001, 40), (.2, 40), (.200001, 30),
    (.3, 30), (.300001, 20), (.5, 20), (.500001, 10), (1., 10), (1.000001, 0),
]


@pytest.mark.parametrize("error,expected,side", [
    (error, expected, side) for error, expected in DISTANCE_TIERS for side in (-1, 1)
    if 1. + side * error >= 0.  # Exclude impossible negative Euclidean distances.
])
def test_distance_tiers_are_symmetric_and_include_each_boundary(error, expected, side):
    distance = 1. + side * error
    e = evaluator()
    row = pose("A", distance)
    e.note_stop(row)
    result = e.evaluate(row)
    credit = points(result, "A")
    assert result["scoring_policy"] == POLICY
    assert credit["distance_error_m"] == pytest.approx(error)
    assert e.measure("A", row)["distance_error_m"] == pytest.approx(error)
    assert credit["raw_points"] == credit["points"] == expected
    assert credit["eligible"] is True
    assert result["distance_scoring"]["total_points"] == expected
    assert result["checkpoints"]["A"]["passed"] is (error <= .1)


@pytest.mark.parametrize("distance,heading,expected", [
    (.90, .25, True), (1.10, -.25, True), (.899999, 0., False),
    (1.100001, 0., False), (1., .250001, False),
])
def test_v2_acceptance_uses_center_distance_and_retains_heading_limit(distance, heading, expected):
    e = evaluator()
    row = pose("A", distance, yaw=heading)
    e.note_stop(row)
    result = e.evaluate(row)
    assert result["checkpoints"]["A"]["passed"] is expected
    assert result["distance_tolerance_m"] == .1
    assert result["heading_tolerance_rad"] == .25
    if distance == 1.:
        assert points(result, "A")["points"] == 50  # Heading never reduces distance credit.


def test_a_uses_best_confirmed_stopped_distance_even_after_it_has_passed():
    e = evaluator()
    e.note_stop(pose("A", .9, time=1.))
    e.note_stop(pose("A", 1., time=2.))
    b = pose("B", time=3.)
    e.note_stop(b)
    result = e.evaluate(b)
    assert points(result, "A")["distance_error_m"] == pytest.approx(0.)
    assert points(result, "A")["points"] == points(result, "B")["points"] == 50
    assert result["distance_scoring"]["total_points"] == 100
    assert result["success"] is True


@pytest.mark.parametrize("override", [
    {"stop_confirmed": False}, {"speed_mps": .12}, {"abs_yaw_rate_radps": .25},
])
def test_near_but_unconfirmed_or_moving_has_raw_points_only(override):
    e = evaluator()
    row = pose("A", **override)
    e.note_stop(row)
    result = e.evaluate(row)
    credit = points(result, "A")
    assert credit["raw_points"] == 50
    assert credit["points"] == 0 and credit["eligible"] is False
    assert result["distance_scoring"]["total_points"] == 0
    assert not result["checkpoints"]["A"]["passed"]


@pytest.mark.parametrize("override", [{"stop_confirmed": False}, {"speed_mps": .12}])
@pytest.mark.parametrize("invalid_first", [False, True])
def test_nearer_invalid_a_never_displaces_confirmed_stopped_candidate(override, invalid_first):
    e = evaluator()
    good, bad = pose("A", 1.4), pose("A", 1., **override)
    first, second = (bad, good) if invalid_first else (good, bad)
    e.note_stop({**first, "sim_time_s": 1.})
    e.note_stop({**second, "sim_time_s": 2.})
    b = pose("B", time=3.)
    e.note_stop(b)
    result = e.evaluate(b)
    assert points(result, "A")["distance_error_m"] == pytest.approx(.4)
    assert points(result, "A")["points"] == 20
    assert points(result, "B")["points"] == 50
    assert result["distance_scoring"]["total_points"] == 70
    assert not result["success"]


def test_heading_failure_cannot_pass_a_but_does_not_gate_either_distance_credit():
    e = evaluator()
    e.note_stop(pose("A", yaw=.5))
    b = pose("B", time=2.)
    e.note_stop(b)
    result = e.evaluate(b)
    assert not result["checkpoints"]["A"]["passed"]
    assert result["checkpoints"]["B"]["criteria_pass"]
    assert not result["checkpoints"]["B"]["passed"]
    assert "A_NOT_CONFIRMED_BEFORE_B" in result["checkpoints"]["B"]["failure_reasons"]
    assert points(result, "A")["points"] == points(result, "B")["points"] == 50
    assert result["distance_scoring"]["total_points"] == 100 and not result["success"]


def test_direct_b_earns_partial_credit_without_ordered_success_or_finish():
    e = evaluator()
    b = pose("B")
    e.note_stop(b)
    result = e.evaluate(b)
    assert points(result, "B")["eligible"] is True
    assert points(result, "B")["points"] == result["distance_scoring"]["total_points"] == 50
    assert not result["checkpoints"]["B"]["passed"] and not result["success"]
    assert result["requires_finish"] is True


def test_b_credit_uses_final_stop_instead_of_best_historical_stop():
    e = evaluator()
    e.note_stop(pose("A"))
    e.note_stop(pose("B", time=2.))
    final = pose("B", 1.4, time=3.)
    e.note_stop(final)
    result = e.evaluate(final)
    assert points(result, "A")["points"] == 50
    assert points(result, "B")["distance_error_m"] == pytest.approx(.4)
    assert points(result, "B")["points"] == 20
    assert result["distance_scoring"]["total_points"] == 70 and not result["success"]


def test_b_needs_a_fresh_stop_even_if_final_pose_claims_confirmation():
    e = evaluator()
    e.note_stop(pose("A"))
    e.note_stop(pose("B", time=2.))
    final = pose("B", time=3.)  # No note_stop at this timestamp.
    result = e.evaluate(final)
    assert points(result, "B")["raw_points"] == 50
    assert points(result, "B")["points"] == 0 and points(result, "B")["eligible"] is False
    assert result["distance_scoring"]["total_points"] == 50 and not result["success"]


@pytest.mark.parametrize("override", [{"yaw_rad": math.nan}, {"base_xy_m": [math.inf, 0.]},
                                       {"speed_mps": math.nan}, {"sim_time_s": math.inf}])
def test_invalid_measurements_cannot_produce_points_or_nonfinite_json(override):
    e = evaluator()
    invalid = {**pose("A"), **override}
    e.note_stop(invalid)
    result = e.evaluate(invalid)
    assert result["distance_scoring"]["total_points"] == 0 and not result["success"]
    assert points(result, "A")["distance_error_m"] is None
    assert points(result, "A")["raw_points"] == points(result, "B")["raw_points"] == 0
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("override", [{"fallen": True}, {"collision": True}])
def test_final_fall_or_fatal_collision_clears_historical_and_final_credit(override):
    e = evaluator()
    e.note_stop(pose("A"))
    final = pose("B", time=2., **override)
    e.note_stop(final)
    result = e.evaluate(final)
    assert points(result, "A")["points"] == points(result, "B")["points"] == 0
    assert result["distance_scoring"]["total_points"] == 0 and not result["success"]


def test_penalty_only_collision_keeps_distance_and_ordered_acceptance():
    e = evaluator()
    e.note_stop(pose("A"))
    final = pose("B", time=2., collision=True, collision_penalty_only=True)
    e.note_stop(final)
    result = e.evaluate(final)
    assert result["distance_scoring"]["total_points"] == 100 and result["success"]


@pytest.mark.parametrize("distance,expected", [(.82, True), (1.18, True), (.819, False), (1.181, False)])
def test_legacy_default_retains_original_acceptance(distance, expected):
    e = OrderedStandoffEvaluator([0., 0.], [10., 0.])
    row = pose("A", distance)
    e.note_stop(row)
    result = e.evaluate(row)
    assert result["checkpoints"]["A"]["passed"] is expected
    assert result["distance_tolerance_m"] == .18
    assert "distance_scoring" not in result


@pytest.mark.parametrize("termination,expected_success", [("finish", True), ("request_budget", False)])
def test_runner_uses_total_distance_credit_without_requiring_finish(monkeypatch, tmp_path, termination, expected_success):
    e = evaluator()
    e.note_stop(pose("A"))
    final = pose("B", time=2.)
    e.note_stop(final)
    evaluation = e.evaluate(final)
    result, _, _ = run_stubs(monkeypatch, tmp_path, evaluation=evaluation, termination=termination,
        harness_termination="finish" if termination == "finish" else None, collisions=2)
    assert result["success"] is expected_success
    assert result["goal_points"] == 100
    assert result["collision_penalty"] == 10 and result["score"] == 90


def test_runner_keeps_unordered_b_partial_credit_and_clamps_collision_deduction(monkeypatch, tmp_path):
    e = evaluator()
    final = pose("B", 1.6)
    e.note_stop(final)
    evaluation = e.evaluate(final)
    result, _, _ = run_stubs(monkeypatch, tmp_path, evaluation=evaluation, collisions=3)
    assert not result["success"]
    assert result["goal_points"] == 10
    assert result["collision_penalty"] == 15 and result["score"] == 0


def test_runner_fall_cannot_award_pre_fall_distance_credit(monkeypatch, tmp_path):
    e = evaluator()
    e.note_stop(pose("A"))
    final = pose("B", time=2.)
    e.note_stop(final)
    result, _, _ = run_stubs(monkeypatch, tmp_path, evaluation=e.evaluate(final),
        termination="finish", harness_termination="finish", fallen=True)
    assert not result["success"] and result["goal_points"] == result["score"] == 0
    assert result["distance_scoring"]["total_points"] == 0
    for row in result["distance_scoring"]["checkpoints"].values():
        assert row["raw_points"] == 50 and row["points"] == 0 and not row["eligible"]
    assert "FALLEN" in result["distance_scoring"]["runner_invalidations"]


CONFIG = Path(__file__).resolve().parents[1] / "configs/general_agent/occluded_return.json"


def test_occluded_config_and_saved_protocol_declare_actual_distance_policy(monkeypatch, tmp_path):
    config = runner.load_config(CONFIG)
    assert config["environment"]["scoring_policy"] == POLICY
    monkeypatch.setattr(runner, "load_config", lambda path: deepcopy(config))
    _, _, output = run_stubs(monkeypatch, tmp_path)
    protocol = json.loads((output / "protocol.json").read_text())
    spec = protocol["scoring_policy"]
    assert protocol["environment"]["scoring_policy"] == spec["policy_version"] == POLICY
    assert spec["standoff_m"] == 1. and spec["distance_tolerance_m"] == .1
    assert spec["heading_tolerance_rad"] == .25
    assert spec["bands"] == [{"max_error_m": error, "points": points}
                              for error, points in [(.1, 50), (.2, 40), (.3, 30), (.5, 20), (1., 10)]]
    assert spec["distance_credit_requires_finish"] is False
    assert spec["strict_success_requires_finish"] is True
    assert json.loads((output / "task-config.json").read_text()) == config


def test_backend_public_requirements_follow_v2_policy_without_loading_physics():
    from go2_demo.backend import MujocoGo2Backend
    from go2_demo.scenarios import get_scenario

    backend = object.__new__(MujocoGo2Backend)
    backend.scenario = replace(get_scenario("memory_ab_occluded_v1"), ordered_scoring_policy=POLICY)
    backend.stop_on_first_collision = False
    requirements = backend.public_task_spec
    assert requirements["goal_kind"] == "ordered_standoff"
    assert requirements["standoff_m"] == 1.
    assert requirements["distance_tolerance_m"] == .1
    assert requirements["heading_tolerance_rad"] == .25
    assert requirements["stop_required"] is True
    assert "checkpoints" not in requirements and "target_xy_m" not in requirements


def test_adapter_passes_v2_scene_to_backend_and_keeps_feedback_boolean(monkeypatch, tmp_path):
    from go2_demo import backend, harness, occluded_video

    captured, closed = {}, []

    class Backend:
        def __init__(self, assets, *, seed, scenario, stop_on_first_collision):
            captured.update(scenario=scenario, seed=seed, stop_on_first_collision=stop_on_first_collision)
            self.data = SimpleNamespace(time=0.)
            second = next(obj for obj in scenario.objects if obj.name == "memory_goal_b")
            self.scorer = OrderedStandoffEvaluator(scenario.target.xy, second.position[:2],
                                                   scoring_policy=scenario.ordered_scoring_policy)

        def evaluate(self):
            return self.scorer.evaluate(sample())

        def close(self):
            closed.append("backend")

    class Recording:
        def __init__(self, *args, **kwargs):
            pass

        def finish(self):
            closed.append("recording")

    monkeypatch.setattr(backend, "MujocoGo2Backend", Backend)
    monkeypatch.setattr(harness, "Harness", lambda *args: SimpleNamespace(termination=None))
    monkeypatch.setattr(occluded_video, "OccludedRecording", Recording)
    config = runner.load_config(CONFIG)
    adapter = runner.MujocoTaskAdapter(config, tmp_path, 7, tmp_path, 10., 20.)
    try:
        scene = captured["scenario"]
        assert scene.ordered_scoring_policy == POLICY and scene.distance_tolerance_m == .1
        assert scene.standoff_m == 1. and scene.collision_penalty_points == 5
        assert scene.floor_half_size_m == (12., 9.)
        assert captured["seed"] == 7 and captured["stop_on_first_collision"] is False
        assert adapter.evaluation()["scoring_policy"] == POLICY
        assert adapter.feedback() == {"milestones": [
            {"target_id": "first_object", "passed": False},
            {"target_id": "return_object", "passed": False}], "task_completed": False}
    finally:
        adapter.close()
    assert closed == ["recording", "backend"]


@pytest.mark.parametrize("budget", ["wall", "simulation"])
def test_runner_budget_failure_preserves_confirmed_distance_credit(monkeypatch, tmp_path, budget):
    e = evaluator()
    e.note_stop(pose("A"))
    final = pose("B", time=2.)
    e.note_stop(final)
    result, _, _ = run_stubs(monkeypatch, tmp_path, evaluation=e.evaluate(final), termination="finish",
                             harness_termination="finish", exceeded_budget=budget)
    assert result["termination"] == "budget_exhausted" and result["success"] is False
    assert result["distance_scoring"]["total_points"] == result["goal_points"] == result["score"] == 100


def test_adapter_rejects_v2_for_nonordered_scene_before_creating_backend(monkeypatch, tmp_path):
    from go2_demo import backend

    def unexpected_backend(*args, **kwargs):
        pytest.fail("Invalid scoring/scene combination must fail before allocating a backend")

    monkeypatch.setattr(backend, "MujocoGo2Backend", unexpected_backend)
    config = runner.load_config(CONFIG)
    config["environment"]["scenario"] = "red_marker"
    with pytest.raises(ValueError, match="ordered-standoff"):
        runner.MujocoTaskAdapter(config, tmp_path, 0, tmp_path, 10., 20.)


def test_cleanup_stop_cannot_replace_frozen_episode_score(monkeypatch, tmp_path):
    e = evaluator()
    e.note_stop(pose("A"))
    final = pose("B", time=2.)
    e.note_stop(final)
    evaluation = e.evaluate(final)
    expected = deepcopy(evaluation)
    observed = {}

    class CleanupObservingLog(runner.RunLog):
        @property
        def adapter(self):
            return self._adapter

        @adapter.setter
        def adapter(self, value):
            self._adapter = value
            if value is not None:
                original_stop = value.backend.stop

                def stop_and_change_final_snapshot():
                    original_stop()
                    evaluation["success"] = False
                    evaluation["distance_scoring"]["total_points"] = 0
                    for row in evaluation["distance_scoring"]["checkpoints"].values():
                        row.update(points=0, eligible=False)
                    observed["post_cleanup_evaluation"] = value.evaluation()

                value.backend.stop = stop_and_change_final_snapshot

    monkeypatch.setattr(runner, "RunLog", CleanupObservingLog)
    result, calls, output = run_stubs(monkeypatch, tmp_path, evaluation=evaluation)
    assert "final_stop" in calls
    assert observed["post_cleanup_evaluation"]["distance_scoring"]["total_points"] == 0
    assert result["termination"] == "request_budget" and result["success"] is False
    assert result["goal_points"] == result["score"] == 100
    assert result["distance_scoring"] == expected["distance_scoring"]
    assert json.loads((output / "evaluation.evaluator-only.json").read_text()) == expected
