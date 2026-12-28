"""Offline HTTP fixtures. No credentials, live accounts, or generated assets needed."""

import io
import json
import os
import unittest
from unittest.mock import patch

from src import providers as p


class Reply(io.BytesIO):
    def __init__(self, data, status=200, **headers):
        super().__init__(data)
        self.status = status
        self.getheader = headers.get


class ProviderTests(unittest.TestCase):
    def test_meshy_inventory(self):
        pages = [
            {
                "data": [
                    {
                        "id": "a",
                        "type": "image-to-3d",
                        "created_at": 1704067200000,
                        "consumed_credits": 20,
                        "status": "SUCCEEDED",
                        "input": {
                            "image_url": "https://assets.meshy.ai/in.webp",
                            "prompt": "abc https://example.org/image?secret=do-not-store",
                        },
                        "output": {
                            "model_urls": {
                                "glb": "https://assets.meshy.ai/a.glb?secret=signed",
                                "fbx": "https://assets.meshy.ai/a.fbx",
                            },
                            "texture_urls": [
                                {"base_color": "https://assets.meshy.ai/color.png"}
                            ],
                        },
                    }
                ],
                "has_more": True,
            },
            {
                "data": [{"id": "a"}, {"id": "b", "status": "IN_PROGRESS"}],
                "has_more": False,
            },
        ]
        with patch.object(p, "_api", side_effect=pages) as api:
            first, second = p.inventory("meshy")
            api.assert_called_with("meshy", "/tasks", page_num=2, page_size=100)
        self.assertEqual(first["created"], "2024-01-01T00:00:00Z")
        self.assertEqual(first["credits"], 20)
        self.assertEqual(first["status"], "succeeded")
        self.assertEqual(second["status"], "running")
        self.assertEqual(first["files"][0]["role"], "model")
        self.assertEqual(
            {f["ext"] for f in first.pop("files")}, {"glb", "fbx", "png", "webp"}
        )
        self.assertNotIn("secret", json.dumps(first))

    def test_tripo_cursor_windows_detail_and_expiry(self):
        rows = [
            {
                "items": [
                    {
                        "task_id": "x",
                        "cost_amount": "0.02",
                        "currency": "USD",
                        "credits_consumed": 2,
                    }
                ],
                "has_more": True,
                "next_cursor": "pg 2",
            },
            {
                "task_id": "x",
                "status": "success",
                "output": {"model_url": "https://cdn.tripo3d.ai/x.glb"},
            },
            {"items": [{"task_id": "y"}], "has_more": False},
            {"task_id": "y", "status": "success", "files_expired": True},
            {"items": [], "has_more": False},
        ]
        with patch.object(p, "_api", side_effect=rows) as api:
            x, y = p.inventory("tripo", days=32)
            a, _, b, _, c = api.call_args_list
            self.assertEqual(a.args, ("tripo", "/account/usage/history"))
            self.assertEqual(b.kwargs, dict(a.kwargs, cursor="pg 2"))
            self.assertEqual(a.kwargs["start_time"], c.kwargs["end_time"])
            self.assertNotIn("cursor", c.kwargs)
        self.assertEqual((x["credits"], x["cost"], x["currency"]), (2, 0.02, "USD"))
        self.assertEqual(x["files"][0]["role"], "model")
        self.assertEqual((y["status"], y["files"]), ("expired", []))

    def test_tripo_repeated_cursor(self):
        with patch.object(
            p,
            "_api",
            return_value={"items": [], "has_more": True, "next_cursor": "same"},
        ):
            with self.assertRaisesRegex(p.ProviderError, "cursor"):
                list(p.inventory("tripo"))

    def test_meshy_rig_and_expired(self):
        row = {
            "id": "r",
            "status": "SUCCEEDED",
            "output": {
                "rigged_character_glb_url": "https://assets.meshy.ai/rig.glb",
                "basic_animations": {"walk": "https://assets.meshy.ai/walk.glb"},
                "thumbnail_url": "https://example.org/untrusted.png",
            },
        }
        model = p._record("meshy", row)
        self.assertEqual(model["files"][0]["url"], "https://assets.meshy.ai/rig.glb")
        self.assertEqual(len(model["files"]), 2)
        self.assertTrue(model["warnings"])
        self.assertEqual(
            p._record("meshy", dict(row, expires_at=1704067200000))["files"], []
        )

    @patch.dict(os.environ, TRIPO_API_KEY="mock-bearer")
    @patch.object(p, "HTTPSConnection")
    def test_bearer_never_sent_to_asset_host(self, connect):
        url = "https://cdn.tripo3d.ai/a.glb?signed=sensitive"
        payload = dict(
            code=0,
            data=dict(task_id="abc", status="success", output=dict(model_url=url)),
        )
        connect.return_value.getresponse.side_effect = [
            Reply(json.dumps(payload).encode()),
            Reply(b"1234"),
        ]
        (item,) = p.inventory("tripo", ids=["abc", "abc"])
        dst = io.BytesIO()
        self.assertEqual(p.download(item["files"][0]["url"], dst), 4)
        self.assertEqual(dst.getvalue(), b"1234")
        first, second = connect.return_value.request.call_args_list
        self.assertEqual(first.args, ("GET", "/v3/tasks/abc"))
        self.assertEqual(first.kwargs["headers"]["Authorization"], "Bearer mock-bearer")
        self.assertEqual(second.args, ("GET", "/a.glb?signed=sensitive"))
        self.assertEqual(second.kwargs["headers"], {})

    @patch.object(p, "HTTPSConnection")
    def test_reject_urls_and_invalid_task_before_connect(self, connect):
        for url in (
            "https://127.0.0.1/file",
            "https://assets.meshy.ai@evil.test/",
            "https://assets.meshy.ai:8080/a",
            "http://cdn.tripo3d.ai/a",
            "https://cdn.tripo3d.ai.evil.test/a",
            "file:///tmp/x",
        ):
            with self.assertRaises(p.ProviderError):
                p.download(url, io.BytesIO())
        with self.assertRaises(p.ProviderError):
            list(p.inventory("meshy", ids=["../create"]))
        connect.assert_not_called()

    @patch.object(p, "_FILE_LIMIT", 4)
    @patch.object(p, "HTTPSConnection")
    def test_no_redirects_and_bounded_downloads(self, connect):
        for reply in [
            Reply(b"", 302, Location="https://evil.example"),
            Reply(b"12345"),
            Reply(b"12", **{"Content-Length": "4"}),
            Reply(b"", **{"Content-Length": "5"}),
        ]:
            connect.return_value.getresponse.return_value = reply
            with self.assertRaises(p.ProviderError) as caught:
                p.download(
                    "https://assets.meshy.ai/model.glb?token=secret", io.BytesIO()
                )
            self.assertNotIn("secret", str(caught.exception))
        self.assertEqual(connect.call_count, 4)

    @patch.object(p, "HTTPSConnection")
    @patch.dict(os.environ, MESHY_API_KEY="fake")
    def test_missing_task_retains_id(self, connect):
        connect.return_value.getresponse.return_value = Reply(b"", 404)
        (row,) = p.inventory("meshy", ids=["old"])
        self.assertEqual(
            (row["id"], row["status"], row["files"]), ("old", "unavailable", [])
        )

    @patch.object(p, "HTTPSConnection")
    @patch.dict(os.environ, MESHY_API_KEY="bad\nsecret")
    def test_key_validation_precedes_transport(self, connect):
        with self.assertRaises(p.ProviderError) as caught:
            list(p.inventory("meshy"))
        self.assertNotIn("secret", str(caught.exception))
        connect.assert_not_called()

    def test_prompt_url_is_never_an_asset(self):
        row = dict(
            status="success",
            task_id="x",
            input={"prompt": "https://cdn.tripo3d.ai/m.glb"},
        )
        result = p._record("tripo", row)
        self.assertEqual(result["files"], [])
        self.assertEqual(result["prompt"], "[URL]")
