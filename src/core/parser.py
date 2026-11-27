from __future__ import annotations

import json
import random
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from src.core.models import HierarchicalDatabase, Node


def load_database(path: str | Path) -> HierarchicalDatabase:
    """Загружает иерархическую БД с автоопределением формата (.json, .xml)."""
    file_path = Path(path)
    suffix = file_path.suffix.lower()
    if suffix == ".json":
        return load_from_json(file_path)
    if suffix == ".xml":
        return load_from_xml(file_path)
    raise ValueError(f"Неподдерживаемый формат файла: '{suffix}'")


def load_from_json(path: str | Path) -> HierarchicalDatabase:
    """Загружает БД из JSON (вложенное дерево или плоский список узлов)."""
    file_path = Path(path)
    with file_path.open("r", encoding="utf-8") as fh:
        payload = json.load(fh)

    db = HierarchicalDatabase()

    if isinstance(payload, dict):
        if "roots" in payload and isinstance(payload["roots"], list):
            for root_item in payload["roots"]:
                _insert_nested_dict(db, root_item, parent_id=None)
        elif "nodes" in payload and isinstance(payload["nodes"], list):
            _insert_flat_list(db, payload["nodes"])
        else:
            _insert_nested_dict(db, payload, parent_id=None)
    elif isinstance(payload, list):
        if payload and any("children" in item for item in payload if isinstance(item, dict)):
            for root_item in payload:
                _insert_nested_dict(db, root_item, parent_id=None)
        else:
            _insert_flat_list(db, payload)
    else:
        raise ValueError("Ожидался JSON-объект или массив узлов")

    return db


def _insert_nested_dict(
    db: HierarchicalDatabase,
    item: dict[str, Any],
    parent_id: str | None,
) -> None:
    node_id = str(item.get("id") or item.get("node_id") or "")
    name = str(item.get("name", node_id))
    attributes = item.get("attributes", {})
    if not isinstance(attributes, dict):
        raise ValueError(f"Поле attributes узла '{node_id}' должно быть объектом")

    db.add_node(node_id=node_id, name=name, parent_id=parent_id, attributes=attributes)

    for child in item.get("children", []):
        _insert_nested_dict(db, child, parent_id=node_id)


def _insert_flat_list(db: HierarchicalDatabase, items: list[dict[str, Any]]) -> None:
    pending = list(items)
    while pending:
        next_pending: list[dict[str, Any]] = []
        progressed = False

        for item in pending:
            node_id = str(item.get("id") or item.get("node_id") or "")
            parent_id = item.get("parent_id")
            if parent_id is not None:
                parent_id = str(parent_id)

            if parent_id is None or parent_id in db:
                name = str(item.get("name", node_id))
                attributes = item.get("attributes", {})
                db.add_node(
                    node_id=node_id,
                    name=name,
                    parent_id=parent_id,
                    attributes=attributes,
                )
                progressed = True
            else:
                next_pending.append(item)

        if not progressed:
            missing_ids = [str(it.get("parent_id")) for it in next_pending]
            raise KeyError(
                f"Не найдены родительские узлы или обнаружен цикл: {missing_ids}"
            )
        pending = next_pending


def save_to_json(
    db: HierarchicalDatabase,
    path: str | Path,
    nested: bool = True,
) -> None:
    """Сохраняет иерархическую БД в JSON."""
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)

    if nested:
        roots = [_node_to_nested_dict(db, rid) for rid in db.root_ids]
        data: Any = roots[0] if len(roots) == 1 else {"roots": roots}
    else:
        data = {"nodes": [node.to_dict() for node in db.iter_nodes()]}

    with file_path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)


def _node_to_nested_dict(db: HierarchicalDatabase, node_id: str) -> dict[str, Any]:
    node = db.get_node(node_id)
    assert node is not None
    result: dict[str, Any] = {
        "id": node.node_id,
        "name": node.name,
        "attributes": dict(node.attributes),
    }
    if node.children_ids:
        result["children"] = [
            _node_to_nested_dict(db, cid) for cid in node.children_ids
        ]
    return result


def load_from_xml(path: str | Path) -> HierarchicalDatabase:
    """Загружает иерархическую БД из XML-файла."""
    file_path = Path(path)
    tree = ET.parse(file_path)
    root_elem = tree.getroot()

    db = HierarchicalDatabase()
    counter = [0]

    def visit(elem: ET.Element, parent_id: str | None) -> None:
        counter[0] += 1
        raw_attrs = dict(elem.attrib)
        node_id = raw_attrs.pop("id", f"{elem.tag}_{counter[0]}")
        name = raw_attrs.pop("name", elem.tag)

        attributes: dict[str, Any] = {"tag": elem.tag}
        for key, val in raw_attrs.items():
            attributes[key] = _coerce_scalar(val)

        text = (elem.text or "").strip()
        if text:
            attributes["text"] = _coerce_scalar(text)

        db.add_node(
            node_id=node_id,
            name=name,
            parent_id=parent_id,
            attributes=attributes,
        )

        for child in elem:
            visit(child, parent_id=node_id)

    visit(root_elem, parent_id=None)
    return db


def _coerce_scalar(value: str) -> int | float | bool | str:
    lower = value.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        return value


def generate_synthetic_tree(
    branching: int = 3,
    max_depth: int = 5,
    seed: int = 42,
) -> HierarchicalDatabase:
    """Генерирует детерминированное дерево заданной глубины и ветвления."""
    if branching < 1 or max_depth < 0:
        raise ValueError("branching должен быть >= 1, max_depth >= 0")

    rng = random.Random(seed)
    categories = ("compute", "storage", "network", "security", "analytics")
    regions = ("msk", "spb", "ekb", "nsk")
    statuses = ("active", "active", "active", "archived", "maintenance")

    db = HierarchicalDatabase()
    db.add_node(
        node_id="root",
        name="Root Cluster",
        parent_id=None,
        attributes={
            "category": "root",
            "region": "msk",
            "status": "active",
            "priority": 1,
        },
    )

    counter = 0

    def populate(parent_id: str, depth: int) -> None:
        nonlocal counter
        if depth >= max_depth:
            return
        for idx in range(branching):
            counter += 1
            node_id = f"n_{depth + 1}_{counter}"
            db.add_node(
                node_id=node_id,
                name=f"Node {depth + 1}-{idx + 1} ({counter})",
                parent_id=parent_id,
                attributes={
                    "category": rng.choice(categories),
                    "region": rng.choice(regions),
                    "status": rng.choice(statuses),
                    "priority": rng.randint(1, 5),
                    "weight": rng.randint(10, 1000),
                },
            )
            populate(node_id, depth + 1)

    populate("root", 0)
    return db
