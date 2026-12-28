import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class ArchiveTimerTests(unittest.TestCase):
    def test_sync_runs_after_archive_failure_and_errors_propagate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = Path("scripts/archive-vault.sh")
            (root / "scripts").mkdir()
            shutil.copy(Path(__file__).resolve().parents[1] / script, root / script)
            vault = root / "vault"
            vault.write_text('#!/bin/sh\necho "$1"\n[ "$1" != "$FAIL" ]\n')
            vault.chmod(0o700)
            for failure in ("archive", "sync", ""):
                with self.subTest(failure=failure):
                    run = subprocess.run(
                        ["sh", str(root / script)], env={"FAIL": failure},
                        capture_output=True, text=True,
                    )
                    self.assertEqual(run.stdout.splitlines(), ["index", "archive", "sync"])
                    self.assertEqual(run.returncode, int(bool(failure)), run.stderr)
