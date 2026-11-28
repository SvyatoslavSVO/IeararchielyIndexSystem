"""Поисковые операции и оценка производительности."""

from src.search.benchmark import (
    BenchmarkComparison,
    compare_query,
    run_benchmark_suite,
)
from src.search.query import HierarchicalSearchEngine, SearchResult

__all__ = [
    "BenchmarkComparison",
    "HierarchicalSearchEngine",
    "SearchResult",
    "compare_query",
    "run_benchmark_suite",
]
