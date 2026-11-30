from __future__ import annotations

import argparse
import shlex
import sys
from pathlib import Path
from typing import Any

from src.cli.formatter import (
    format_benchmark_table,
    format_search_result,
    format_stats,
    format_tree,
)
from src.core.parser import generate_synthetic_tree, load_database, save_to_json
from src.index.engine import HierarchicalIndexEngine
from src.search.benchmark import compare_query, run_benchmark_suite
from src.search.query import HierarchicalSearchEngine, SearchResult


def _parse_scalar(raw: str) -> int | float | bool | str:
    lower = raw.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        return raw


def _parse_attr_pairs(pairs: list[str] | None) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise ValueError(f"Ожидался формат key=value, получено: '{pair}'")
        key, value = pair.split("=", 1)
        result[key.strip()] = _parse_scalar(value.strip())
    return result


def _parse_range(raw: str) -> tuple[str, float | None, float | None]:
    parts = raw.split(":")
    if len(parts) != 3:
        raise ValueError("Ожидался формат key:min:max (границы можно опустить)")
    key, min_str, max_str = parts
    min_val = float(min_str) if min_str.strip() else None
    max_val = float(max_str) if max_str.strip() else None
    return key.strip(), min_val, max_val


def _cmd_inspect(args: argparse.Namespace) -> int:
    db = load_database(args.file)
    engine = HierarchicalIndexEngine(db)
    print(format_stats(engine.get_stats(), engine.attribute_index.indexed_fields))
    if not args.stats_only:
        print()
        print(format_tree(db, max_depth=args.max_depth))
    return 0


def _cmd_build_index(args: argparse.Namespace) -> int:
    db = load_database(args.file)
    engine = HierarchicalIndexEngine(db)
    engine.save_index(args.output)
    print(format_stats(engine.get_stats(), engine.attribute_index.indexed_fields))
    print(f"Индекс сохранён в: {args.output}")
    return 0


def _execute_search(
    search: HierarchicalSearchEngine,
    args: argparse.Namespace,
    use_index: bool,
) -> SearchResult:
    if args.path:
        return search.find_by_path(args.path, use_index=use_index)
    if args.prefix:
        return search.find_by_path_prefix(args.prefix, use_index=use_index)
    if args.ancestors:
        return search.find_ancestors(args.ancestors, use_index=use_index)
    if args.descendants:
        return search.find_descendants(args.descendants, use_index=use_index)
    if args.range:
        key, min_val, max_val = _parse_range(args.range)
        return search.find_by_numeric_range(
            key, min_val=min_val, max_val=max_val, use_index=use_index
        )

    filters = _parse_attr_pairs(args.attr)
    if (
        len(filters) == 1
        and args.root is None
        and args.depth is None
        and args.name_contains is None
    ):
        key, value = next(iter(filters.items()))
        return search.find_by_attribute(key, value, use_index=use_index)

    if (
        args.depth is not None
        and not filters
        and args.root is None
        and args.name_contains is None
    ):
        return search.find_by_depth(args.depth, use_index=use_index)

    return search.find_in_subtree(
        root_id=args.root,
        filters=filters,
        depth=args.depth,
        name_contains=args.name_contains,
        use_index=use_index,
    )


def _cmd_search(args: argparse.Namespace) -> int:
    db = load_database(args.file)
    engine = HierarchicalIndexEngine(db, auto_build=not args.index_file)
    if args.index_file:
        engine.load_index(args.index_file)
    search = HierarchicalSearchEngine(engine)

    if args.compare:
        comp = compare_query(
            scenario="Пользовательский запрос",
            indexed_fn=lambda: _execute_search(search, args, use_index=True),
            unindexed_fn=lambda: _execute_search(search, args, use_index=False),
            iterations=args.iterations,
        )
        idx_res = _execute_search(search, args, use_index=True)
        print(format_search_result(idx_res, limit=args.limit))
        print()
        print(
            f"Сравнение ({args.iterations} прогонов): "
            f"с индексом {comp.indexed_ms:.4f} мс ({comp.indexed_scanned} узл.) vs "
            f"без индекса {comp.unindexed_ms:.4f} мс ({comp.unindexed_scanned} узл.) | "
            f"ускорение: {comp.speedup:.2f}x | совпадение: {comp.results_equal}"
        )
        return 0

    result = _execute_search(search, args, use_index=not args.no_index)
    print(format_search_result(result, limit=args.limit))
    return 0


def _cmd_benchmark(args: argparse.Namespace) -> int:
    if args.file:
        db = load_database(args.file)
    else:
        db = generate_synthetic_tree(
            branching=args.branching,
            max_depth=args.depth,
            seed=args.seed,
        )

    stats, comparisons = run_benchmark_suite(db, iterations=args.iterations)
    print(format_benchmark_table(stats, comparisons))
    return 0


