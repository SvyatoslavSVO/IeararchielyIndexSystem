from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.core import HierarchicalDatabase, load_database
from src.index import HierarchicalIndexEngine


class TestHierarchicalIndexEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.db = load_database("data/organization.json")
        self.engine = HierarchicalIndexEngine(self.db)

    def test_initial_build_stats(self) -> None:
        stats = self.engine.get_stats()
        self.assertEqual(stats.node_count, len(self.db))
        self.assertGreaterEqual(stats.node_count, 21)
        self.assertEqual(stats.max_depth, 3)
        self.assertGreaterEqual(stats.indexed_fields, 5)
        self.assertEqual(stats.incremental_updates, 0)

    def test_incremental_add_update_move_delete(self) -> None:
        self.engine.add_node(
            "emp_900",
            "Новый Сотрудник",
            parent_id="team_qa",
            attributes={"type": "employee", "grade": "intern", "location": "Казань"},
        )
        self.assertEqual(
            self.engine.path_index.get_by_path("/company/dept_it/team_qa/emp_900"),
            "emp_900",
        )
        self.assertIn("emp_900", self.engine.hierarchy_index.get_descendants("dept_it"))
        self.assertIn(
            "emp_900",
            self.engine.attribute_index.get_by_attribute("grade", "intern"),
        )

        self.engine.update_node("emp_900", attributes={"grade": "junior"})
        self.assertNotIn(
            "emp_900",
            self.engine.attribute_index.get_by_attribute("grade", "intern"),
        )
        self.assertIn(
            "emp_900",
            self.engine.attribute_index.get_by_attribute("grade", "junior"),
        )

        self.engine.move_node("emp_900", "team_infra")
        self.assertIsNone(
            self.engine.path_index.get_by_path("/company/dept_it/team_qa/emp_900")
        )
        self.assertEqual(
            self.engine.path_index.get_by_path("/company/dept_ops/team_infra/emp_900"),
            "emp_900",
        )
        self.assertNotIn("emp_900", self.engine.hierarchy_index.get_descendants("dept_it"))
        self.assertIn("emp_900", self.engine.hierarchy_index.get_descendants("dept_ops"))

        self.engine.delete_node("emp_900")
        self.assertIsNone(
            self.engine.path_index.get_by_path("/company/dept_ops/team_infra/emp_900")
        )
        self.assertNotIn(
            "emp_900",
            self.engine.attribute_index.get_by_attribute("grade", "junior"),
        )
        self.assertEqual(self.engine.get_stats().incremental_updates, 4)

    def test_bool_and_int_separation_in_attribute_index(self) -> None:
        db = HierarchicalDatabase()
        db.add_node("r", "Root", None, {"flag": True, "count": 1})
        db.add_node("c", "Child", "r", {"flag": 1, "count": True})
        eng = HierarchicalIndexEngine(db)

        self.assertEqual(eng.attribute_index.get_by_attribute("flag", True), {"r"})
        self.assertEqual(eng.attribute_index.get_by_attribute("flag", 1), {"c"})
        self.assertEqual(eng.attribute_index.get_by_attribute("count", 1), {"r"})
        self.assertEqual(eng.attribute_index.get_by_attribute("count", True), {"c"})

    def test_save_and_load_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            idx_path = Path(tmp) / "org.idx.json"
            self.engine.save_index(idx_path)

            fresh_db = load_database("data/organization.json")
            loaded_engine = HierarchicalIndexEngine(fresh_db, auto_build=False)
            stats = loaded_engine.load_index(idx_path)

            self.assertEqual(stats.node_count, len(fresh_db))
            self.assertEqual(
                loaded_engine.path_index.get_by_path(
                    "/company/dept_it/team_backend/emp_101"
                ),
                "emp_101",
            )
            self.assertEqual(
                loaded_engine.attribute_index.get_by_attribute("grade", "senior"),
                self.engine.attribute_index.get_by_attribute("grade", "senior"),
            )

            fresh_db.add_node("extra", "Extra", "company")
            with self.assertRaises(ValueError):
                loaded_engine.load_index(idx_path)


if __name__ == "__main__":
    unittest.main()
