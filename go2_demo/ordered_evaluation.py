"""Privileged ordered-checkpoint scoring. Never part of planner observations.

An accepted request is not evidence. Only measured, confirmed stopped snapshots
can latch A. B must be reached after A and remain valid at the final snapshot;
the episode runner additionally requires finish, budgets and final-stop success.
"""

from copy import deepcopy
import math


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


LEGACY_SCORING_POLICY = "ordered_standoff_v1"
DISTANCE_TIERED_POLICY = "ordered_distance_tiers_v2"
DISTANCE_TIERS = ((.10, 50), (.20, 40), (.30, 30), (.50, 20), (1., 10))


def ordered_scoring_spec(policy=LEGACY_SCORING_POLICY):
    """Declared rules only; no hidden positions, measurements or next actions."""
    if policy not in (LEGACY_SCORING_POLICY, DISTANCE_TIERED_POLICY):
        raise ValueError("Unknown ordered scoring policy")
    spec = {"policy_version": policy, "standoff_m": 1.,
            "distance_tolerance_m": .10 if policy == DISTANCE_TIERED_POLICY else .18,
            "heading_tolerance_rad": .25}
    if policy == DISTANCE_TIERED_POLICY:
        spec.update(error_reference="abs(distance_to_target_center_m - standoff_m)",
                    points_per_checkpoint=50, max_points=100,
                    bands=[{"max_error_m": error, "points": points} for error, points in DISTANCE_TIERS],
                    beyond_last_band_points=0, independent_checkpoint_credit=True,
                    a_snapshot="best_confirmed_stop", b_snapshot="final_confirmed_stop",
                    distance_credit_requires_heading=False, distance_credit_requires_finish=False,
                    distance_credit_requires_confirmed_stop=True,
                    strict_success_requires_heading=True, strict_success_requires_order=True,
                    strict_success_requires_finish=True)
    return spec


def distance_tier_points(error_m):
    if not _finite(error_m) or error_m < 0:
        return 0
    return next((points for maximum, points in DISTANCE_TIERS if error_m <= maximum + 1e-12), 0)


def _distance_score(row, *, snapshot, globally_safe):
    """Distance progress is separate from heading/order/finish task acceptance."""
    error = row.get("distance_error_m")
    reasons = []
    if not _finite(error) or error < 0:
        reasons.append("INVALID_MEASUREMENT")
    if not row.get("stop_confirmed"):
        reasons.append("STOP_NOT_CONFIRMED")
    if not row.get("stopped"):
        reasons.append("NOT_STOPPED")
    if "COLLISION" in row.get("failure_reasons", []):
        reasons.append("COLLISION")
    if row.get("fallen") or not globally_safe:
        reasons.append("GLOBAL_SAFETY_FAILURE")
    raw = distance_tier_points(error)
    return {"snapshot": snapshot, "distance_to_target_center_m": row.get("distance_to_target_center_m"),
            "distance_error_m": error, "base_xy_m": deepcopy(row.get("base_xy_m")),
            "sim_time_s": row.get("sim_time_s"), "stop_index": row.get("stop_index"),
            "raw_points": raw, "points": raw if not reasons else 0,
            "eligible": not reasons, "ineligibility_reasons": reasons}


