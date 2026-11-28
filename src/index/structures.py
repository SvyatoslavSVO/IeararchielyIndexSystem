from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _make_value_key(value: Any) -> tuple[str, Any]:
    """Разделяет типы ключей (например, bool и int) для точного индексирования."""
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, (int, float)):
        return ("num", value)
    if isinstance(value, str):
        return ("str", value)
    return ("other", repr(value))


def _serialize_key(key: tuple[str, Any]) -> str:
    tag, val = key
    return f"{tag}:{val}"


def _deserialize_key(raw: str) -> tuple[str, Any]:
    tag, _, val = raw.partition(":")
    if tag == "bool":
        return ("bool", val == "True")
    if tag == "num":
        try:
            return ("num", int(val))
        except ValueError:
            return ("num", float(val))
    return (tag, val)


@dataclass
class _PathTrieNode:
    children: dict[str, _PathTrieNode] = field(default_factory=dict)
    node_id: str | None = None


class PathIndex:
    """Префиксный индекс (Trie) и хэш-таблица по материализованным путям узлов."""

    def __init__(self) -> None:
        self._root = _PathTrieNode()
        self._path_to_id: dict[str, str] = {}
        self._id_to_path: dict[str, str] = {}

    def clear(self) -> None:
        self._root = _PathTrieNode()
        self._path_to_id.clear()
        self._id_to_path.clear()

    def add(self, node_id: str, path: str) -> None:
        if node_id in self._id_to_path:
            self.remove(node_id)

        segments = [seg for seg in path.strip("/").split("/") if seg]
        current = self._root
        for seg in segments:
            if seg not in current.children:
                current.children[seg] = _PathTrieNode()
            current = current.children[seg]

        current.node_id = node_id
        self._path_to_id[path] = node_id
        self._id_to_path[node_id] = path

    def remove(self, node_id: str) -> None:
        path = self._id_to_path.pop(node_id, None)
        if path is None:
            return
        self._path_to_id.pop(path, None)

        segments = [seg for seg in path.strip("/").split("/") if seg]
        stack: list[tuple[_PathTrieNode, str]] = []
        current = self._root
        for seg in segments:
            child = current.children.get(seg)
            if child is None:
                return
            stack.append((current, seg))
            current = child

        current.node_id = None
        for parent_trie, seg in reversed(stack):
            target = parent_trie.children[seg]
            if target.node_id is None and not target.children:
                del parent_trie.children[seg]
            else:
                break

    def get_by_path(self, path: str) -> str | None:
        return self._path_to_id.get(path)

    def get_subtree_by_prefix(self, prefix_path: str) -> list[str]:
        segments = [seg for seg in prefix_path.strip("/").split("/") if seg]
        current = self._root
        for seg in segments:
            child = current.children.get(seg)
            if child is None:
                return []
            current = child

        result: list[str] = []
        stack: list[_PathTrieNode] = [current]
        while stack:
            trie_node = stack.pop()
            if trie_node.node_id is not None:
                result.append(trie_node.node_id)
            for child in reversed(list(trie_node.children.values())):
                stack.append(child)
        return result

    def to_dict(self) -> dict[str, str]:
        return dict(self._id_to_path)

    def from_dict(self, data: dict[str, str]) -> None:
        self.clear()
        for node_id, path in data.items():
            self.add(node_id, path)


class HierarchyIndex:
    """Индекс иерархических связей (предок–потомок) и уровней вложенности."""

    def __init__(self) -> None:
        self._ancestors: dict[str, list[str]] = {}
        self._descendants: dict[str, set[str]] = {}
        self._depth_index: dict[int, set[str]] = {}
        self._node_depth: dict[str, int] = {}

    def clear(self) -> None:
        self._ancestors.clear()
        self._descendants.clear()
        self._depth_index.clear()
        self._node_depth.clear()

    @property
    def max_depth(self) -> int:
        return max(self._depth_index.keys(), default=0)

    def add(self, node_id: str, ancestors: list[str], depth: int) -> None:
        if node_id in self._node_depth:
            self.remove(node_id)

        self._ancestors[node_id] = list(ancestors)
        self._descendants.setdefault(node_id, set())
        self._node_depth[node_id] = depth
        self._depth_index.setdefault(depth, set()).add(node_id)

        for anc_id in ancestors:
            self._descendants.setdefault(anc_id, set()).add(node_id)

    def remove(self, node_id: str) -> None:
        depth = self._node_depth.pop(node_id, None)
        if depth is not None and depth in self._depth_index:
            self._depth_index[depth].discard(node_id)
            if not self._depth_index[depth]:
                del self._depth_index[depth]

        ancestors = self._ancestors.pop(node_id, [])
        for anc_id in ancestors:
            if anc_id in self._descendants:
                self._descendants[anc_id].discard(node_id)

        self._descendants.pop(node_id, None)

    def get_ancestors(self, node_id: str) -> list[str]:
        return list(self._ancestors.get(node_id, []))

    def get_descendants(self, node_id: str) -> set[str]:
        return set(self._descendants.get(node_id, set()))

    def get_by_depth(self, depth: int) -> set[str]:
        return set(self._depth_index.get(depth, set()))

    def is_descendant(self, ancestor_id: str, node_id: str) -> bool:
        return node_id in self._descendants.get(ancestor_id, set())

    def to_dict(self) -> dict[str, Any]:
        return {
            "ancestors": {nid: list(ancs) for nid, ancs in self._ancestors.items()},
            "depth": dict(self._node_depth),
        }

    def from_dict(self, data: dict[str, Any]) -> None:
        self.clear()
        ancestors_map: dict[str, list[str]] = data.get("ancestors", {})
        depth_map: dict[str, int] = data.get("depth", {})
        for node_id, ancestors in ancestors_map.items():
            depth = int(depth_map.get(node_id, len(ancestors)))
            self.add(node_id, ancestors, depth)


