from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.core import (
    HierarchicalDatabase,
    generate_synthetic_tree,
    load_database,
    load_from_json,
    load_from_xml,
    save_to_json,
)


class TestHierarchicalDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self.db = HierarchicalDatabase()
        self.db.add_node("root", "Root", None, {"type": "root"})
        self.db.add_node("a", "Node A", "root", {"type": "group", "priority": 1})
        self.db.add_node("b", "Node B", "root", {"type": "group", "priority": 2})
        self.db.add_node("a1", "Leaf A1", "a", {"type": "leaf", "value": 10})
        self.db.add_node("a1_1", "Subleaf", "a1", {"type": "leaf", "value": 20})

    def test_paths_and_depths(self) -> None:
        self.assertEqual(self.db.get_node("root").path, "/root")
        self.assertEqual(self.db.get_node("root").depth, 0)
        self.assertEqual(self.db.get_node("a1").path, "/root/a/a1")
        self.assertEqual(self.db.get_node("a1").depth, 2)
        self.assertEqual(self.db.get_node("a1_1").path, "/root/a/a1/a1_1")
        self.assertEqual(self.db.get_node("a1_1").depth, 3)

    def test_ancestors_and_descendants(self) -> None:
        anc = [n.node_id for n in self.db.get_ancestors("a1_1")]
        self.assertEqual(anc, ["root", "a", "a1"])
        desc = {n.node_id for n in self.db.get_descendants("a")}
        self.assertEqual(desc, {"a1", "a1_1"})

    def test_update_node(self) -> None:
        self.db.update_node("a1", name="Updated A1", attributes={"extra": True})
        node = self.db.get_node("a1")
        self.assertEqual(node.name, "Updated A1")
        self.assertEqual(node.attributes["value"], 10)
        self.assertTrue(node.attributes["extra"])

        self.db.update_node("a1", attributes={"only": 1}, replace_attributes=True)
        self.assertEqual(self.db.get_node("a1").attributes, {"only": 1})

    def test_move_node_recomputes_subtree(self) -> None:
        self.db.move_node("a1", "b")
        self.assertEqual(self.db.get_node("a1").path, "/root/b/a1")
        self.assertEqual(self.db.get_node("a1").depth, 2)
        self.assertEqual(self.db.get_node("a1_1").path, "/root/b/a1/a1_1")
        self.assertNotIn("a1", self.db.get_node("a").children_ids)
        self.assertIn("a1", self.db.get_node("b").children_ids)

    def test_move_into_own_subtree_raises(self) -> None:
        with self.assertRaises(ValueError):
            self.db.move_node("a", "a1_1")

    def test_delete_recursive_and_non_recursive(self) -> None:
        with self.assertRaises(ValueError):
            self.db.delete_node("a", recursive=False)

        removed = self.db.delete_node("a", recursive=True)
        self.assertEqual({n.node_id for n in removed}, {"a", "a1", "a1_1"})
        self.assertNotIn("a", self.db)
        self.assertNotIn("a1_1", self.db)
        self.assertEqual(len(self.db), 2)

    def test_validation_errors(self) -> None:
        with self.assertRaises(ValueError):
            self.db.add_node("root", "Dup")
        with self.assertRaises(ValueError):
            self.db.add_node("bad/id", "Invalid")
        with self.assertRaises(KeyError):
            self.db.add_node("x", "Orphan", parent_id="missing")


class TestParsersAndDatasets(unittest.TestCase):
    def test_load_sample_json_and_xml(self) -> None:
        org = load_database("data/organization.json")
        self.assertGreaterEqual(len(org), 21)
        self.assertEqual(
            org.get_node("emp_101").path,
            "/company/dept_it/team_backend/emp_101",
        )

        catalog = load_database("data/catalog.xml")
        self.assertEqual(len(catalog), 17)
        srv = catalog.get_node("srv_01")
        self.assertIsNotNone(srv)
        self.assertEqual(srv.attributes["price"], 245000)
        self.assertIs(srv.attributes["in_stock"], True)

    def test_flat_json_unordered_and_roundtrip(self) -> None:
        flat_payload = {
            "nodes": [
                {"id": "c1", "name": "Child 1", "parent_id": "r1", "attributes": {"k": 1}},
                {"id": "r1", "name": "Root 1", "parent_id": None, "attributes": {}},
                {"id": "g1", "name": "Grandchild", "parent_id": "c1", "attributes": {}},
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            flat_file = Path(tmp) / "flat.json"
            flat_file.write_text(json.dumps(flat_payload), encoding="utf-8")

            db = load_from_json(flat_file)
            self.assertEqual(len(db), 3)
            self.assertEqual(db.get_node("g1").path, "/r1/c1/g1")

            nested_file = Path(tmp) / "nested.json"
            save_to_json(db, nested_file, nested=True)
            db2 = load_from_json(nested_file)
            self.assertEqual(len(db2), 3)
            self.assertEqual(db2.get_node("g1").path, "/r1/c1/g1")

    def test_synthetic_tree_deterministic(self) -> None:
        db1 = generate_synthetic_tree(branching=2, max_depth=3, seed=7)
        db2 = generate_synthetic_tree(branching=2, max_depth=3, seed=7)
        self.assertEqual(len(db1), 15)
        self.assertEqual(len(db2), 15)
        self.assertEqual(
            [n.attributes for n in db1.iter_nodes()],
            [n.attributes for n in db2.iter_nodes()],
        )

    def test_unsupported_extension_raises(self) -> None:
        with self.assertRaises(ValueError):
            load_database("data/unknown.csv")


if __name__ == "__main__":
    unittest.main()
