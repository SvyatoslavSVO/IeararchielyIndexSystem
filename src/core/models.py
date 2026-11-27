from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Iterator


@dataclass
class Node:
    """Узел иерархической базы данных."""

    node_id: str
    name: str
    parent_id: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)
    children_ids: list[str] = field(default_factory=list)
    path: str = ""
    depth: int = 0

    def to_dict(self, include_computed: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.node_id,
            "name": self.name,
            "parent_id": self.parent_id,
            "attributes": dict(self.attributes),
        }
        if include_computed:
            data["path"] = self.path
            data["depth"] = self.depth
            data["children_ids"] = list(self.children_ids)
        return data


class HierarchicalDatabase:
    """Хранилище иерархических данных в виде дерева или леса."""

    def __init__(self) -> None:
        self._nodes: dict[str, Node] = {}
        self._root_ids: list[str] = []

    @property
    def root_ids(self) -> list[str]:
        return list(self._root_ids)

    def __len__(self) -> int:
        return len(self._nodes)

    def __contains__(self, node_id: str) -> bool:
        return node_id in self._nodes

    def iter_nodes(self) -> Iterator[Node]:
        return iter(self._nodes.values())

    def get_node(self, node_id: str) -> Node | None:
        return self._nodes.get(node_id)

    def add_node(
        self,
        node_id: str,
        name: str,
        parent_id: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> Node:
        if not node_id or "/" in node_id:
            raise ValueError("node_id должен быть непустой строкой без символа '/'")
        if node_id in self._nodes:
            raise ValueError(f"Узел с идентификатором '{node_id}' уже существует")

        if parent_id is not None:
            parent = self._nodes.get(parent_id)
            if parent is None:
                raise KeyError(f"Родительский узел '{parent_id}' не найден")
            path = f"{parent.path}/{node_id}"
            depth = parent.depth + 1
        else:
            parent = None
            path = f"/{node_id}"
            depth = 0

        node = Node(
            node_id=node_id,
            name=name,
            parent_id=parent_id,
            attributes=dict(attributes) if attributes else {},
            path=path,
            depth=depth,
        )
        self._nodes[node_id] = node

        if parent is not None:
            parent.children_ids.append(node_id)
        else:
            self._root_ids.append(node_id)

        return node

    def update_node(
        self,
        node_id: str,
        name: str | None = None,
        attributes: dict[str, Any] | None = None,
        replace_attributes: bool = False,
    ) -> Node:
        node = self._nodes.get(node_id)
        if node is None:
            raise KeyError(f"Узел '{node_id}' не найден")

        if name is not None:
            node.name = name

        if attributes is not None:
            if replace_attributes:
                node.attributes = dict(attributes)
            else:
                node.attributes.update(attributes)

        return node

    def move_node(self, node_id: str, new_parent_id: str | None) -> Node:
        node = self._nodes.get(node_id)
        if node is None:
            raise KeyError(f"Узел '{node_id}' не найден")

        if new_parent_id == node.parent_id:
            return node

        if new_parent_id is not None:
            if new_parent_id not in self._nodes:
                raise KeyError(f"Новый родитель '{new_parent_id}' не найден")
            subtree = set(self.get_subtree_ids(node_id))
            if new_parent_id in subtree:
                raise ValueError("Нельзя переместить узел внутрь собственного поддерева")

        if node.parent_id is not None:
            self._nodes[node.parent_id].children_ids.remove(node_id)
        else:
            self._root_ids.remove(node_id)

        node.parent_id = new_parent_id
        if new_parent_id is not None:
            self._nodes[new_parent_id].children_ids.append(node_id)
        else:
            self._root_ids.append(node_id)

        self._recompute_subtree(node_id)
        return node

    def delete_node(self, node_id: str, recursive: bool = True) -> list[Node]:
        node = self._nodes.get(node_id)
        if node is None:
            raise KeyError(f"Узел '{node_id}' не найден")

        if not recursive and node.children_ids:
            raise ValueError(
                f"Узел '{node_id}' имеет дочерние элементы; укажите recursive=True"
            )

        to_remove_ids = self.get_subtree_ids(node_id)

        if node.parent_id is not None and node.parent_id in self._nodes:
            self._nodes[node.parent_id].children_ids.remove(node_id)
        elif node_id in self._root_ids:
            self._root_ids.remove(node_id)

        removed: list[Node] = []
        for nid in to_remove_ids:
            removed.append(self._nodes.pop(nid))
        return removed

    def get_children(self, node_id: str) -> list[Node]:
        node = self._nodes.get(node_id)
        if node is None:
            raise KeyError(f"Узел '{node_id}' не найден")
        return [self._nodes[cid] for cid in node.children_ids]

    def get_ancestors(self, node_id: str) -> list[Node]:
        node = self._nodes.get(node_id)
        if node is None:
            raise KeyError(f"Узел '{node_id}' не найден")

        ancestors: list[Node] = []
        current_parent = node.parent_id
        while current_parent is not None:
            parent_node = self._nodes[current_parent]
            ancestors.append(parent_node)
            current_parent = parent_node.parent_id
        ancestors.reverse()
        return ancestors

    def get_descendants(self, node_id: str) -> list[Node]:
        if node_id not in self._nodes:
            raise KeyError(f"Узел '{node_id}' не найден")

        result: list[Node] = []
        queue: deque[str] = deque(self._nodes[node_id].children_ids)
        while queue:
            cid = queue.popleft()
            child = self._nodes[cid]
            result.append(child)
            queue.extend(child.children_ids)
        return result

    def get_subtree_ids(self, node_id: str) -> list[str]:
        if node_id not in self._nodes:
            raise KeyError(f"Узел '{node_id}' не найден")

        result: list[str] = []
        queue: deque[str] = deque([node_id])
        while queue:
            nid = queue.popleft()
            result.append(nid)
            queue.extend(self._nodes[nid].children_ids)
        return result

    def _recompute_subtree(self, root_id: str) -> None:
        queue: deque[str] = deque([root_id])
        while queue:
            nid = queue.popleft()
            node = self._nodes[nid]
            if node.parent_id is None:
                node.path = f"/{node.node_id}"
                node.depth = 0
            else:
                parent = self._nodes[node.parent_id]
                node.path = f"{parent.path}/{node.node_id}"
                node.depth = parent.depth + 1
            queue.extend(node.children_ids)
