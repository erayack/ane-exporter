import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ArchiveTests(unittest.TestCase):
    def test_archive_is_private_until_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / "monitoring", root / "monitoring")
            subprocess.run([sys.executable, "monitoring/dashboards.py"], cwd=root, check=True)
            served = root / ".build/dashboards"
            before = {p.name: p.read_bytes() for p in served.iterdir()}
            engines = ["direct", "coreml", "gpu", "cpu"]
            run = dict(status="complete", shape="chain", engines=engines, rounds=1,
                       device={"name": "Private Mac"}, id="private-id", seconds=1,
                       started=100, ended=104, trace=[], results=[
                           dict(engine=k, error=0, tflopsPerSecond=[1], tflops=1, p50=1,
                                count=1, measuredEnd=101+i, elapsed=1,
                                power=dict(ane=1, cpu=1, gpu=1, dram=1, commands=1, window=1))
                           for i, k in enumerate(engines)])
            (root / "run.json").write_text(json.dumps(run))
            subprocess.run([sys.executable, "monitoring/post.py", "run.json"],
                           cwd=root, check=True, stdout=subprocess.DEVNULL)
            self.assertEqual(before, {p.name: p.read_bytes() for p in served.iterdir()})
            staged = root / ".build/staged/results.json"
            self.assertEqual(staged.stat().st_mode & 0o777, 0o600)
            self.assertIn("private-id", json.loads(staged.read_text())["description"])
