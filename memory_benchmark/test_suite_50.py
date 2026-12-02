"""Offline checks for experiment catalog, task configs and runner wiring."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from full_50 import configuration, instances, main
from offline_50 import run_case


class SuiteChecks(unittest.TestCase):
    def test_offline_cases(self):
        rows = [run_case(n) for n in range(1, 51)]
        self.assertEqual(len({row["id"] for row in rows}), 50)
        self.assertTrue(all(row["passed"] for row in rows), rows)

    def test_catalog_and_configs(self):
        cases = instances()
        self.assertEqual(len(cases), 50)
        self.assertEqual(len({row["id"] for row in cases}), 50)
        self.assertEqual(len({row["scenario"] for row in cases}), 10)
        for case in cases:
            config = configuration(case)
            self.assertEqual(config["environment"]["scenario"], case["scenario"])
            self.assertEqual(set(config), {"task", "environment"})
            self.assertEqual(set(config["task"]), {"id", "instruction", "targets", "requirements"})
            self.assertTrue(config["task"]["targets"])
            if case["scenario"] == "memory_ab_occluded_v1":
                self.assertEqual(set(config["environment"]["checkpoint_target_ids"]), {"A", "B"})

    def test_runner_passes_case_seed_and_config_to_real_entrypoint(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "episode"
            def invoke(command, **kwargs):
                self.assertEqual(command[1:3], ["-m", "go2_demo.general_episode_run"])
                self.assertEqual(command[command.index("--seed") + 1], "2")
                self.assertEqual(command[command.index("--mode") + 1], "query")
                path = Path(command[command.index("--task-config") + 1])
                config = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(config["environment"]["scenario"], "memory_ab_occluded_v1")
                self.assertEqual(kwargs["env"]["PYTHONUTF8"], "1")
                return type("Result", (), {"returncode": 0})()
            with patch.object(sys, "argv", ["full_50.py", "--case", "F48", "--mode", "query", "--output", str(output)]), \
                 patch("full_50.subprocess.run", side_effect=invoke):
                self.assertEqual(main(), 0)


if __name__ == "__main__":
    unittest.main()
