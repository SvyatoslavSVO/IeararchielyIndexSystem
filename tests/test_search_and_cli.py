from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from src.cli import main as cli_main
from src.core import generate_synthetic_tree, load_database
from src.index import HierarchicalIndexEngine
from src.search import HierarchicalSearchEngine, run_benchmark_suite


class TestSearchEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.org_db = load_database("data/organization.json")
        self.org_engine = HierarchicalIndexEngine(self.org_db)
        self.org_search = HierarchicalSearchEngine(self.org_engine)

        self.cat_db = load_database("data/catalog.xml")
        self.cat_engine = HierarchicalIndexEngine(self.cat_db)
        self.cat_search = HierarchicalSearchEngine(self.cat_engine)

    def _assert_same_ids(self, indexed_res, raw_res) -> None:
        self.assertTrue(indexed_res.used_index)
        self.assertFalse(raw_res.used_index)
        self.assertEqual(
            [n.node_id for n in indexed_res.nodes],
            [n.node_id for n in raw_res.nodes],
        )

    def test_all_query_types_match_full_scan(self) -> None:
        self._assert_same_ids(
            self.org_search.find_by_path(
                "/company/dept_it/team_backend/emp_101", use_index=True
            ),
            self.org_search.find_by_path(
                "/company/dept_it/team_backend/emp_101", use_index=False
            ),
        )
        self._assert_same_ids(
            self.org_search.find_by_path_prefix("/company/dept_it", use_index=True),
            self.org_search.find_by_path_prefix("/company/dept_it", use_index=False),
        )
        self._assert_same_ids(
            self.org_search.find_by_attribute("grade", "senior", use_index=True),
            self.org_search.find_by_attribute("grade", "senior", use_index=False),
        )
        self._assert_same_ids(
            self.org_search.find_by_depth(2, use_index=True),
            self.org_search.find_by_depth(2, use_index=False),
        )
        self._assert_same_ids(
            self.org_search.find_ancestors("emp_101", use_index=True),
            self.org_search.find_ancestors("emp_101", use_index=False),
        )
        self._assert_same_ids(
            self.org_search.find_descendants("dept_ops", use_index=True),
            self.org_search.find_descendants("dept_ops", use_index=False),
        )
        self._assert_same_ids(
            self.org_search.find_in_subtree(
                root_id="dept_it",
                filters={"grade": "senior", "location": "Москва"},
                depth=3,
                use_index=True,
            ),
            self.org_search.find_in_subtree(
                root_id="dept_it",
                filters={"grade": "senior", "location": "Москва"},
                depth=3,
                use_index=False,
            ),
        )
        self._assert_same_ids(
            self.cat_search.find_by_numeric_range(
                "price", min_val=200000, max_val=600000, use_index=True
            ),
            self.cat_search.find_by_numeric_range(
                "price", min_val=200000, max_val=600000, use_index=False
            ),
        )
        self._assert_same_ids(
            self.cat_search.find_by_attribute("in_stock", True, use_index=True),
            self.cat_search.find_by_attribute("in_stock", True, use_index=False),
        )

    def test_benchmark_suite_consistency(self) -> None:
        db = generate_synthetic_tree(branching=3, max_depth=4, seed=11)
        stats, comparisons = run_benchmark_suite(db, iterations=5)
        self.assertEqual(stats.node_count, 121)
        self.assertGreaterEqual(len(comparisons), 4)
        for comp in comparisons:
            self.assertTrue(comp.results_equal, f"Mismatch in {comp.scenario}")


class TestCliIntegration(unittest.TestCase):
    def _run_cli(self, argv: list[str]) -> tuple[int, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli_main(argv)
        return code, buf.getvalue()

    def test_inspect_and_search_commands(self) -> None:
        code, out = self._run_cli(["inspect", "data/organization.json", "--stats-only"])
        self.assertEqual(code, 0)
        self.assertIn("Узлов в БД:", out)

        code, out = self._run_cli(
            [
                "search",
                "data/organization.json",
                "--root",
                "dept_it",
                "--attr",
                "grade=senior",
                "--compare",
                "--iterations",
                "3",
            ]
        )
        self.assertEqual(code, 0)
        self.assertIn("совпадение: True", out)
        self.assertIn("emp_101", out)

    def test_build_index_and_load_in_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            idx_file = str(Path(tmp) / "saved.idx.json")
            code, out = self._run_cli(
                ["build-index", "data/catalog.xml", "-o", idx_file]
            )
            self.assertEqual(code, 0)
            self.assertTrue(Path(idx_file).exists())

            code, out = self._run_cli(
                [
                    "search",
                    "data/catalog.xml",
                    "--index-file",
                    idx_file,
                    "--range",
                    "price:200000:500000",
                ]
            )
            self.assertEqual(code, 0)
            self.assertIn("srv_01", out)
            self.assertIn("srv_04", out)

    def test_benchmark_command(self) -> None:
        code, out = self._run_cli(
            ["benchmark", "--branching", "2", "--depth", "4", "--iterations", "3"]
        )
        self.assertEqual(code, 0)
        self.assertIn("Ускор.", out)

    def test_gui_parser_and_module_import(self) -> None:
        from src.cli import build_parser
        from src.gui import HierarchicalIndexApp, launch_gui

        parser = build_parser()
        args = parser.parse_args(["gui", "data/organization.json"])
        self.assertEqual(args.command, "gui")
        self.assertEqual(args.file, "data/organization.json")
        self.assertTrue(callable(launch_gui))
        self.assertIsNotNone(HierarchicalIndexApp)


if __name__ == "__main__":
    unittest.main()