class AttributeIndex:
    """Автоматический инвертированный индекс по атрибутам и именам узлов."""

    def __init__(self) -> None:
        self._inverted: dict[str, dict[tuple[str, Any], set[str]]] = {}
        self._numeric_values: dict[str, dict[str, float]] = {}
        self._name_index: dict[str, set[str]] = {}
        self._node_attrs: dict[str, dict[str, Any]] = {}
        self._node_names: dict[str, str] = {}

    def clear(self) -> None:
        self._inverted.clear()
        self._numeric_values.clear()
        self._name_index.clear()
        self._node_attrs.clear()
        self._node_names.clear()

    @property
    def indexed_fields(self) -> list[str]:
        return sorted(self._inverted.keys())

    @property
    def unique_key_count(self) -> int:
        return sum(len(buckets) for buckets in self._inverted.values())

    def add(self, node_id: str, name: str, attributes: dict[str, Any]) -> None:
        if node_id in self._node_attrs:
            self.remove(node_id)

        norm_name = name.lower()
        self._node_names[node_id] = norm_name
        self._name_index.setdefault(norm_name, set()).add(node_id)

        stored_attrs: dict[str, Any] = {}
        for attr_key, attr_val in attributes.items():
            stored_attrs[attr_key] = attr_val
            val_key = _make_value_key(attr_val)
            field_map = self._inverted.setdefault(attr_key, {})
            field_map.setdefault(val_key, set()).add(node_id)

            if isinstance(attr_val, (int, float)) and not isinstance(attr_val, bool):
                self._numeric_values.setdefault(attr_key, {})[node_id] = float(attr_val)

        self._node_attrs[node_id] = stored_attrs

    def remove(self, node_id: str) -> None:
        norm_name = self._node_names.pop(node_id, None)
        if norm_name is not None and norm_name in self._name_index:
            self._name_index[norm_name].discard(node_id)
            if not self._name_index[norm_name]:
                del self._name_index[norm_name]

        old_attrs = self._node_attrs.pop(node_id, None)
        if old_attrs is None:
            return

        for attr_key, attr_val in old_attrs.items():
            val_key = _make_value_key(attr_val)
            field_map = self._inverted.get(attr_key)
            if field_map is not None and val_key in field_map:
                field_map[val_key].discard(node_id)
                if not field_map[val_key]:
                    del field_map[val_key]
                if not field_map:
                    del self._inverted[attr_key]

            num_map = self._numeric_values.get(attr_key)
            if num_map is not None:
                num_map.pop(node_id, None)
                if not num_map:
                    del self._numeric_values[attr_key]

    def get_by_attribute(self, key: str, value: Any) -> set[str]:
        field_map = self._inverted.get(key)
        if not field_map:
            return set()
        val_key = _make_value_key(value)
        return set(field_map.get(val_key, set()))

    def get_by_numeric_range(
        self,
        key: str,
        min_val: float | None = None,
        max_val: float | None = None,
    ) -> set[str]:
        num_map = self._numeric_values.get(key)
        if not num_map:
            return set()
        matched: set[str] = set()
        for node_id, num in num_map.items():
            if min_val is not None and num < min_val:
                continue
            if max_val is not None and num > max_val:
                continue
            matched.add(node_id)
        return matched

    def get_by_name(self, name: str) -> set[str]:
        return set(self._name_index.get(name.lower(), set()))

    def get_by_name_substring(self, query: str) -> set[str]:
        needle = query.lower()
        result: set[str] = set()
        for norm_name, ids in self._name_index.items():
            if needle in norm_name:
                result.update(ids)
        return result

    def to_dict(self) -> dict[str, Any]:
        serialized_inv: dict[str, dict[str, list[str]]] = {}
        for attr_key, buckets in self._inverted.items():
            serialized_inv[attr_key] = {
                _serialize_key(val_key): sorted(ids)
                for val_key, ids in buckets.items()
            }
        return {
            "inverted": serialized_inv,
            "numeric_values": {k: dict(v) for k, v in self._numeric_values.items()},
            "name_index": {k: sorted(v) for k, v in self._name_index.items()},
            "node_attrs": self._node_attrs,
            "node_names": self._node_names,
        }

    def from_dict(self, data: dict[str, Any]) -> None:
        self.clear()
        for attr_key, buckets in data.get("inverted", {}).items():
            self._inverted[attr_key] = {
                _deserialize_key(raw_key): set(ids)
                for raw_key, ids in buckets.items()
            }
        for attr_key, num_map in data.get("numeric_values", {}).items():
            self._numeric_values[attr_key] = {
                nid: float(val) for nid, val in num_map.items()
            }
        for norm_name, ids in data.get("name_index", {}).items():
            self._name_index[norm_name] = set(ids)
        self._node_attrs = {
            nid: dict(attrs) for nid, attrs in data.get("node_attrs", {}).items()
        }
        self._node_names = dict(data.get("node_names", {}))
