import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class StackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copy(ROOT / "stack.sh", self.root)
        shutil.copytree(ROOT / "monitoring", self.root / "monitoring")
        self.build = self.root / ".build"
        self.build.mkdir()
        self.password = self.build / "admin-password"
        self.log = self.root / "calls"
        for name in ("make", "docker", "tmux", "sleep", "curl"):
            stub = self.root / name
            stub.write_text("""#!/bin/sh
echo "${0##*/} $*" >> calls
case "$*" in
    *:8377/metrics) echo 'ane_lab_running 0';;
    *:9811/metrics) echo 'ane_exporter_sample_success 1';;
esac
""")
            stub.chmod(0o700)

    def up(self, *args, success=True):
        self.log.write_text("")
        result = subprocess.run(["/bin/bash", "stack.sh", "up", *args], cwd=self.root,
                                env=dict(os.environ, PATH=f"{self.root}:/usr/bin:/bin"),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return self.log.read_text()

    def test_lab_requires_opt_in_on_every_start(self):
        target = self.build / "targets/lab.json"
        calls = self.up("--with-lab")
        self.assertIn(":8377/metrics", calls)
        self.assertEqual(json.loads(target.read_text()), [{"targets": ["host.docker.internal:8377"]}])
        calls = self.up()
        self.assertNotIn("8377", calls)
        self.assertEqual(json.loads(target.read_text()), [])

    def test_probes_ignore_proxy_and_curl_config(self):
        calls = self.up("--with-lab")
        probes = [line for line in calls.splitlines() if line.startswith("curl ")]
        self.assertEqual(len(probes), 3)
        for probe in probes:
            self.assertTrue(probe.startswith("curl -q --noproxy * "), probe)

    def test_private_password_is_reused(self):
        self.up()
        self.assertEqual(self.password.stat().st_mode & 0o777, 0o600)
        original = self.password.read_bytes()
        self.assertTrue(original.strip())
        self.up()
        self.assertTrue(self.password.read_bytes() == original)

    def test_unsafe_password_files_block_startup(self):
        self.password.touch(mode=0o600)
        self.assertNotIn("docker", self.up(success=False))
        self.password.write_text("test")
        self.password.chmod(0o644)
        self.assertNotIn("docker", self.up(success=False))
        self.password.unlink()
        other = self.root / "other"
        self.password.symlink_to(other)
        self.assertNotIn("docker", self.up(success=False))
        self.assertFalse(other.exists())
        other.write_text("test")
        other.chmod(0o600)
        self.assertNotIn("docker", self.up(success=False))
