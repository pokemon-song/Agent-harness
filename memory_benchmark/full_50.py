"""Enumerate or launch one of 50 paired MuJoCo experiment instances."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from go2_demo.scenarios import get_scenario

def instances():
    result = []
    for n in range(1, 51):
        scene = get_scenario(f"memory_random_{n:02d}")
        result.append({"id": f"F{n:02d}", "scenario": scene.task_id,
                       "description": scene.title, "seed": n, "floor": scene.floor_variant})
    return result


def configuration(case):
    scene = get_scenario(case["scenario"])
    if scene.goal_kind == "ordered_standoff":
        return {"task": {"id": case["scenario"], "instruction": scene.instruction,
                         "targets": [{"target_id": "first_object", "description": "蓝色水瓶 A"},
                                     {"target_id": "return_object", "description": "绿色急救箱 B"}],
                         "requirements": "依次在距目标中心 0.82–1.18 米、朝向误差不超过 0.25 rad 时停稳。先 A 后 B，B 最后须调用 finish。碰撞扣分后继续，跌倒终止。"},
                "environment": {"scenario": case["scenario"], "floor_size_m": [24, 18],
                                "checkpoint_target_ids": {"A": "first_object", "B": "return_object"}}}
    if not scene.supported or scene.goal_kind != "standoff":
        raise ValueError("Expected a supported single-target standoff scene")
    return {"task": {"id": case["scenario"], "instruction": scene.instruction,
                     "targets": [{"target_id": "target", "description": case["description"]}],
                     "requirements": "机身距目标中心约 1 米，容差 0.18 米，朝向误差不超过 0.25 rad，并停稳。追踪点在表面而非中心；碰撞记录并扣分后继续，跌倒终止。"},
            "environment": {"scenario": case["scenario"], "floor_size_m": [24, 18]}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="List all instances without simulator or API")
    parser.add_argument("--case", choices=[x["id"] for x in instances()])
    parser.add_argument("--mode", choices=["empty", "query"])
    parser.add_argument("--output", type=Path, help="New episode output directory")
    parser.add_argument("--assets-dir", type=Path, default=ROOT / "assets")
    parser.add_argument("--api-key-file", type=Path)
    parser.add_argument("--provider", choices=["deepseek", "compatible"], default="deepseek")
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--max-requests", type=int, default=128)
    parser.add_argument("--max-reader-requests", type=int, default=16)
    args = parser.parse_args()
    if args.list:
        print(json.dumps(instances(), ensure_ascii=False, indent=2))
        return 0
    if not args.case or not args.mode or args.output is None:
        parser.error("Specify --list, or --case, --mode and --output")
    case = next(row for row in instances() if row["id"] == args.case)
    output = args.output.resolve()
    if output.exists():
        parser.error("Output directory already exists")
    config = configuration(case)
    with tempfile.TemporaryDirectory(prefix="memory-benchmark-") as temp:
        path = Path(temp) / "task.json"
        path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        command = [sys.executable, "-m", "go2_demo.general_episode_run", "--task-config", str(path),
                   "--mode", args.mode, "--subgoal-updates", "measured", "--provider", args.provider,
                   "--model", args.model, "--assets-dir", str(args.assets_dir.resolve()), "--seed", str(case["seed"]),
                   "--output", str(output), "--max-requests", str(args.max_requests), "--max-reader-requests", str(args.max_reader_requests)]
        if args.api_key_file:
            command.extend(["--api-key-file", str(args.api_key_file.resolve())])
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        print(f"Running {case['id']} {case['scenario']} seed={case['seed']} mode={args.mode}", flush=True)
        return subprocess.run(command, cwd=ROOT, env=env, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
