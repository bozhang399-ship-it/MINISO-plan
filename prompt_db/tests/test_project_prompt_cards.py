"""Tests for the standalone project prompt-card seed data."""

from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path

from prompt_db.project_prompt_cards import seed_project_prompt_cards


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = PROJECT_ROOT / "prompt_db" / "schema.sql"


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


if __name__ == "__main__":
    unittest.main()
