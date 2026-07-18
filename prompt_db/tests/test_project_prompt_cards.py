"""Tests for the standalone project prompt-card seed data."""

from __future__ import annotations

import gc
import json
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

from prompt_db import app
from prompt_db.project_prompt_cards import seed_project_prompt_cards


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = PROJECT_ROOT / "prompt_db" / "schema.sql"
APP_PATH = PROJECT_ROOT / "prompt_db" / "app.py"
PROCESS_CLEANUP_TIMEOUT_SECONDS = 2


class ProjectPromptCardsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    def tearDown(self) -> None:
        self.conn.close()

    def test_seed_creates_twelve_cards_and_is_idempotent(self) -> None:
        seed_project_prompt_cards(self.conn)
        seed_project_prompt_cards(self.conn)

        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM project_prompt_cards").fetchone()[0],
            12,
        )
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM project_prompt_cards WHERE topic = ?",
                ("技术方案论证",),
            ).fetchone()[0],
            3,
        )

    def test_caller_can_rollback_seed_transaction(self) -> None:
        seed_project_prompt_cards(self.conn)

        self.conn.rollback()

        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM project_prompt_cards").fetchone()[0],
            0,
        )

    def test_unchanged_seed_does_not_update_timestamp(self) -> None:
        seed_project_prompt_cards(self.conn)
        self.conn.execute(
            "UPDATE project_prompt_cards SET updated_at = ? WHERE slug = ?",
            ("2000-01-01 00:00:00", "technical-review"),
        )

        seed_project_prompt_cards(self.conn)

        self.assertEqual(
            self.conn.execute(
                "SELECT updated_at FROM project_prompt_cards WHERE slug = ?",
                ("technical-review",),
            ).fetchone()[0],
            "2000-01-01 00:00:00",
        )

    def test_every_seeded_body_carries_project_evidence_boundaries(self) -> None:
        seed_project_prompt_cards(self.conn)
        bodies = self.conn.execute(
            "SELECT slug, prompt_body FROM project_prompt_cards ORDER BY sort_order"
        ).fetchall()

        foundation = (
            "塔基",
            "施工道路",
            "牵张场",
            "站区",
            "表土堆",
            "余土堆",
            "恢复面",
            "工程扰动 -> 覆盖度/恢复过程 -> B_cover -> 水土流失量",
            "参数值、适用条件、证据来源、证据等级、外推边界",
            "事实依据",
            "推断",
            "待核实",
        )
        self.assertEqual(len(bodies), 12)
        for slug, body in bodies:
            for required_text in foundation:
                with self.subTest(slug=slug, required_text=required_text):
                    self.assertIn(required_text, body)

        expert_body = dict(bodies)["expert-challenge"]
        self.assertIn("质疑-证据-回应-边界", expert_body)

    def test_seed_uses_the_planned_slugs_and_topic_distribution(self) -> None:
        seed_project_prompt_cards(self.conn)

        rows = self.conn.execute(
            "SELECT slug, topic FROM project_prompt_cards ORDER BY sort_order"
        ).fetchall()
        self.assertEqual(
            [slug for slug, _ in rows],
            [
                "technical-review",
                "option-comparison",
                "model-chain-audit",
                "evidence-chain",
                "evidence-gap",
                "double-counting",
                "literature-extractor",
                "formula-trace",
                "transferability",
                "minimum-experiment",
                "experiment-review",
                "expert-challenge",
            ],
        )
        self.assertEqual(
            {topic: sum(1 for _, value in rows if value == topic) for topic in {topic for _, topic in rows}},
            {
                "技术方案论证": 3,
                "参数证据链设计": 3,
                "理论与文献依据": 3,
                "实验与监测方案": 2,
                "专家质疑应对": 1,
            },
        )


