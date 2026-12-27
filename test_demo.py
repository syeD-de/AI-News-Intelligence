"""Regression tests for the interactive Docker workflow and its Windows worker."""
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException

import demo


class DemoTests(unittest.TestCase):
    def test_live_graph(self):
        graph = json.loads((demo.ROOT / "workflows/live.json").read_text(encoding="utf-8-sig"))
        nodes = {n["name"]: n for n in graph["nodes"]}
        current, = [n for n in nodes.values() if n["type"].endswith(".manualTrigger")]
        self.assertFalse(graph["active"])
        for stage in demo.stages:
            edge, = graph["connections"][current["name"]]["main"][0]
            current = nodes[edge["node"]]
            params = current["parameters"]
            self.assertEqual(params["method"], "POST")
            self.assertEqual(params["url"], "http://host.docker.internal:8012/" + stage)
        self.assertNotIn(current["name"], graph["connections"])

    def test_reject_out_of_order(self):
        session = demo.Presentation()
        with self.assertRaises(HTTPException):
            session.run("deliver", "missing")
        self.assertIsNone(session.output)

    def test_reject_unrelated_run(self):
        session = demo.Presentation()
        session.job = {"record": {"run_id": "valid"}}
        session.step = 1
        session.last = demo.time.monotonic()
        with self.assertRaises(HTTPException):
            session.run("summarize", "different")
        self.assertEqual(session.step, 1)

    @patch.object(demo, "log")
    @patch.object(demo.drive, "deliver", return_value={"global.docx": "abc", "local.docx": "xyz"})
    def test_results_do_not_upload_twice(self, upload, log):
        session = demo.Presentation()
        session.job = {"record": {"run_id": "one", "status": "partial", "reports": [
            {"path": "global.docx", "stories": 4}, {"path": "local.docx", "stories": 2}
        ]}, "notes": ["One source unavailable"]}
        session.step = 3
        session.last = demo.time.monotonic()
        self.assertEqual(session.run("deliver", "one")["verified_files"], 2)
        result = session.run("results", "one")
        self.assertEqual(result["stories"], 6)
        self.assertEqual(result["delivery"], "verified")
        self.assertEqual(result["coverage"], "partial")
        self.assertEqual(result, session.run("results", "one"))
        upload.assert_called_once()
        self.assertEqual(session.step, 0)

class DeviceTests(unittest.TestCase):
    @patch.dict("os.environ", {"PHI3_DEVICE": ""})
    @patch("run_daily.subprocess.run")
    def test_device_order(self, probe):
        from run_daily import choose_device
        for number in (0, 1):
            probe.return_value.stdout = (f"Vulkan{1-number}: Intel Graphics\n"
                                         f"Vulkan{number}: NVIDIA GeForce RTX 5070")
            self.assertEqual(choose_device(demo.ROOT / "server"), f"Vulkan{number}")

    @patch.dict("os.environ", {"PHI3_DEVICE": "Vulkan3"})
    def test_override(self):
        from run_daily import choose_device
        self.assertEqual(choose_device(demo.ROOT / "server"), "Vulkan3")
