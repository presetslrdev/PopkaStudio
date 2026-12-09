import json
import os
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import agent_status  # noqa: E402


class TestAgentStatus(unittest.TestCase):
    def test_probe_antigravity_search_think_done_sleep(self):
        with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, "build")) as tmp:
            log_dir = os.path.join(tmp, "conv-1", ".system_generated", "logs")
            os.makedirs(log_dir, exist_ok=True)
            log_path = os.path.join(log_dir, "transcript.jsonl")
            now = 1800000000.0

            with open(log_path, "w", encoding="utf-8") as f:
                f.write(json.dumps({"type": "PLANNER_RESPONSE", "status": "RUNNING", "tool_calls": [{"name": "read_file"}]}) + "\n")
            os.utime(log_path, (now - 2, now - 2))
            self.assertEqual(agent_status.probe_antigravity(tmp, now=now)["mood"], "search")

            with open(log_path, "w", encoding="utf-8") as f:
                f.write(json.dumps({"type": "PLANNER_RESPONSE", "status": "DONE", "tool_calls": []}) + "\n")
            os.utime(log_path, (now - 5, now - 5))
            self.assertEqual(agent_status.probe_antigravity(tmp, now=now)["mood"], "done")

            os.utime(log_path, (now - 600, now - 600))
            self.assertEqual(agent_status.probe_antigravity(tmp, now=now)["mood"], "sleep")

    def test_probe_codex_thinking_done_error(self):
        with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, "build")) as tmp:
            sess_dir = os.path.join(tmp, "sessions", "2026", "12", "09")
            os.makedirs(sess_dir, exist_ok=True)
            roll = os.path.join(sess_dir, "rollout-2026-12-09.jsonl")
            now = 1800000000.0

            with open(roll, "w", encoding="utf-8") as f:
                f.write(json.dumps({"type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "Reasoning"}}}) + "\n")
            os.utime(roll, (now - 3, now - 3))
            self.assertEqual(agent_status.probe_codex(tmp, now=now)["mood"], "think")

            with open(roll, "w", encoding="utf-8") as f:
                f.write(json.dumps({"type": "event_msg", "payload": {"type": "task_complete"}}) + "\n")
            os.utime(roll, (now - 4, now - 4))
            self.assertEqual(agent_status.probe_codex(tmp, now=now)["mood"], "done")

            with open(roll, "w", encoding="utf-8") as f:
                f.write(json.dumps({"type": "event_msg", "payload": {"type": "turn_aborted"}}) + "\n")
            os.utime(roll, (now - 5, now - 5))
            self.assertEqual(agent_status.probe_codex(tmp, now=now)["mood"], "error")

    def test_combine_states_prefers_active_over_idle(self):
        ag = {"mood": "idle", "detail": "idle", "mtime": 100.0}
        cx = {"mood": "think", "detail": "thinking", "mtime": 95.0}
        res = agent_status.combine_states(ag, cx, source="both")
        self.assertEqual(res["mood"], "think")
        self.assertEqual(res["active"], "codex")


if __name__ == "__main__":
    unittest.main()