def _print_repl_help() -> None:
    print(
        "\nДоступные команды:\n"
        "  tree [root_id]                    — показать дерево целиком или поддерево\n"
        "  stats                             — статистика автоматического индекса\n"
        "  path <путь>                       — точный поиск по пути\n"
        "  prefix <префикс>                  — поиск поддерева по префиксу пути\n"
        "  attr <key=value>                  — поиск по атрибуту\n"
        "  depth <уровень>                   — поиск по уровню вложенности\n"
        "  ancestors <node_id>               — предки узла\n"
        "  descendants <node_id>             — потомки узла\n"
        "  add <id> <name> <parent|none> [k=v ...] — добавить узел\n"
        "  update <id> [name=...] [k=v ...]  — обновить узел\n"
        "  move <id> <new_parent|none>       — переместить поддерево\n"
        "  delete <id>                       — удалить узел и его поддерево\n"
        "  mode <index|scan>                 — переключить режим поиска\n"
        "  save-db <path.json>               — сохранить БД в JSON\n"
        "  save-index <path.json>            — сохранить индекс в JSON\n"
        "  bench [iterations]                — запустить сравнение производительности\n"
        "  help                              — показать справку\n"
        "  exit                              — выход\n"
    )


def _cmd_interactive(args: argparse.Namespace) -> int:
    db = load_database(args.file)
    engine = HierarchicalIndexEngine(db)
    search = HierarchicalSearchEngine(engine)
    use_index = True

    print(f"Загружена БД: {args.file} ({len(db)} узлов). Введите 'help' для списка команд.")
    while True:
        try:
            raw = input("hdb> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nВыход.")
            return 0

        if not raw:
            continue

        try:
            parts = shlex.split(raw)
        except ValueError as exc:
            print(f"Ошибка разбора команды: {exc}")
            continue

        cmd, rest = parts[0].lower(), parts[1:]

        try:
            if cmd in ("exit", "quit"):
                return 0
            elif cmd == "help":
                _print_repl_help()
            elif cmd == "tree":
                root_id = rest[0] if rest else None
                print(format_tree(db, root_id=root_id))
            elif cmd == "stats":
                print(format_stats(engine.get_stats(), engine.attribute_index.indexed_fields))
            elif cmd == "mode" and rest:
                if rest[0] == "index":
                    use_index = True
                    print("Режим поиска: с индексом")
                elif rest[0] == "scan":
                    use_index = False
                    print("Режим поиска: без индекса (полный перебор)")
                else:
                    print("Укажите 'mode index' или 'mode scan'")
            elif cmd == "path" and rest:
                print(format_search_result(search.find_by_path(rest[0], use_index=use_index)))
            elif cmd == "prefix" and rest:
                print(
                    format_search_result(
                        search.find_by_path_prefix(rest[0], use_index=use_index)
                    )
                )
            elif cmd == "attr" and rest:
                kv = _parse_attr_pairs([rest[0]])
                key, val = next(iter(kv.items()))
                print(
                    format_search_result(
                        search.find_by_attribute(key, val, use_index=use_index)
                    )
                )
            elif cmd == "depth" and rest:
                print(
                    format_search_result(
                        search.find_by_depth(int(rest[0]), use_index=use_index)
                    )
                )
            elif cmd == "ancestors" and rest:
                print(
                    format_search_result(
                        search.find_ancestors(rest[0], use_index=use_index)
                    )
                )
            elif cmd == "descendants" and rest:
                print(
                    format_search_result(
                        search.find_descendants(rest[0], use_index=use_index)
                    )
                )
            elif cmd == "add" and len(rest) >= 3:
                node_id, name, parent_raw = rest[0], rest[1], rest[2]
                parent_id = None if parent_raw.lower() == "none" else parent_raw
                attrs = _parse_attr_pairs(rest[3:])
                node = engine.add_node(node_id, name, parent_id=parent_id, attributes=attrs)
                print(f"Добавлен узел {node.node_id} (путь {node.path}). Индекс обновлён.")
            elif cmd == "update" and len(rest) >= 2:
                node_id = rest[0]
                attrs = _parse_attr_pairs(rest[1:])
                new_name = str(attrs.pop("name")) if "name" in attrs else None
                node = engine.update_node(
                    node_id, name=new_name, attributes=attrs or None
                )
                print(f"Обновлён узел {node.node_id}. Индекс синхронизирован.")
            elif cmd == "move" and len(rest) >= 2:
                node_id = rest[0]
                new_parent = None if rest[1].lower() == "none" else rest[1]
                node = engine.move_node(node_id, new_parent)
                print(f"Узел {node.node_id} перемещён в {node.path}. Индекс обновлён.")
            elif cmd == "delete" and rest:
                removed = engine.delete_node(rest[0], recursive=True)
                print(f"Удалено узлов: {len(removed)}. Индекс обновлён.")
            elif cmd == "save-db" and rest:
                save_to_json(db, rest[0])
                print(f"БД сохранена в {rest[0]}")
            elif cmd == "save-index" and rest:
                engine.save_index(rest[0])
                print(f"Индекс сохранён в {rest[0]}")
            elif cmd == "bench":
                iters = int(rest[0]) if rest else 20
                stats, comps = run_benchmark_suite(db, iterations=iters)
                print(format_benchmark_table(stats, comps))
            else:
                print("Неизвестная команда или неверные аргументы. Введите 'help'.")
        except Exception as exc:
            print(f"Ошибка: {exc}")


