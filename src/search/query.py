from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Any

from src.core.models import Node
from src.index.engine import HierarchicalIndexEngine


def _values_equal(left: Any, right: Any) -> bool:
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    return bool(left == right)


@dataclass
class SearchResult:
    """Результат выполнения поискового запроса с метриками."""

    nodes: list[Node]
    elapsed_ms: float
    nodes_scanned: int
    used_index: bool


class HierarchicalSearchEngine:
    """Поисковый движок с поддержкой индексного поиска и полного перебора."""

    def __init__(self, index_engine: HierarchicalIndexEngine) -> None:
        self._index = index_engine
        self._db = index_engine.db

    def _resolve_sorted(self, node_ids: set[str] | list[str]) -> list[Node]:
        nodes: list[Node] = []
        for nid in node_ids:
            node = self._db.get_node(nid)
            if node is not None:
                nodes.append(node)
        nodes.sort(key=lambda n: n.path)
        return nodes

    def find_by_path(self, path: str, use_index: bool = True) -> SearchResult:
        start = time.perf_counter()
        if use_index:
            node_id = self._index.path_index.get_by_path(path)
            nodes = [self._db.get_node(node_id)] if node_id else []
            nodes = [n for n in nodes if n is not None]
            scanned = 1
        else:
            nodes = []
            scanned = 0
            for node in self._db.iter_nodes():
                scanned += 1
                if node.path == path:
                    nodes.append(node)
                    break

        elapsed = (time.perf_counter() - start) * 1000.0
        return SearchResult(
            nodes=nodes,
            elapsed_ms=round(elapsed, 4),
            nodes_scanned=scanned,
            used_index=use_index,
        )

    def find_by_path_prefix(
        self,
        prefix: str,
        use_index: bool = True,
    ) -> SearchResult:
        norm_prefix = "/" + prefix.strip("/") if prefix.strip("/") else "/"
        start = time.perf_counter()

        if use_index:
            ids = self._index.path_index.get_subtree_by_prefix(norm_prefix)
            nodes = self._resolve_sorted(ids)
            scanned = len(ids)
        else:
            nodes = []
            scanned = 0
            prefix_slash = norm_prefix if norm_prefix == "/" else f"{norm_prefix}/"
            for node in self._db.iter_nodes():
                scanned += 1
                if norm_prefix == "/" or node.path == norm_prefix or node.path.startswith(prefix_slash):
                    nodes.append(node)
            nodes.sort(key=lambda n: n.path)

        elapsed = (time.perf_counter() - start) * 1000.0
        return SearchResult(
            nodes=nodes,
            elapsed_ms=round(elapsed, 4),
            nodes_scanned=scanned,
            used_index=use_index,
        )

    def find_by_attribute(
        self,
        key: str,
        value: Any,
        use_index: bool = True,
    ) -> SearchResult:
        start = time.perf_counter()
        if use_index:
            ids = self._index.attribute_index.get_by_attribute(key, value)
            nodes = self._resolve_sorted(ids)
            scanned = len(ids)
        else:
            nodes = []
            scanned = 0
            for node in self._db.iter_nodes():
                scanned += 1
                if key in node.attributes and _values_equal(node.attributes[key], value):
                    nodes.append(node)
            nodes.sort(key=lambda n: n.path)

        elapsed = (time.perf_counter() - start) * 1000.0
        return SearchResult(
            nodes=nodes,
            elapsed_ms=round(elapsed, 4),
            nodes_scanned=scanned,
            used_index=use_index,
        )

    def find_by_numeric_range(
        self,
        key: str,
        min_val: float | None = None,
        max_val: float | None = None,
        use_index: bool = True,
    ) -> SearchResult:
        start = time.perf_counter()
        if use_index:
            ids = self._index.attribute_index.get_by_numeric_range(
                key, min_val=min_val, max_val=max_val
            )
            nodes = self._resolve_sorted(ids)
            scanned = len(ids)
        else:
            nodes = []
            scanned = 0
            for node in self._db.iter_nodes():
                scanned += 1
                val = node.attributes.get(key)
                if not isinstance(val, (int, float)) or isinstance(val, bool):
                    continue
                if min_val is not None and val < min_val:
                    continue
                if max_val is not None and val > max_val:
                    continue
                nodes.append(node)
            nodes.sort(key=lambda n: n.path)

        elapsed = (time.perf_counter() - start) * 1000.0
        return SearchResult(
            nodes=nodes,
            elapsed_ms=round(elapsed, 4),
            nodes_scanned=scanned,
            used_index=use_index,
        )

    def find_by_depth(self, depth: int, use_index: bool = True) -> SearchResult:
        start = time.perf_counter()
        if use_index:
            ids = self._index.hierarchy_index.get_by_depth(depth)
            nodes = self._resolve_sorted(ids)
            scanned = len(ids)
        else:
            nodes = []
            scanned = 0
            for node in self._db.iter_nodes():
                scanned += 1
                if node.depth == depth:
                    nodes.append(node)
            nodes.sort(key=lambda n: n.path)

        elapsed = (time.perf_counter() - start) * 1000.0
        return SearchResult(
            nodes=nodes,
            elapsed_ms=round(elapsed, 4),
            nodes_scanned=scanned,
            used_index=use_index,
        )

    def find_ancestors(self, node_id: str, use_index: bool = True) -> SearchResult:
        start = time.perf_counter()
        if node_id not in self._db:
            raise KeyError(f"Узел '{node_id}' не найден")

        if use_index:
            anc_ids = self._index.hierarchy_index.get_ancestors(node_id)
            nodes = [
                node for aid in anc_ids if (node := self._db.get_node(aid)) is not None
            ]
            scanned = len(anc_ids)
        else:
            nodes = []
            scanned = 0
            current = self._db.get_node(node_id)
            while current is not None and current.parent_id is not None:
                scanned += 1
                parent = self._db.get_node(current.parent_id)
                if parent is None:
                    break
                nodes.append(parent)
                current = parent
            nodes.reverse()

        elapsed = (time.perf_counter() - start) * 1000.0
        return SearchResult(
            nodes=nodes,
            elapsed_ms=round(elapsed, 4),
            nodes_scanned=scanned,
            used_index=use_index,
        )

    def find_descendants(self, node_id: str, use_index: bool = True) -> SearchResult:
        start = time.perf_counter()
        if node_id not in self._db:
            raise KeyError(f"Узел '{node_id}' не найден")

        if use_index:
            desc_ids = self._index.hierarchy_index.get_descendants(node_id)
            nodes = self._resolve_sorted(desc_ids)
            scanned = len(desc_ids)
        else:
            nodes = []
            scanned = 0
            root = self._db.get_node(node_id)
            assert root is not None
            queue: deque[str] = deque(root.children_ids)
            while queue:
                cid = queue.popleft()
                scanned += 1
                child = self._db.get_node(cid)
                if child is None:
                    continue
                nodes.append(child)
                queue.extend(child.children_ids)
            nodes.sort(key=lambda n: n.path)

        elapsed = (time.perf_counter() - start) * 1000.0
        return SearchResult(
            nodes=nodes,
            elapsed_ms=round(elapsed, 4),
            nodes_scanned=scanned,
            used_index=use_index,
        )

    def find_in_subtree(
        self,
        root_id: str | None = None,
        filters: dict[str, Any] | None = None,
        depth: int | None = None,
        name_contains: str | None = None,
        use_index: bool = True,
    ) -> SearchResult:
        """Комбинированный поиск по поддереву, атрибутам, уровню и подстроке имени."""
        start = time.perf_counter()
        filters = filters or {}

        if root_id is not None and root_id not in self._db:
            raise KeyError(f"Корневой узел поддерева '{root_id}' не найден")

        if use_index:
            candidate_sets: list[set[str]] = []

            if root_id is not None:
                subtree_ids = self._index.hierarchy_index.get_descendants(root_id)
                subtree_ids.add(root_id)
                candidate_sets.append(subtree_ids)

            if depth is not None:
                candidate_sets.append(self._index.hierarchy_index.get_by_depth(depth))

            for attr_key, attr_val in filters.items():
                candidate_sets.append(
                    self._index.attribute_index.get_by_attribute(attr_key, attr_val)
                )

            if name_contains is not None:
                candidate_sets.append(
                    self._index.attribute_index.get_by_name_substring(name_contains)
                )

            if not candidate_sets:
                matched_ids = {n.node_id for n in self._db.iter_nodes()}
                scanned = len(matched_ids)
            else:
                candidate_sets.sort(key=len)
                matched_ids = set(candidate_sets[0])
                scanned = len(matched_ids)
                for other in candidate_sets[1:]:
                    matched_ids &= other
                    if not matched_ids:
                        break

            nodes = self._resolve_sorted(matched_ids)
        else:
            nodes = []
            scanned = 0
            root_path = self._db.get_node(root_id).path if root_id is not None else None
            root_prefix = f"{root_path}/" if root_path is not None else None
            needle = name_contains.lower() if name_contains is not None else None

            for node in self._db.iter_nodes():
                scanned += 1
                if root_path is not None:
                    if node.path != root_path and not node.path.startswith(root_prefix or ""):
                        continue
                if depth is not None and node.depth != depth:
                    continue
                if needle is not None and needle not in node.name.lower():
                    continue

                matched_filters = True
                for attr_key, attr_val in filters.items():
                    if attr_key not in node.attributes or not _values_equal(
                        node.attributes[attr_key], attr_val
                    ):
                        matched_filters = False
                        break
                if matched_filters:
                    nodes.append(node)

            nodes.sort(key=lambda n: n.path)

        elapsed = (time.perf_counter() - start) * 1000.0
        return SearchResult(
            nodes=nodes,
            elapsed_ms=round(elapsed, 4),
            nodes_scanned=scanned,
            used_index=use_index,
        )
