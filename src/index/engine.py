from __future__ import annotations

import json
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.core.models import HierarchicalDatabase, Node
from src.index.structures import AttributeIndex, HierarchyIndex, PathIndex


@dataclass
class IndexStats:
    """Сводная статистика состояния автоматического индекса."""

    node_count: int
    max_depth: int
    indexed_fields: int
    unique_attribute_values: int
    build_time_ms: float
    incremental_updates: int


class HierarchicalIndexEngine:
    """Ядро автоматического построения и инкрементального обновления индексов."""

    def __init__(
        self,
        db: HierarchicalDatabase,
        auto_build: bool = True,
    ) -> None:
        self._db = db
        self.path_index = PathIndex()
        self.hierarchy_index = HierarchyIndex()
        self.attribute_index = AttributeIndex()
        self._build_time_ms: float = 0.0
        self._incremental_updates: int = 0

        if auto_build:
            self.build()

    @property
    def db(self) -> HierarchicalDatabase:
        return self._db

    def build(self) -> IndexStats:
        """Автоматически строит все индексы по текущему состоянию БД."""
        start = time.perf_counter()

        self.path_index.clear()
        self.hierarchy_index.clear()
        self.attribute_index.clear()

        queue: deque[tuple[str, list[str]]] = deque(
            (root_id, []) for root_id in self._db.root_ids
        )
        while queue:
            node_id, ancestors = queue.popleft()
            node = self._db.get_node(node_id)
            if node is None:
                continue

            self.path_index.add(node.node_id, node.path)
            self.hierarchy_index.add(node.node_id, ancestors, node.depth)
            self.attribute_index.add(node.node_id, node.name, node.attributes)

            next_ancestors = ancestors + [node.node_id]
            for child_id in node.children_ids:
                queue.append((child_id, next_ancestors))

        self._build_time_ms = (time.perf_counter() - start) * 1000.0
        self._incremental_updates = 0
        return self.get_stats()

    def add_node(
        self,
        node_id: str,
        name: str,
        parent_id: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> Node:
        """Добавляет узел в БД и инкрементально обновляет индексы."""
        node = self._db.add_node(
            node_id=node_id,
            name=name,
            parent_id=parent_id,
            attributes=attributes,
        )
        ancestors = (
            self.hierarchy_index.get_ancestors(parent_id) + [parent_id]
            if parent_id is not None
            else []
        )
        self.path_index.add(node.node_id, node.path)
        self.hierarchy_index.add(node.node_id, ancestors, node.depth)
        self.attribute_index.add(node.node_id, node.name, node.attributes)
        self._incremental_updates += 1
        return node

    def update_node(
        self,
        node_id: str,
        name: str | None = None,
        attributes: dict[str, Any] | None = None,
        replace_attributes: bool = False,
    ) -> Node:
        """Обновляет поля узла и переиндексирует его атрибуты/имя."""
        node = self._db.update_node(
            node_id=node_id,
            name=name,
            attributes=attributes,
            replace_attributes=replace_attributes,
        )
        self.attribute_index.add(node.node_id, node.name, node.attributes)
        self._incremental_updates += 1
        return node

    def move_node(self, node_id: str, new_parent_id: str | None) -> Node:
        """Перемещает поддерево и инкрементально обновляет пути и связи."""
        node = self._db.move_node(node_id=node_id, new_parent_id=new_parent_id)

        subtree_ids = self._db.get_subtree_ids(node_id)
        for sid in subtree_ids:
            self.path_index.remove(sid)
            self.hierarchy_index.remove(sid)

        base_ancestors = (
            self.hierarchy_index.get_ancestors(new_parent_id) + [new_parent_id]
            if new_parent_id is not None
            else []
        )
        queue: deque[tuple[str, list[str]]] = deque([(node_id, base_ancestors)])
        while queue:
            sid, ancestors = queue.popleft()
            sub_node = self._db.get_node(sid)
            if sub_node is None:
                continue
            self.path_index.add(sub_node.node_id, sub_node.path)
            self.hierarchy_index.add(sub_node.node_id, ancestors, sub_node.depth)
            next_ancestors = ancestors + [sub_node.node_id]
            for cid in sub_node.children_ids:
                queue.append((cid, next_ancestors))

        self._incremental_updates += 1
        return node

    def delete_node(self, node_id: str, recursive: bool = True) -> list[Node]:
        """Удаляет узел (и его поддерево) из БД и всех индексов."""
        removed = self._db.delete_node(node_id=node_id, recursive=recursive)
        for node in removed:
            self.path_index.remove(node.node_id)
            self.hierarchy_index.remove(node.node_id)
            self.attribute_index.remove(node.node_id)
        self._incremental_updates += 1
        return removed

    def save_index(self, path: str | Path) -> None:
        """Сохраняет состояние всех индексов в JSON-файл."""
        file_path = Path(path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "node_count": len(self._db),
            "path_index": self.path_index.to_dict(),
            "hierarchy_index": self.hierarchy_index.to_dict(),
            "attribute_index": self.attribute_index.to_dict(),
        }
        with file_path.open("w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)

    def load_index(self, path: str | Path) -> IndexStats:
        """Загружает ранее сохранённый индекс и проверяет согласованность с БД."""
        file_path = Path(path)
        start = time.perf_counter()
        with file_path.open("r", encoding="utf-8") as fh:
            payload = json.load(fh)

        saved_count = int(payload.get("node_count", -1))
        if saved_count != len(self._db):
            raise ValueError(
                f"Несовпадение числа узлов: в индексе {saved_count}, в БД {len(self._db)}"
            )

        self.path_index.from_dict(payload.get("path_index", {}))
        self.hierarchy_index.from_dict(payload.get("hierarchy_index", {}))
        self.attribute_index.from_dict(payload.get("attribute_index", {}))

        self._build_time_ms = (time.perf_counter() - start) * 1000.0
        self._incremental_updates = 0
        return self.get_stats()

    def get_stats(self) -> IndexStats:
        return IndexStats(
            node_count=len(self._db),
            max_depth=self.hierarchy_index.max_depth,
            indexed_fields=len(self.attribute_index.indexed_fields),
            unique_attribute_values=self.attribute_index.unique_key_count,
            build_time_ms=round(self._build_time_ms, 3),
            incremental_updates=self._incremental_updates,
        )