def _cmd_gui(args: argparse.Namespace) -> int:
    from src.gui.app import launch_gui

    return launch_gui(initial_file=args.file)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hdb-index",
        description="Система автоматического индексирования иерархических баз данных",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inspect = sub.add_parser("inspect", help="Загрузить БД, построить индекс и вывести дерево")
    p_inspect.add_argument("file", help="Путь к файлу БД (.json или .xml)")
    p_inspect.add_argument("--max-depth", type=int, default=None, help="Макс. глубина вывода")
    p_inspect.add_argument("--stats-only", action="store_true", help="Вывести только статистику")
    p_inspect.set_defaults(func=_cmd_inspect)

    p_build = sub.add_parser("build-index", help="Построить и сохранить индекс в JSON")
    p_build.add_argument("file", help="Путь к файлу БД (.json или .xml)")
    p_build.add_argument("-o", "--output", required=True, help="Путь для сохранения индекса")
    p_build.set_defaults(func=_cmd_build_index)

    p_search = sub.add_parser("search", help="Выполнить поиск по иерархической БД")
    p_search.add_argument("file", help="Путь к файлу БД (.json или .xml)")
    p_search.add_argument("--index-file", default=None, help="Загрузить готовый индекс из файла")
    p_search.add_argument("--path", default=None, help="Точный поиск по пути")
    p_search.add_argument("--prefix", default=None, help="Поиск поддерева по префиксу пути")
    p_search.add_argument("--attr", action="append", help="Фильтр атрибута key=value (можно повторять)")
    p_search.add_argument("--range", default=None, help="Числовой диапазон key:min:max")
    p_search.add_argument("--depth", type=int, default=None, help="Уровень вложенности")
    p_search.add_argument("--root", default=None, help="ID корня поддерева")
    p_search.add_argument("--name-contains", default=None, help="Подстрока в имени узла")
    p_search.add_argument("--ancestors", default=None, help="Найти предков узла по ID")
    p_search.add_argument("--descendants", default=None, help="Найти потомков узла по ID")
    p_search.add_argument("--no-index", action="store_true", help="Искать без индекса (полный перебор)")
    p_search.add_argument("--compare", action="store_true", help="Сравнить с индексом и без индекса")
    p_search.add_argument("--iterations", type=int, default=20, help="Число повторов при --compare")
    p_search.add_argument("--limit", type=int, default=30, help="Макс. число выводимых строк")
    p_search.set_defaults(func=_cmd_search)

    p_bench = sub.add_parser("benchmark", help="Сравнение скорости поиска с индексом и без него")
    p_bench.add_argument("file", nargs="?", default=None, help="Файл БД (если не задан — синтетическое дерево)")
    p_bench.add_argument("--branching", type=int, default=3, help="Коэффициент ветвления")
    p_bench.add_argument("--depth", type=int, default=6, help="Глубина синтетического дерева")
    p_bench.add_argument("--seed", type=int, default=42, help="Seed генератора")
    p_bench.add_argument("--iterations", type=int, default=20, help="Количество итераций замера")
    p_bench.set_defaults(func=_cmd_benchmark)

    p_repl = sub.add_parser("interactive", help="Интерактивный режим работы с БД и индексом")
    p_repl.add_argument("file", help="Путь к файлу БД (.json или .xml)")
    p_repl.set_defaults(func=_cmd_interactive)

    p_gui = sub.add_parser("gui", help="Запустить графический интерфейс (tkinter)")
    p_gui.add_argument("file", nargs="?", default=None, help="Начальный файл БД (.json или .xml)")
    p_gui.set_defaults(func=_cmd_gui)

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1
