from __future__ import annotations

from src.core.models import HierarchicalDatabase, Node
from src.index.engine import IndexStats
from src.search.benchmark import BenchmarkComparison
from src.search.query import SearchResult


def format_node_line(node: Node) -> str:
    attrs = ", ".join(f"{k}={v}" for k, v in node.attributes.items())
    attr_part = f" [{attrs}]" if attrs else ""
    return f"{node.node_id} — {node.name} (depth={node.depth}, path={node.path}){attr_part}"


def format_tree(
    db: HierarchicalDatabase,
    root_id: str | None = None,
    max_depth: int | None = None,
) -> str:
    """Форматирует дерево БД в виде псевдографики."""
    lines: list[str] = []

    def walk(node_id: str, prefix: str, is_last: bool, rel_depth: int) -> None:
        node = db.get_node(node_id)
        if node is None:
            return
        connector = "└── " if is_last else "├── "
        attrs = ", ".join(f"{k}={v}" for k, v in list(node.attributes.items())[:3])
        attr_suffix = f" ({attrs})" if attrs else ""
        if rel_depth == 0:
            lines.append(f"{node.node_id}: {node.name}{attr_suffix}")
        else:
            lines.append(f"{prefix}{connector}{node.node_id}: {node.name}{attr_suffix}")

        if max_depth is not None and rel_depth >= max_depth:
            return

        next_prefix = prefix + ("    " if is_last else "│   ") if rel_depth > 0 else ""
        children = node.children_ids
        for idx, child_id in enumerate(children):
            walk(child_id, next_prefix, idx == len(children) - 1, rel_depth + 1)

    roots = [root_id] if root_id is not None else db.root_ids
    for idx, rid in enumerate(roots):
        if idx > 0:
            lines.append("")
        walk(rid, "", True, 0)

    return "\n".join(lines) if lines else "(база данных пуста)"


def format_stats(stats: IndexStats, fields: list[str]) -> str:
    field_list = ", ".join(fields) if fields else "нет"
    return "\n".join(
        [
            "=== Статистика автоматического индекса ===",
            f"Узлов в БД:                 {stats.node_count}",
            f"Максимальная глубина:       {stats.max_depth}",
            f"Индексируемых полей:        {stats.indexed_fields} ({field_list})",
            f"Уникальных пар поле=знач.:  {stats.unique_attribute_values}",
            f"Время построения индекса:   {stats.build_time_ms:.3f} мс",
            f"Инкрементальных обновлений: {stats.incremental_updates}",
        ]
    )


def format_search_result(result: SearchResult, limit: int = 30) -> str:
    mode = "с индексом" if result.used_index else "без индекса (полный перебор)"
    header = (
        f"Режим: {mode} | Найдено: {len(result.nodes)} | "
        f"Проверено узлов: {result.nodes_scanned} | Время: {result.elapsed_ms:.4f} мс"
    )
    if not result.nodes:
        return f"{header}\n(совпадений не найдено)"

    lines = [header]
    for node in result.nodes[:limit]:
        lines.append(f"  • {format_node_line(node)}")
    if len(result.nodes) > limit:
        lines.append(f"  ... и ещё {len(result.nodes) - limit} узлов")
    return "\n".join(lines)


def format_benchmark_table(
    stats: IndexStats,
    comparisons: list[BenchmarkComparison],
) -> str:
    lines = [
        f"БД: {stats.node_count} узлов, макс. глубина {stats.max_depth}, "
        f"индекс построен за {stats.build_time_ms:.3f} мс",
        "",
        f"{'Сценарий':<58} | {'Найд.':>5} | {'Инд. мс':>8} | {'Без инд.':>8} | {'Узл.инд':>7} | {'Узл.без':>7} | {'Ускор.':>7}",
        "-" * 116,
    ]
    for item in comparisons:
        label = item.scenario if len(item.scenario) <= 58 else item.scenario[:55] + "..."
        ok = "" if item.results_equal else " (!)"
        lines.append(
            f"{label:<58} | {item.matched_count:>5} | {item.indexed_ms:>8.4f} | "
            f"{item.unindexed_ms:>8.4f} | {item.indexed_scanned:>7} | "
            f"{item.unindexed_scanned:>7} | {item.speedup:>6.2f}x{ok}"
        )
    return "\n".join(lines)