class ScriptEntrypointTests(unittest.TestCase):
    def test_direct_script_entrypoint_starts_listening(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]

        process = subprocess.Popen(
            [sys.executable, str(APP_PATH), "--host", "127.0.0.1", "--port", str(port)],
            cwd=PROJECT_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                return_code = process.poll()
                if return_code is not None:
                    _, stderr = process.communicate(timeout=PROCESS_CLEANUP_TIMEOUT_SECONDS)
                    self.fail(f"script exited before listening ({return_code}): {stderr}")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                        return
                except OSError:
                    time.sleep(0.05)
            self.fail("script did not listen on the requested port")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.communicate(timeout=PROCESS_CLEANUP_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    process.kill()
                    try:
                        process.communicate(timeout=PROCESS_CLEANUP_TIMEOUT_SECONDS)
                    except subprocess.TimeoutExpired:
                        self.fail("script did not exit after being terminated")


class ProjectPromptApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.original_db_path = app.DB_PATH
        app.DB_PATH = Path(self.tempdir.name) / "prompt_assets.sqlite"
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app.PromptDbHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        app.DB_PATH = self.original_db_path
        gc.collect()
        self.tempdir.cleanup()

    def request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        raw_body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict]:
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        body = raw_body if raw_body is not None else (
            None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        )
        request_headers = {"Content-Type": "application/json"} if body is not None else {}
        request_headers.update(headers or {})
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        raw = response.read().decode("utf-8")
        content_type = response.getheader("Content-Type", "")
        connection.close()
        return response.status, json.loads(raw) if raw and "application/json" in content_type else {}

    def test_list_detail_and_personal_state_are_isolated_from_assets(self) -> None:
        status, listing = self.request("GET", "/api/project-prompts?limit=999&offset=-10")
        self.assertEqual(status, 200)
        self.assertEqual(listing["total"], 12)
        self.assertEqual(listing["limit"], 200)
        self.assertEqual(listing["offset"], 0)
        first = listing["items"][0]
        self.assertEqual(
            set(first),
            {"slug", "topic", "title", "summary", "use_case", "favorite", "rating"},
        )

        status, filtered = self.request("GET", f"/api/project-prompts?q={quote('审稿')}&favorite=false")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(filtered["total"], 1)

        status, detail = self.request("GET", "/api/project-prompts/technical-review")
        self.assertEqual(status, 200)
        self.assertTrue({
            "slug", "topic", "title", "summary", "use_case", "input_template", "prompt_body",
            "expected_output", "quality_checks", "source_materials", "sort_order", "favorite",
            "rating", "user_notes", "last_viewed_at",
        }.issubset(detail))

        status, result = self.request(
            "POST",
            "/api/project-prompts/technical-review/personal",
            {"favorite": True, "rating": 4, "user_notes": "用于技术路线审查"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])

        status, viewed = self.request("POST", "/api/project-prompts/technical-review/view")
        self.assertEqual(status, 200)
        self.assertTrue(viewed["ok"])

        status, favorite_only = self.request("GET", "/api/project-prompts?favorite=true")
        self.assertEqual(status, 200)
        self.assertEqual([item["slug"] for item in favorite_only["items"]], ["technical-review"])

        with closing(sqlite3.connect(app.DB_PATH)) as conn:
            personal = conn.execute(
                "SELECT favorite, rating, user_notes, last_viewed_at FROM project_prompt_personal"
            ).fetchone()
            self.assertEqual(personal[:3], (1, 4, "用于技术路线审查"))
            self.assertIsNotNone(personal[3])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM asset_personal").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM prompt_assets").fetchone()[0], 0)

    def test_facets_and_unknown_slug(self) -> None:
        status, facets = self.request("GET", "/api/project-prompts/facets")
        self.assertEqual(status, 200)
        self.assertEqual(sum(item["count"] for item in facets["topics"]), 12)

        status, _ = self.request("GET", "/api/project-prompts/missing")
        self.assertEqual(status, 404)

    def test_asset_personal_update_still_accepts_valid_json(self) -> None:
        with closing(app.connect()) as conn:
            source_id = conn.execute(
                "INSERT INTO sources(name, url, commit_hash) VALUES (?, ?, ?)",
                ("test source", "https://example.test/prompts", "test-commit"),
            ).lastrowid
            asset_id = conn.execute(
                """
                INSERT INTO prompt_assets(
                    source_id, source_path, normalized_path, version, asset_type, category,
                    title, body, body_format, json_metadata, excerpt, sha256, size_bytes, line_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source_id,
                    "prompts/review.md",
                    "prompts/review.md",
                    "v1",
                    "prompt",
                    "testing",
                    "Imported test prompt",
                    "Review the supplied material.",
                    "markdown",
                    None,
                    "Review the supplied material.",
                    "a" * 64,
                    29,
                    1,
                ),
            ).lastrowid
            conn.commit()

        status, result = self.request(
            "POST",
            f"/api/assets/{asset_id}/personal",
            {"favorite": True, "rating": 5, "user_notes": "asset note"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])

        status, detail = self.request("GET", f"/api/assets/{asset_id}")
        self.assertEqual(status, 200)
        self.assertEqual(
            {key: detail[key] for key in ("favorite", "rating", "user_notes")},
            {"favorite": 1, "rating": 5, "user_notes": "asset note"},
        )

        status, listing = self.request("GET", "/api/assets?favorite=true")
        self.assertEqual(status, 200)
        self.assertEqual(listing["total"], 1)
        self.assertEqual(
            {
                key: listing["items"][0][key]
                for key in ("id", "favorite", "rating", "user_notes")
            },
            {"id": asset_id, "favorite": 1, "rating": 5, "user_notes": "asset note"},
        )

        status, result = self.request(
            "POST",
            f"/api/assets/{asset_id}/personal",
            raw_body=b'{"favorite":"false","rating":5,"user_notes":"asset note"}',
        )
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])

        status, detail = self.request("GET", f"/api/assets/{asset_id}")
        self.assertEqual(status, 200)
        self.assertEqual(detail["favorite"], 0)

        status, result = self.request(
            "POST",
            f"/api/assets/{asset_id}/personal",
            {"favorite": "yes", "rating": 5, "user_notes": "asset note"},
        )
        self.assertEqual(status, 400)
        self.assertIn("error", result)

    def test_project_personal_rejects_invalid_json_and_rating(self) -> None:
        path = "/api/project-prompts/technical-review/personal"
        invalid_requests = (
            {"raw_body": b"{", "headers": None},
            {"raw_body": b"[]", "headers": None},
            {"raw_body": b"\xff", "headers": None},
            {"raw_body": b"{}", "headers": {"Content-Length": "not-a-number"}},
            {"payload": {"rating": "four"}, "headers": None},
        )
        for request_args in invalid_requests:
            with self.subTest(request_args=request_args):
                status, result = self.request("POST", path, **request_args)
                self.assertEqual(status, 400)
                self.assertIn("error", result)


if __name__ == "__main__":
    unittest.main()
