"""Fifty deterministic EpisodeMemory contract cases, without model or API."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from go2_demo.general_memory import EpisodeMemory, InvalidMemorySelection

FIELDS = {"observation": {"target_ids", "grounded_targets"},
          "action": {"target_id", "requested_tool", "feedback"}}
KINDS = ("target_filter", "missing_target", "type_filter", "intersection", "empty_scope",
         "latest_scripted", "cache_repeat", "cache_matching_change", "cache_unrelated_change", "invalid_selection")


def all_ids(question, candidates):
    return {"event_ids": [row["event_id"] for row in candidates]}


def run_case(index):
    variant = (index - 1) // 10
    kind = KINDS[(index - 1) % 10]
    target, other = f"target-{variant}", f"other-{variant}"
    store = EpisodeMemory(public_fields=FIELDS)
    store.append("observation", 0, "f0", {"target_ids": [target], "grounded_targets": [{"target_id": target, "valid": True}]})
    store.append("observation", 1, "f1", {"target_ids": [other]})
    store.append("action", 2, "f2", {"target_id": target, "requested_tool": "follow_waypoints", "feedback": {"status": "replan"}})
    store.append("observation", 3, "f3", {"target_ids": [target], "grounded_targets": [{"target_id": target, "valid": False}]})
    scope = {"target_ids": [target]}
    expected = None
    if kind == "target_filter":
        expected = ["E000001", "E000003", "E000004"]
    elif kind == "missing_target":
        scope, expected = {"target_ids": ["absent"]}, []
    elif kind == "type_filter":
        scope, expected = {"event_types": ["action"]}, ["E000003"]
    elif kind == "intersection":
        scope, expected = {"event_types": ["observation"], "target_ids": [target]}, ["E000001", "E000004"]
    elif kind == "empty_scope":
        scope, expected = {"target_ids": []}, []
    elif kind == "latest_scripted":
        scope, expected = {"event_types": ["observation"], "target_ids": [target]}, ["E000004"]
    if expected is not None:
        selector = (lambda q, c: all_ids(q, c[-1:])) if kind == "latest_scripted" else all_ids
        result = store.query("Find public evidence", selector, **scope)
        actual = result["card"]["event_ids"] if result["card"] else []
        passed = actual == expected and (bool(result["reader_called"]) == bool(result["candidate_count"]))
        detail = {"expected_ids": expected, "actual_ids": actual, "candidate_count": result["candidate_count"], "reader_called": result["reader_called"]}
    elif kind == "invalid_selection":
        try:
            store.query("invalid?", lambda q, c: {"event_ids": ["E999999"]}, **scope)
        except InvalidMemorySelection:
            retry = store.query("invalid?", all_ids, **scope)
            passed = retry["reader_called"] and not retry["cache_hit"]
        else:
            passed = False
        detail = {"expected": "reject unknown ID and do not cache failure"}
    else:
        first = store.query("cached?", all_ids, **scope)
        if kind == "cache_matching_change":
            store.append("observation", 4, "f4", {"target_ids": [target]})
        elif kind == "cache_unrelated_change":
            store.append("observation", 4, "f4", {"target_ids": [other]})
        second = store.query("cached?", all_ids, **scope)
        should_hit = kind != "cache_matching_change"
        passed = second["cache_hit"] == should_hit and second["reader_called"] != should_hit
        if not should_hit:
            passed = passed and first["evidence_version"] != second["evidence_version"]
        detail = {"expected_cache_hit": should_hit, "cache_hit": second["cache_hit"], "reader_called": second["reader_called"]}
    return {"id": f"L{index:02d}", "category": kind, "variant": variant, "passed": bool(passed), **detail}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, help="New report file; existing files are not overwritten")
    args = parser.parse_args()
    rows = [run_case(i) for i in range(1, 51)]
    report = {"mode": "synthetic_scripted_no_api", "total": len(rows), "passed": sum(r["passed"] for r in rows), "results": rows}
    for row in rows:
        print(f"{row['id']} {'PASS' if row['passed'] else 'FAIL'} {row['category']} variant={row['variant']}")
    print(f"Passed {report['passed']}/{report['total']}; scripted selector, no model/API.")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    return int(report["passed"] != report["total"])


if __name__ == "__main__":
    raise SystemExit(main())
