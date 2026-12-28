import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from src.local_models import scan


class LocalModels(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.warnings = []

    def put(self, relpath, value):
        p = self.root / relpath
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())
        return p

    def collect(self, *paths, cache=None):
        return list(scan(paths or [self.root], cache or {}, self.warnings.append))

    def test_cache_and_changed_metadata(self):
        model = self.put("cat.glb", b"content")
        (first,) = self.collect(self.root, model)
        self.assertEqual(first["sha256"], sha256(b"content").hexdigest())
        self.put(
            "cat.meshy.json",
            dict(taskType="image-to-3d", jobId="xyz", consumedCredits=7),
        )
        cache = {str(model): first}
        with patch(
            "src.local_models.hashlib.sha256",
            side_effect=AssertionError("unnecessary rehash"),
        ):
            (updated,) = self.collect(cache=cache)
        self.assertEqual(updated["sources"][0]["credits"], 7)
        self.assertEqual(updated["sources"][0]["id"], "xyz")
        model.write_bytes(b"changed model")
        (changed,) = self.collect(cache=cache)
        self.assertNotEqual(first["sha256"], changed["sha256"])

    def test_tripo_studio_and_conversion_are_distinct(self):
        data = dict(
            task_id="generation",
            model_id="object",
            model_version="v3.5",
            settings={"texture": True},
            credits={"reference_estimate": 40, "reported": None},
        )
        self.put("hero/task.json", data)
        self.put("hero/hero.glb", b"hero")
        self.put(
            "tripo_convert_aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee_meshopt.glb", b"hero"
        )
        rows = self.collect()
        sources = {r["sources"][0]["id"]: r["sources"][0] for r in rows}
        self.assertEqual(len(sources), 2)
        self.assertEqual(sources["generation"]["provider"], "tripo")
        self.assertEqual(sources["generation"]["model"], "object")
        self.assertNotIn("credits", sources["generation"])
        self.put("hero/other.glb", b"different")
        (hero,) = self.collect(self.root / "hero/hero.glb")
        self.assertEqual(hero["sources"], [])

    def test_mcp_stages_keep_task_bindings_and_strip_sensitive_fields(self):
        base = "meshy_output/project/"
        self.put(
            "meshy_output/history.json",
            dict(
                projects=[
                    dict(folder="project", root_task_id="root", prompt="golden duck")
                ]
            ),
        )
        self.put(
            base + "metadata.json",
            dict(
                root_task_id="root",
                tasks=[
                    dict(task_id="root", files=["preview.glb"]),
                    dict(
                        task_id="stale", files=["rigged.glb"], created_at="2025-01-01"
                    ),
                    dict(
                        task_id="rig",
                        files=["rigged.glb"],
                        created_at="2025-01-02",
                        prompt="https://invalid.example/model?signature=SECRET",
                        secret="SECRET",
                    ),
                ],
            ),
        )
        for file in ("preview.glb", "rigged.glb", "other.glb"):
            self.put(base + file, file.encode())
        rows = {r["name"]: r["sources"] for r in self.collect()}
        self.assertEqual(rows["preview"][0]["prompt"], "golden duck")
        self.assertEqual(rows["rigged"][0]["id"], "rig")
        self.assertNotIn("SECRET", json.dumps(rows))
        self.assertFalse(rows["other"])

    def test_pipeline_and_library(self):
        self.put("q.glb", b"Q")
        self.put(
            "q.glb.pipeline.json",
            dict(
                cost_usd=0.04,
                provenance=dict(
                    tripo=dict(task_id="task", credits=6, credits_source="charged")
                ),
            ),
        )
        self.put("r/model.glb", b"R")
        self.put(
            "r/asset.json",
            dict(
                files=[dict(path="model.glb", sha256=sha256(b"R").hexdigest())],
                name="Robin",
                tags=["bird"],
                license="UNLICENSED",
                provenance=dict(
                    generator="meshy", jobId="job", game="pilot", apiKey="SECRET"
                ),
            ),
        )
        rows = {r["name"]: r for r in self.collect()}
        self.assertNotIn("SECRET", json.dumps(rows))
        self.assertEqual(rows["q"]["sources"][0]["cost"], 0.04)
        self.assertEqual(rows["Robin"]["sources"][0]["provider"], "meshy")
        self.assertIn("game:pilot", rows["Robin"]["tags"])
        self.put("r/model.glb", b"other")
        self.assertFalse(self.collect(self.root / "r")[0]["sources"])
        self.assertTrue(self.warnings)

    def test_normalized_model_has_separate_role(self):
        self.put("duck.glb", b"converted")
        self.put(
            "manifest.json",
            dict(
                models=[
                    dict(
                        file="duck.glb",
                        provenance=dict(
                            source="meshy-mcp",
                            jobId="duck",
                            sourceSha256=sha256(b"original").hexdigest(),
                        ),
                    )
                ]
            ),
        )
        (row,) = self.collect()
        self.assertEqual(row["sources"][0]["role"], "normalized")

    def test_ignore_symlinks_oversized_sidecars_and_empty_files(self):
        p = self.put("a.glb", b"a")
        self.put("invalid.glb", b"")
        self.put("a.meshy.json", b"x" * 4_194_305)
        self.put("old/ignored.glb", b"q")
        self.put("old/.universe-ignore", b"")
        self.put("source.json", dict(task_id="nomatch", provider="tripo"))
        (self.root / "task.json").symlink_to("source.json")
        (self.root / "copy.glb").symlink_to(p)
        (self.root / "loop").symlink_to(self.root, target_is_directory=True)
        (row,) = self.collect()
        self.assertEqual(row["path"], str(p))
        self.assertFalse(row["sources"])
        self.assertGreaterEqual(len(self.warnings), 3)
