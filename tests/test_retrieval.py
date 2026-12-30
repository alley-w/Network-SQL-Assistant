import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from network_sql.benchmark_retrieval import evaluate
from network_sql.benchmark_sql import matches, score
from network_sql.catalog import Table, retrieve
from network_sql.glossary import definitions
from network_sql.repair import CorrectableQueryError
from network_sql.semantic import installed
from network_sql.workspace import Workspace, open_workspace

CATALOG = {
    "members": Table((("id", "INT", 1),), ()),
    "contracts": Table((("id", "INT", 1), ("member", "INT", 0)), (("member", "members", "id"),)),
    "invoices": Table((("total", "INT", 0), ("contract", "INT", 0)), (("contract", "contracts", "id"),)),
    "warehouses": Table((("postcode", "TEXT", 0),), ()),
    "taxes": Table((("rate", "REAL", 0),), ()),
}


class RetrievalTests(unittest.TestCase):
    def test_glossary_adds_join_and_stays_within_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "terms.json"
            path.write_text(json.dumps({
                "sqlite": [{"terms": ["Billings", "GMV"], "tables": ["invoices"],
                            "definition": "Sum invoices.total."}],
                "postgres": [{"terms": ["GMV"], "tables": ["restricted"], "definition": "Private"}]
            }))
            with patch.dict(os.environ, {"ASSISTANT_GLOSSARY": str(path)}):
                source = Workspace("sqlite", CATALOG, "Shop")
                messages, names = source.prompt("GMV by member")
                self.assertIn("Sum invoices.total.", messages[0]["content"])
                self.assertNotIn("Private", messages[0]["content"])
                self.assertIn("contracts", names)
                self.assertEqual(definitions("sqlite", CATALOG, "gmv2"), ([], []))
                with self.assertRaises(ValueError):
                    definitions("postgres", CATALOG, "GMV")

    @patch("network_sql.semantic.similarities")
    def test_coverage_scores_all_tables_in_nested_query(self, embed):
        embed.return_value = dict(zip(CATALOG, [.94, .01, .96, .81, .45]))
        cases = [{"db_id": "example", "question": "Who was billed?",
                  "query": "SELECT id FROM members WHERE id IN (SELECT member FROM contracts JOIN invoices ON contracts.id=invoices.contract)"}]
        report = evaluate({"example": CATALOG}, cases)
        self.assertEqual(report["scores"]["semantic"]["complete"], 0)
        self.assertEqual(report["scores"]["hybrid-graph"]["multi_complete"], 1)
        self.assertEqual(embed.call_args.args[1], "Who was billed?")

    @unittest.skipUnless(installed(), "Optional local embeddings")
    def test_real_embeddings_for_synonym(self):
        self.assertIn("invoices", retrieve(CATALOG, "bill payments", "semantic", k=2))

    def test_result_comparison_preserves_duplicates_and_order_when_requested(self):
        expected = {"rows": [[1], [2], [2]], "columns": ["n"]}
        actual = {"columns": ["value"], "rows": [[2], [1], [2]], "truncated": False}
        self.assertTrue(matches(expected, actual, False))
        self.assertFalse(matches(expected, actual, True))
        actual["rows"] = [[1], [1], [2]]
        self.assertFalse(matches(expected, actual, False))

    def test_retry_is_bounded_and_does_not_include_rows_or_raw_errors(self):
        source = open_workspace()
        case = {"question": "How many devices?", "query": "SELECT count(*) FROM devices"}
        expected = source.execute(case["query"])
        prompts = []

        def generate(messages):
            prompts.append(messages)
            return "SELECT nonexistent FROM devices"

        result = score(source, case, expected, "graph", True, generate)
        self.assertEqual(len(result["attempts"]), 2)
        self.assertEqual(prompts[1][0], prompts[0][0])
        self.assertNotIn("no such column", str(prompts[1]))
        self.assertNotIn("Vancouver", str(prompts[1]))
        blocked = score(source, case, expected, "graph", True, lambda _: "DELETE FROM devices")
        self.assertEqual([a["status"] for a in blocked["attempts"]], ["execution_error"])
        with self.assertRaises(CorrectableQueryError):
            source.execute("SELECT bogus FROM devices")
