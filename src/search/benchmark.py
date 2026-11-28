from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from src.core.models import HierarchicalDatabase
from src.index.engine import HierarchicalIndexEngine, IndexStats
from src.search.query import HierarchicalSearchEngine, SearchResult


@dataclass
class BenchmarkComparison:
    """Результаты сравнения запроса с индексом и без индекса."""

    scenario: str
    matched_count: int
    results_equal: bool
    indexed_ms: float
    unindexed_ms: float
    indexed_scanned: int
    unindexed_scanned: int
    speedup: float


def compare_query(
    scenario: str,
    indexed_fn: Callable[[], SearchResult],
    unindexed_fn: Callable[[], SearchResult],
    iterations: int = 20,
) -> BenchmarkComparison:
    """Выполняет серию замеров одного запроса с индексом и без него."""
    if iterations < 1:
        raise ValueError("iterations должен быть >= 1")

    idx_total_ms = 0.0
    raw_total_ms = 0.0
    last_idx: SearchResult | None = None
    last_raw: SearchResult | None = None

    for _ in range(iterations):
        last_idx = indexed_fn()
        idx_total_ms += last_idx.elapsed_ms

        last_raw = unindexed_fn()
        raw_total_ms += last_raw.elapsed_ms

    assert last_idx is not None and last_raw is not None
    idx_avg = idx_total_ms / iterations
    raw_avg = raw_total_ms / iterations

    idx_ids = [n.node_id for n in last_idx.nodes]
    raw_ids = [n.node_id for n in last_raw.nodes]
    results_equal = idx_ids == raw_ids
    speedup = (raw_avg / idx_avg) if idx_avg > 0 else float("inf")

    return BenchmarkComparison(
        scenario=scenario,
        matched_count=len(last_idx.nodes),
        results_equal=results_equal,
        indexed_ms=round(idx_avg, 4),
        unindexed_ms=round(raw_avg, 4),
        indexed_scanned=last_idx.nodes_scanned,
        unindexed_scanned=last_raw.nodes_scanned,
        speedup=round(speedup, 2),
    )


def run_benchmark_suite(
    db: HierarchicalDatabase,
    iterations: int = 20,
) -> tuple[IndexStats, list[BenchmarkComparison]]:
    """Запускает типовой набор тестов сравнения поиска с индексом и без индекса."""
    engine = HierarchicalIndexEngine(db, auto_build=True)
    stats = engine.get_stats()
    search = HierarchicalSearchEngine(engine)

    nodes = list(db.iter_nodes())
    if not nodes:
        return stats, []

    deepest = max(reversed(nodes), key=lambda n: n.depth)
    mid_depth = max(1, stats.max_depth // 2) if stats.max_depth > 0 else 0

    subtree_candidates = [n for n in nodes if n.depth == 1 and n.children_ids]
    subtree_root = subtree_candidates[-1] if subtree_candidates else nodes[0]

    subtree_nodes = db.get_descendants(subtree_root.node_id) or nodes
    sample_attr: tuple[str, object] | None = None
    for node in subtree_nodes:
        for k, v in node.attributes.items():
            if isinstance(v, (str, int, bool)):
                sample_attr = (k, v)
                break
        if sample_attr is not None:
            break

    comparisons: list[BenchmarkComparison] = [
        compare_query(
            scenario=f"Поиск по точному пути ({deepest.path})",
            indexed_fn=lambda: search.find_by_path(deepest.path, use_index=True),
            unindexed_fn=lambda: search.find_by_path(deepest.path, use_index=False),
            iterations=iterations,
        ),
        compare_query(
            scenario=f"Выборка поддерева по префиксу ({subtree_root.path})",
            indexed_fn=lambda: search.find_by_path_prefix(
                subtree_root.path, use_index=True
            ),
            unindexed_fn=lambda: search.find_by_path_prefix(
                subtree_root.path, use_index=False
            ),
            iterations=iterations,
        ),
        compare_query(
            scenario=f"Выборка по уровню вложенности (depth={mid_depth})",
            indexed_fn=lambda: search.find_by_depth(mid_depth, use_index=True),
            unindexed_fn=lambda: search.find_by_depth(mid_depth, use_index=False),
            iterations=iterations,
        ),
    ]

    if sample_attr is not None:
        attr_key, attr_val = sample_attr
        comparisons.append(
            compare_query(
                scenario=f"Поиск по атрибуту ({attr_key}={attr_val})",
                indexed_fn=lambda: search.find_by_attribute(
                    attr_key, attr_val, use_index=True
                ),
                unindexed_fn=lambda: search.find_by_attribute(
                    attr_key, attr_val, use_index=False
                ),
                iterations=iterations,
            )
        )
        comparisons.append(
            compare_query(
                scenario=f"Комбинированный запрос (поддерево={subtree_root.node_id}, {attr_key}={attr_val})",
                indexed_fn=lambda: search.find_in_subtree(
                    root_id=subtree_root.node_id,
                    filters={attr_key: attr_val},
                    use_index=True,
                ),
                unindexed_fn=lambda: search.find_in_subtree(
                    root_id=subtree_root.node_id,
                    filters={attr_key: attr_val},
                    use_index=False,
                ),
                iterations=iterations,
            )
        )

    return stats, comparisons