class OrderedStandoffEvaluator:
    def __init__(self, target_a, target_b, *, scoring_policy=LEGACY_SCORING_POLICY):
        self.scoring_spec = ordered_scoring_spec(scoring_policy)
        self.scoring_policy = scoring_policy
        self.targets = {"A": tuple(target_a), "B": tuple(target_b)}
        self.a_witness = None
        self.best_a_attempt = None
        self.best_a_distance_attempt = None
        self.last_stop = None
        self.stop_index = 0
        self.premature_b_stops = 0

    def measure(self, label, sample):
        values = [*sample["base_xy_m"], sample["yaw_rad"], sample["speed_mps"],
                  sample["abs_yaw_rate_radps"], sample["sim_time_s"]]
        valid = all(_finite(x) for x in values)
        distance = heading = None
        if valid:
            dx = self.targets[label][0] - sample["base_xy_m"][0]
            dy = self.targets[label][1] - sample["base_xy_m"][1]
            distance = math.hypot(dx, dy)
            difference = math.atan2(dy, dx) - sample["yaw_rad"]
            heading = abs(math.atan2(math.sin(difference), math.cos(difference)))
        reasons = []
        if not valid:
            reasons.append("INVALID_MEASUREMENT")
        else:
            if abs(distance - self.scoring_spec["standoff_m"]) > self.scoring_spec["distance_tolerance_m"] + 1e-12:
                reasons.append("DISTANCE_OUT_OF_RANGE")
            if heading > .25 + 1e-12:
                reasons.append("HEADING_OUT_OF_RANGE")
            if sample["speed_mps"] >= .12 or sample["abs_yaw_rate_radps"] >= .25:
                reasons.append("NOT_STOPPED")
        if not sample.get("stop_confirmed", False):
            reasons.append("STOP_NOT_CONFIRMED")
        if sample["collision"] and not sample.get("collision_penalty_only", False):
            reasons.append("COLLISION")
        if sample["fallen"]:
            reasons.append("FALLEN")
        return {"label": label, "target_xy_m": list(self.targets[label]),
                "base_xy_m": list(sample["base_xy_m"]) if valid else None,
                "distance_to_target_center_m": distance, "heading_error_rad": heading,
                "distance_error_m": abs(distance - self.scoring_spec["standoff_m"]) if distance is not None else None,
                "speed_mps": sample["speed_mps"] if valid else None,
                "abs_yaw_rate_radps": sample["abs_yaw_rate_radps"] if valid else None,
                "sim_time_s": sample["sim_time_s"] if valid else None,
                "stop_confirmed": bool(sample.get("stop_confirmed", False)),
                "stopped": bool(valid and sample["speed_mps"] < .12 and sample["abs_yaw_rate_radps"] < .25),
                "collision": bool(sample["collision"]), "fallen": bool(sample["fallen"]),
                "criteria_pass": not reasons, "failure_reasons": reasons,
                "source": "privileged_simulator_evaluator"}

    def note_stop(self, sample):
        """Called by the backend after its bounded settling, never by a model."""
        self.stop_index += 1
        self.last_stop = deepcopy(sample)
        a = self.measure("A", sample)
        a["stop_index"] = self.stop_index
        if self.scoring_policy == DISTANCE_TIERED_POLICY:
            score = _distance_score(a, snapshot="best_confirmed_stop", globally_safe=True)
            previous = self.best_a_distance_attempt
            if score["eligible"] and (previous is None or a["distance_error_m"] < previous["distance_error_m"]):
                self.best_a_distance_attempt = deepcopy(a)
        if self.a_witness is None:
            candidate = (abs(a["distance_to_target_center_m"] - 1.), a["heading_error_rad"]) if a["distance_to_target_center_m"] is not None else (math.inf, math.inf)
            previous = self.best_a_attempt
            old = ((abs(previous["distance_to_target_center_m"] - 1.), previous["heading_error_rad"])
                   if previous and previous["distance_to_target_center_m"] is not None else (math.inf, math.inf))
            if previous is None or candidate < old:
                self.best_a_attempt = deepcopy(a)
            if a["criteria_pass"]:
                self.a_witness = deepcopy(a)
            elif self.measure("B", sample)["criteria_pass"]:
                self.premature_b_stops += 1

    def evaluate(self, sample):
        # A historical confirmed stop may establish A; a fresh final confirmed
        # stop at B is still required. Merely visiting B earlier never suffices.
        fresh_stop = (self.last_stop is not None and self.last_stop.get("stop_confirmed")
                      and self.last_stop["sim_time_s"] == sample["sim_time_s"]
                      and self.last_stop["base_xy_m"] == sample["base_xy_m"]
                      and self.last_stop["yaw_rad"] == sample["yaw_rad"])
        current = {**sample, "stop_confirmed": bool(fresh_stop and sample.get("stop_confirmed"))}
        b = self.measure("B", current)
        eligible = bool(self.a_witness is not None and self.stop_index > self.a_witness["stop_index"]
                        and sample["sim_time_s"] > self.a_witness["sim_time_s"])
        if not eligible:
            b["failure_reasons"].append("A_NOT_CONFIRMED_BEFORE_B")
        safe = not sample["fallen"] and (not sample["collision"] or sample.get("collision_penalty_only", False))
        a = deepcopy(self.a_witness or self.best_a_attempt or self.measure("A", current))
        a.update(achieved_at_checkpoint=self.a_witness is not None,
                 passed=bool(self.a_witness is not None and safe))
        if not safe and "GLOBAL_SAFETY_FAILURE" not in a["failure_reasons"]:
            a["failure_reasons"].append("GLOBAL_SAFETY_FAILURE")
        b.update(eligible=eligible, passed=bool(b["criteria_pass"] and eligible and safe))
        result = {"success": bool(a["passed"] and b["passed"] and safe),
                "goal_kind": "ordered_standoff", "checkpoints": {"A": a, "B": b},
                "checkpoint_order": ["A", "B"], "order_satisfied": eligible,
                "premature_b_stops_ignored": self.premature_b_stops,
                "requires_finish": True, "finish_enforced_by": "episode_runner",
                "scoring_policy": self.scoring_policy,
                "standoff_m": self.scoring_spec["standoff_m"],
                "distance_tolerance_m": self.scoring_spec["distance_tolerance_m"], "heading_tolerance_rad": .25,
                "collision": bool(sample["collision"]), "fallen": bool(sample["fallen"]),
                "stopped": b["stopped"], "source": "privileged_simulator_evaluator"}
        if self.scoring_policy == DISTANCE_TIERED_POLICY:
            score_a = _distance_score(self.best_a_distance_attempt or self.measure("A", current),
                                      snapshot="best_confirmed_stop", globally_safe=safe)
            score_b = _distance_score({**b, "stop_index": self.stop_index if fresh_stop else None},
                                      snapshot="final_confirmed_stop", globally_safe=safe)
            result["distance_scoring"] = {**deepcopy(self.scoring_spec),
                                          "checkpoints": {"A": score_a, "B": score_b},
                                          "total_points": score_a["points"] + score_b["points"]}
        return result
