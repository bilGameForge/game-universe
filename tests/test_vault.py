import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

from src.vault import archive, database, graph, index, jobs, rows, search, sync, valid


class Vault(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / "vault"
        db = database(self.home, True)
        self.db = db.__enter__()
        self.addCleanup(db.__exit__, None, None, None)
        self.file = self.base / "knight.glb"
        self.data = b"glTF\x02\0\0\0\x14\0\0\0abcdefgh"
        self.file.write_bytes(self.data)
        self.job = {
            "provider": "meshy",
            "id": "demo",
            "kind": "rig",
            "prompt": "hero https://secret/private",
            "files": [dict(role="model", ext="glb", url="https://secret/download")],
        }
        self.download = Mock(side_effect=lambda url, out: out.write(self.data))

    def sync(self, **opts):
        return sync(self.db, self.home, [self.job], self.download, **opts)

    def test_index_reuse_and_archive(self):
        other = self.base / "other.glb"
        other.write_bytes(self.data)
        for n in (0, 2):
            result = index(self.db, [self.file, other], self.fail)
            self.assertEqual(result["unchanged"], n)
        self.assertEqual(len(rows(self.db)), 1)
        self.assertEqual(len(search(rows(self.db), "warrior")), 1)
        self.assertTrue(archive(self.db, self.home, rows(self.db)[0]))
        self.assertFalse(archive(self.db, self.home, rows(self.db)[0]))
        self.file.unlink()
        other.unlink()
        self.assertEqual(len(rows(self.db)[0]["paths"]), 1)
        self.assertNotIn(str(self.base), json.dumps(graph(rows(self.db))))

    def test_remote_dedup_repair_and_privacy(self):
        self.assertEqual(self.sync(dry=True)["deferred"], 1)
        self.download.assert_not_called()
        self.assertEqual(self.sync()["downloaded"], 1)
        self.assertEqual(self.sync()["skipped"], 1)
        self.download.assert_called_once()
        self.assertEqual(jobs(self.db)[0]["local"], 1)
        self.assertNotIn("secret", json.dumps([rows(self.db), jobs(self.db)]))
        Path(rows(self.db)[0]["paths"][0]).unlink()
        self.assertEqual(self.sync()["downloaded"], 1)

    def test_same_remote_identity_and_distinct_variants(self):
        (self.base / "knight.meshy.json").write_text(
            '{"taskId":"demo","status":"SUCCEEDED"}'
        )
        index(self.db, [self.file], self.fail)
        self.assertEqual(self.sync()["skipped"], 1)
        self.job["files"][0]["role"] = "animated"
        self.assertEqual(self.sync()["downloaded"], 1)
        self.assertEqual(len(rows(self.db)[0]["paths"]), 1)
        self.assertEqual(len(rows(self.db)[0]["sources"]), 2)

    def test_hash_match_and_integrity(self):
        index(self.db, [self.file], self.fail)
        self.job["files"][0]["sha256"] = sha256(self.data).hexdigest()
        self.assertEqual(self.sync()["skipped"], 1)
        self.download.assert_not_called()
        self.file.write_bytes(b"corrupt")
        self.assertFalse(
            valid(self.db.execute("SELECT * FROM locations").fetchone(), True)
        )
        self.assertEqual(self.sync()["downloaded"], 1)

    def test_failed_transfer_and_bounds(self):
        self.download.side_effect = lambda url, out: out.write(b"not a glb")
        self.assertEqual(self.sync(limit=0)["deferred"], 1)
        self.assertEqual(self.sync()["failed"], 1)
        self.assertEqual(rows(self.db), [])
        self.assertFalse(list(self.home.glob(".partial-*")))
        self.job["files"][0]["ext"] = "../../bad"
        with self.assertRaises(ValueError):
            self.sync()


class StudioInbox(unittest.TestCase):
    def test_private_zip_and_repeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "vault"
            folder = home / "studio" / "tripo"
            home.mkdir(mode=0o700)
            folder.mkdir(parents=True)
            (folder / "hero.zip").write_bytes(b"mock zip")
            (folder / "ignore.txt").write_text("ignored")
            with database(home, True) as db:
                self.assertEqual(index(db, [folder], self.fail)["files"], 1)
                self.assertEqual(index(db, [folder], self.fail)["unchanged"], 1)
                (model,) = rows(db)
                self.assertIn("tripo", model["tags"])
                self.assertEqual(model["sources"], [])

    def test_preflight_candidates(self):
        from src.vault import preflight

        model = dict(
            name="black knight",
            tags=[],
            sha256="a" * 64,
            sources=[
                dict(
                    provider="meshy",
                    id="previous",
                    image_sha256="b" * 64,
                    prompt="Silver shield",
                )
            ],
        )
        for hint in [
            dict(prompt="silver shield"),
            dict(name="warrior.png"),
            dict(task_id="previous"),
            dict(image_sha256="b" * 64),
        ]:
            self.assertEqual(
                preflight([model], dict(provider="meshy", **hint)),
                dict(matches=["a" * 16], total=1),
            )
        self.assertEqual(
            preflight([model], dict(provider="tripo", task_id="previous"))["matches"],
            [],
        )
        with self.assertRaises(ValueError):
            preflight([model], dict(provider="meshy"))
