from __future__ import annotations

import shlex
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from src.core.models import HierarchicalDatabase, Node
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


def _parse_kv_string(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if not text:
        return {}
    result: dict[str, Any] = {}
    for token in shlex.split(text):
        if "=" not in token:
            raise ValueError(f"Ожидался формат key=value, получено: '{token}'")
        key, val = token.split("=", 1)
        result[key.strip()] = _parse_scalar(val.strip())
    return result


class HierarchicalIndexApp(tk.Tk):
    """Десктопное приложение для автоматического индексирования иерархических БД."""

    QUERY_MODES = (
        "По названию (подстрока)",
        "Точный путь",
        "Префикс пути",
        "Атрибут (key=value)",
        "Числовой диапазон (key:min:max)",
        "Уровень вложенности (depth)",
        "Предки узла (ID)",
        "Потомки узла (ID)",
        "Комбинированный (поддерево + фильтры)",
    )

    def __init__(self, initial_file: str | Path | None = None) -> None:
        super().__init__()
        self.title("Система автоматического индексирования иерархических БД")
        self.geometry("1200x760")
        self.minsize(980, 620)

        style = ttk.Style(self)
        for theme in ("vista", "clam", "default"):
            if theme in style.theme_names():
                style.theme_use(theme)
                break

        self._db: HierarchicalDatabase = HierarchicalDatabase()
        self._engine: HierarchicalIndexEngine = HierarchicalIndexEngine(self._db)
        self._search: HierarchicalSearchEngine = HierarchicalSearchEngine(self._engine)
        self._source_label: str = "Новая БД"

        self._build_ui()
        self._bind_clipboard_shortcuts()

        target = Path(initial_file) if initial_file else Path("data/organization.json")
        if target.exists():
            self._load_file(target)
        else:
            self._refresh_all()

    def _bind_clipboard_shortcuts(self) -> None:
        """Обеспечивает работу Ctrl+C/V/X/A при любой раскладке клавиатуры (RU/EN)."""

        def _handle_ctrl_key(event: tk.Event[Any]) -> str | None:
            if not (event.state & 0x4):
                return None
            widget = event.widget
            if not isinstance(widget, (tk.Entry, ttk.Entry, tk.Text)):
                return None

            keycode_map = {
                86: "<<Paste>>",   # V
                67: "<<Copy>>",    # C
                88: "<<Cut>>",     # X
                65: "<<SelectAll>>",  # A
            }
            virtual_event = keycode_map.get(event.keycode)
            if virtual_event is None:
                return None

            if virtual_event == "<<SelectAll>>":
                if isinstance(widget, tk.Text):
                    widget.tag_add(tk.SEL, "1.0", tk.END)
                else:
                    widget.selection_range(0, tk.END)
                return "break"

            widget.event_generate(virtual_event)
            return "break"

        self.bind_all("<Control-KeyPress>", _handle_ctrl_key)

    def _build_ui(self) -> None:
        # Верхняя панель инструментов
        toolbar = ttk.Frame(self, padding=(8, 6))
        toolbar.pack(side=tk.TOP, fill=tk.X)

        ttk.Button(toolbar, text="Открыть БД...", command=self._on_open_db).pack(
            side=tk.LEFT, padx=3
        )
        ttk.Button(
            toolbar, text="Синтетическое дерево", command=self._on_generate_dialog
        ).pack(side=tk.LEFT, padx=3)
        ttk.Button(toolbar, text="Сохранить БД...", command=self._on_save_db).pack(
            side=tk.LEFT, padx=3
        )
        ttk.Separator(toolbar, orient=tk.VERTICAL).pack(
            side=tk.LEFT, fill=tk.Y, padx=6
        )
        ttk.Button(
            toolbar, text="Сохранить индекс...", command=self._on_save_index
        ).pack(side=tk.LEFT, padx=3)
        ttk.Button(
            toolbar, text="Загрузить индекс...", command=self._on_load_index
        ).pack(side=tk.LEFT, padx=3)
        ttk.Button(
            toolbar, text="Перестроить индекс", command=self._on_rebuild_index
        ).pack(side=tk.LEFT, padx=3)

        self._source_var = tk.StringVar(value="")
        ttk.Label(toolbar, textvariable=self._source_var, font=("Segoe UI", 9, "bold")).pack(
            side=tk.RIGHT, padx=6
        )

        # Основная область с разделителем
        paned = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        paned.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=(0, 6))

        left_frame = ttk.Frame(paned)
        right_frame = ttk.Frame(paned)
        paned.add(left_frame, weight=2)
        paned.add(right_frame, weight=3)

        self._build_left_pane(left_frame)
        self._build_right_pane(right_frame)

        # Нижняя строка состояния
        self._status_var = tk.StringVar(value="Готово")
        status_bar = ttk.Label(
            self,
            textvariable=self._status_var,
            relief=tk.SUNKEN,
            anchor=tk.W,
            padding=(8, 3),
        )
        status_bar.pack(side=tk.BOTTOM, fill=tk.X)

    def _build_left_pane(self, parent: ttk.Frame) -> None:
        tree_box = ttk.LabelFrame(parent, text="Иерархия базы данных", padding=6)
        tree_box.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self._tree = ttk.Treeview(
            tree_box,
            columns=("name", "depth"),
            show="tree headings",
            selectmode="browse",
        )
        self._tree.heading("#0", text="ID узла")
        self._tree.heading("name", text="Название")
        self._tree.heading("depth", text="Ур.")
        self._tree.column("#0", width=160, stretch=True)
        self._tree.column("name", width=190, stretch=True)
        self._tree.column("depth", width=45, anchor=tk.CENTER, stretch=False)

        y_scroll = ttk.Scrollbar(tree_box, orient=tk.VERTICAL, command=self._tree.yview)
        x_scroll = ttk.Scrollbar(tree_box, orient=tk.HORIZONTAL, command=self._tree.xview)
        self._tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)

        self._tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")
        tree_box.rowconfigure(0, weight=1)
        tree_box.columnconfigure(0, weight=1)

        self._tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        # Детали выбранного узла
        details_box = ttk.LabelFrame(parent, text="Свойства выбранного узла", padding=6)
        details_box.pack(side=tk.BOTTOM, fill=tk.X, pady=(6, 0))

        self._details_text = tk.Text(
            details_box, height=8, wrap=tk.WORD, state=tk.DISABLED, font=("Consolas", 9)
        )
        self._details_text.pack(fill=tk.BOTH, expand=True)

    def _build_right_pane(self, parent: ttk.Frame) -> None:
        notebook = ttk.Notebook(parent)
        notebook.pack(fill=tk.BOTH, expand=True)

        tab_search = ttk.Frame(notebook, padding=8)
        tab_edit = ttk.Frame(notebook, padding=8)
        tab_bench = ttk.Frame(notebook, padding=8)
        tab_stats = ttk.Frame(notebook, padding=8)

        notebook.add(tab_search, text="Поиск и сравнение")
        notebook.add(tab_edit, text="Редактирование")
        notebook.add(tab_bench, text="Бенчмарк")
        notebook.add(tab_stats, text="Статистика индекса")

        self._build_search_tab(tab_search)
        self._build_edit_tab(tab_edit)
        self._build_benchmark_tab(tab_bench)
        self._build_stats_tab(tab_stats)

    def _build_search_tab(self, parent: ttk.Frame) -> None:
        form = ttk.LabelFrame(parent, text="Параметры запроса", padding=8)
        form.pack(side=tk.TOP, fill=tk.X)

        ttk.Label(form, text="Тип запроса:").grid(row=0, column=0, sticky=tk.W, pady=3)
        self._query_mode = tk.StringVar(value=self.QUERY_MODES[3])
        mode_cb = ttk.Combobox(
            form,
            textvariable=self._query_mode,
            values=self.QUERY_MODES,
            state="readonly",
            width=40,
        )
        mode_cb.grid(row=0, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=3)
        mode_cb.bind("<<ComboboxSelected>>", self._on_query_mode_change)

        self._param_label_var = tk.StringVar(value="Параметр (key=value):")
        ttk.Label(form, textvariable=self._param_label_var).grid(
            row=1, column=0, sticky=tk.W, pady=3
        )
        self._query_param = tk.StringVar(value="grade=senior")
        ttk.Entry(form, textvariable=self._query_param).grid(
            row=1, column=1, columnspan=3, sticky="ew", padx=(6, 0), pady=3
        )

        # Поля для комбинированного запроса
        self._comb_frame = ttk.Frame(form)
        self._comb_frame.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(4, 0))

        ttk.Label(self._comb_frame, text="Корень (ID):").grid(row=0, column=0, sticky=tk.W)
        self._comb_root = tk.StringVar()
        ttk.Entry(self._comb_frame, textvariable=self._comb_root, width=16).grid(
            row=0, column=1, sticky="ew", padx=(4, 10)
        )

        ttk.Label(self._comb_frame, text="Уровень:").grid(row=0, column=2, sticky=tk.W)
        self._comb_depth = tk.StringVar()
        ttk.Entry(self._comb_frame, textvariable=self._comb_depth, width=8).grid(
            row=0, column=3, sticky="ew", padx=(4, 10)
        )

        ttk.Label(self._comb_frame, text="Имя содержит:").grid(row=0, column=4, sticky=tk.W)
        self._comb_name = tk.StringVar()
        ttk.Entry(self._comb_frame, textvariable=self._comb_name, width=16).grid(
            row=0, column=5, sticky="ew", padx=(4, 0)
        )
        self._comb_frame.columnconfigure(1, weight=1)
        self._comb_frame.columnconfigure(5, weight=1)

        controls = ttk.Frame(form)
        controls.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(8, 0))

        self._use_index_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            controls, text="Использовать индекс", variable=self._use_index_var
        ).pack(side=tk.LEFT)

        ttk.Button(controls, text="Найти", command=self._on_search).pack(
            side=tk.RIGHT, padx=(6, 0)
        )
        ttk.Button(
            controls,
            text="Сравнить (с индексом vs без)",
            command=self._on_compare_search,
        ).pack(side=tk.RIGHT)

        form.columnconfigure(1, weight=1)
        self._on_query_mode_change()

        # Метрики
        self._search_metrics_var = tk.StringVar(
            value="Выполните запрос для просмотра результатов и метрик."
        )
        ttk.Label(
            parent,
            textvariable=self._search_metrics_var,
            font=("Segoe UI", 9, "bold"),
            padding=(0, 6),
        ).pack(side=tk.TOP, fill=tk.X)

        # Таблица результатов
        res_frame = ttk.Frame(parent)
        res_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self._search_tree = ttk.Treeview(
            res_frame,
            columns=("id", "name", "depth", "path", "attrs"),
            show="headings",
        )
        self._search_tree.heading("id", text="ID")
        self._search_tree.heading("name", text="Название")
        self._search_tree.heading("depth", text="Ур.")
        self._search_tree.heading("path", text="Путь")
        self._search_tree.heading("attrs", text="Атрибуты")
        self._search_tree.column("id", width=95, stretch=False)
        self._search_tree.column("name", width=150)
        self._search_tree.column("depth", width=40, anchor=tk.CENTER, stretch=False)
        self._search_tree.column("path", width=210)
        self._search_tree.column("attrs", width=200)

        sy = ttk.Scrollbar(res_frame, orient=tk.VERTICAL, command=self._search_tree.yview)
        sx = ttk.Scrollbar(res_frame, orient=tk.HORIZONTAL, command=self._search_tree.xview)
        self._search_tree.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)

        self._search_tree.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        res_frame.rowconfigure(0, weight=1)
        res_frame.columnconfigure(0, weight=1)

        self._search_tree.bind("<Double-1>", self._on_search_result_double_click)

    def _build_edit_tab(self, parent: ttk.Frame) -> None:
        # Добавление узла
        add_box = ttk.LabelFrame(
            parent, text="Добавить узел (инкрементальная индексация)", padding=8
        )
        add_box.pack(side=tk.TOP, fill=tk.X, pady=(0, 8))

        self._add_id = tk.StringVar()
        self._add_name = tk.StringVar()
        self._add_parent = tk.StringVar()
        self._add_attrs = tk.StringVar()

        ttk.Label(add_box, text="ID узла:").grid(row=0, column=0, sticky=tk.W, pady=2)
        ttk.Entry(add_box, textvariable=self._add_id).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Label(add_box, text="Родитель (ID / пусто):").grid(row=0, column=2, sticky=tk.W)
        ttk.Entry(add_box, textvariable=self._add_parent).grid(row=0, column=3, sticky="ew", padx=6)

        ttk.Label(add_box, text="Название:").grid(row=1, column=0, sticky=tk.W, pady=2)
        ttk.Entry(add_box, textvariable=self._add_name).grid(row=1, column=1, columnspan=3, sticky="ew", padx=6)

        ttk.Label(add_box, text="Атрибуты (k=v ...):").grid(row=2, column=0, sticky=tk.W, pady=2)
        ttk.Entry(add_box, textvariable=self._add_attrs).grid(row=2, column=1, columnspan=3, sticky="ew", padx=6)

        ttk.Button(add_box, text="Добавить узел", command=self._on_add_node).grid(
            row=3, column=3, sticky=tk.E, pady=(6, 0), padx=6
        )
        add_box.columnconfigure(1, weight=1)
        add_box.columnconfigure(3, weight=1)

        # Обновление узла
        upd_box = ttk.LabelFrame(parent, text="Обновить существующий узел", padding=8)
        upd_box.pack(side=tk.TOP, fill=tk.X, pady=(0, 8))

        self._upd_id = tk.StringVar()
        self._upd_name = tk.StringVar()
        self._upd_attrs = tk.StringVar()
        self._upd_replace = tk.BooleanVar(value=False)

        ttk.Label(upd_box, text="ID узла:").grid(row=0, column=0, sticky=tk.W, pady=2)
        ttk.Entry(upd_box, textvariable=self._upd_id).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Label(upd_box, text="Новое имя (опц.):").grid(row=0, column=2, sticky=tk.W)
        ttk.Entry(upd_box, textvariable=self._upd_name).grid(row=0, column=3, sticky="ew", padx=6)

        ttk.Label(upd_box, text="Атрибуты (k=v ...):").grid(row=1, column=0, sticky=tk.W, pady=2)
        ttk.Entry(upd_box, textvariable=self._upd_attrs).grid(row=1, column=1, columnspan=3, sticky="ew", padx=6)

        ttk.Checkbutton(
            upd_box, text="Заменить все атрибуты", variable=self._upd_replace
        ).grid(row=2, column=0, columnspan=2, sticky=tk.W, pady=(6, 0))
        ttk.Button(upd_box, text="Обновить узел", command=self._on_update_node).grid(
            row=2, column=3, sticky=tk.E, pady=(6, 0), padx=6
        )
        upd_box.columnconfigure(1, weight=1)
        upd_box.columnconfigure(3, weight=1)

        # Перемещение и удаление
        mod_box = ttk.LabelFrame(parent, text="Перемещение поддерева и удаление", padding=8)
        mod_box.pack(side=tk.TOP, fill=tk.X)

        self._mod_id = tk.StringVar()
        self._mod_new_parent = tk.StringVar()

        ttk.Label(mod_box, text="ID узла:").grid(row=0, column=0, sticky=tk.W, pady=2)
        ttk.Entry(mod_box, textvariable=self._mod_id).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Label(mod_box, text="Новый родитель (пусто = корень):").grid(row=0, column=2, sticky=tk.W)
        ttk.Entry(mod_box, textvariable=self._mod_new_parent).grid(row=0, column=3, sticky="ew", padx=6)

        btn_row = ttk.Frame(mod_box)
        btn_row.grid(row=1, column=0, columnspan=4, sticky=tk.E, pady=(8, 0))
        ttk.Button(btn_row, text="Переместить поддерево", command=self._on_move_node).pack(
            side=tk.LEFT, padx=4
        )
        ttk.Button(btn_row, text="Удалить узел (с поддеревом)", command=self._on_delete_node).pack(
            side=tk.LEFT, padx=4
        )
        mod_box.columnconfigure(1, weight=1)
        mod_box.columnconfigure(3, weight=1)

    def _build_benchmark_tab(self, parent: ttk.Frame) -> None:
        cfg = ttk.LabelFrame(parent, text="Параметры бенчмарка", padding=8)
        cfg.pack(side=tk.TOP, fill=tk.X)

        self._bench_source = tk.StringVar(value="synthetic")
        ttk.Radiobutton(
            cfg, text="Синтетическое дерево", variable=self._bench_source, value="synthetic"
        ).grid(row=0, column=0, sticky=tk.W)
        ttk.Radiobutton(
            cfg, text="Текущая загруженная БД", variable=self._bench_source, value="current"
        ).grid(row=0, column=1, sticky=tk.W, padx=(10, 0))

        ttk.Label(cfg, text="Ветвление:").grid(row=1, column=0, sticky=tk.W, pady=(6, 0))
        self._bench_branching = tk.IntVar(value=3)
        ttk.Spinbox(cfg, from_=2, to=8, textvariable=self._bench_branching, width=6).grid(
            row=1, column=1, sticky=tk.W, pady=(6, 0)
        )

        ttk.Label(cfg, text="Глубина:").grid(row=1, column=2, sticky=tk.W, pady=(6, 0))
        self._bench_depth = tk.IntVar(value=6)
        ttk.Spinbox(cfg, from_=2, to=8, textvariable=self._bench_depth, width=6).grid(
            row=1, column=3, sticky=tk.W, pady=(6, 0)
        )

        ttk.Label(cfg, text="Итераций:").grid(row=1, column=4, sticky=tk.W, pady=(6, 0))
        self._bench_iters = tk.IntVar(value=15)
        ttk.Spinbox(cfg, from_=1, to=100, textvariable=self._bench_iters, width=6).grid(
            row=1, column=5, sticky=tk.W, pady=(6, 0)
        )

        ttk.Button(cfg, text="Запустить бенчмарк", command=self._on_run_benchmark).grid(
            row=0, column=5, sticky=tk.E
        )

        self._bench_summary = tk.StringVar(
            value="Нажмите «Запустить бенчмарк» для замера ускорения индексного поиска."
        )
        ttk.Label(
            parent,
            textvariable=self._bench_summary,
            font=("Segoe UI", 9, "bold"),
            padding=(0, 8),
        ).pack(side=tk.TOP, fill=tk.X)

        cols = ("scenario", "matched", "idx_ms", "raw_ms", "idx_scan", "raw_scan", "speedup", "eq")
        self._bench_tree = ttk.Treeview(parent, columns=cols, show="headings")
        headers = {
            "scenario": ("Сценарий", 250, tk.W),
            "matched": ("Найд.", 55, tk.CENTER),
            "idx_ms": ("Инд. мс", 75, tk.E),
            "raw_ms": ("Без мс", 75, tk.E),
            "idx_scan": ("Узл.инд", 65, tk.E),
            "raw_scan": ("Узл.без", 65, tk.E),
            "speedup": ("Ускор.", 70, tk.E),
            "eq": ("Равны", 55, tk.CENTER),
        }
        for col, (title, width, anchor) in headers.items():
            self._bench_tree.heading(col, text=title)
            self._bench_tree.column(col, width=width, anchor=anchor)

        self._bench_tree.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

    def _build_stats_tab(self, parent: ttk.Frame) -> None:
        self._stats_text = tk.Text(
            parent, wrap=tk.WORD, state=tk.DISABLED, font=("Consolas", 10)
        )
        self._stats_text.pack(fill=tk.BOTH, expand=True)

    # --- Обновление отображения ---

    def _load_file(self, file_path: Path) -> None:
        self._db = load_database(file_path)
        self._engine = HierarchicalIndexEngine(self._db)
        self._search = HierarchicalSearchEngine(self._engine)
        self._source_label = file_path.name
        self._refresh_all()
        self._status_var.set(f"Загружена БД: {file_path} ({len(self._db)} узлов)")

    def _refresh_all(self) -> None:
        self._populate_tree()
        self._refresh_stats()
        self._source_var.set(f"{self._source_label} | Узлов: {len(self._db)}")

    def _populate_tree(self) -> None:
        self._tree.delete(*self._tree.get_children())

        def insert_subtree(node_id: str, parent_iid: str) -> None:
            node = self._db.get_node(node_id)
            if node is None:
                return
            self._tree.insert(
                parent_iid,
                tk.END,
                iid=node.node_id,
                text=node.node_id,
                values=(node.name, node.depth),
                open=(node.depth < 2),
            )
            for child_id in node.children_ids:
                insert_subtree(child_id, node.node_id)

        for root_id in self._db.root_ids:
            insert_subtree(root_id, "")

    def _refresh_stats(self) -> None:
        stats = self._engine.get_stats()
        fields = self._engine.attribute_index.indexed_fields
        text = "\n".join(
            [
                "=== Сводка автоматического индекса ===",
                f"Источник данных:            {self._source_label}",
                f"Всего узлов в БД:           {stats.node_count}",
                f"Корневых узлов:             {len(self._db.root_ids)}",
                f"Максимальная глубина:       {stats.max_depth}",
                f"Индексируемых полей:        {stats.indexed_fields}",
                f"Уникальных пар поле=знач.:  {stats.unique_attribute_values}",
                f"Время построения индекса:   {stats.build_time_ms:.3f} мс",
                f"Инкрементальных обновлений: {stats.incremental_updates}",
                "",
                "Автоматически проиндексированные поля атрибутов:",
                "  " + (", ".join(fields) if fields else "(нет)"),
                "",
                "Активные структуры индексации:",
                "  1. PathIndex      — префиксное дерево (Trie) и хэш-таблица путей",
                "  2. HierarchyIndex — таблицы предков, потомков и уровней вложенности",
                "  3. AttributeIndex — инвертированный индекс атрибутов, имён и числовых диапазонов",
            ]
        )
        self._stats_text.configure(state=tk.NORMAL)
        self._stats_text.delete("1.0", tk.END)
        self._stats_text.insert("1.0", text)
        self._stats_text.configure(state=tk.DISABLED)

    def _show_node_details(self, node: Node | None) -> None:
        self._details_text.configure(state=tk.NORMAL)
        self._details_text.delete("1.0", tk.END)
        if node is not None:
            desc_count = len(self._engine.hierarchy_index.get_descendants(node.node_id))
            lines = [
                f"ID:         {node.node_id}",
                f"Название:   {node.name}",
                f"Путь:       {node.path}",
                f"Уровень:    {node.depth}",
                f"Родитель:   {node.parent_id or '(корень)'}",
                f"Детей:      {len(node.children_ids)} | Всего потомков: {desc_count}",
                "Атрибуты:",
            ]
            if node.attributes:
                for k, v in node.attributes.items():
                    lines.append(f"  {k} = {v!r}")
            else:
                lines.append("  (нет)")
            self._details_text.insert("1.0", "\n".join(lines))
        self._details_text.configure(state=tk.DISABLED)

    # --- Обработчики событий ---

    def _on_tree_select(self, _event: tk.Event[Any] | None = None) -> None:
        sel = self._tree.selection()
        if not sel:
            self._show_node_details(None)
            return
        node_id = sel[0]
        node = self._db.get_node(node_id)
        self._show_node_details(node)
        if node is not None:
            self._add_parent.set(node.node_id)
            self._upd_id.set(node.node_id)
            self._mod_id.set(node.node_id)

    def _on_search_result_double_click(self, _event: tk.Event[Any] | None = None) -> None:
        sel = self._search_tree.selection()
        if not sel:
            return
        values = self._search_tree.item(sel[0], "values")
        if values and self._tree.exists(values[0]):
            self._tree.selection_set(values[0])
            self._tree.see(values[0])
            self._on_tree_select()

    def _on_query_mode_change(self, _event: tk.Event[Any] | None = None) -> None:
        mode = self._query_mode.get()
        labels = {
            "По названию (подстрока)": "Название (или часть названия):",
            "Точный путь": "Путь (например /company/dept_it):",
            "Префикс пути": "Префикс пути (например /company/dept_it):",
            "Атрибут (key=value)": "Фильтр (key=value):",
            "Числовой диапазон (key:min:max)": "Диапазон (key:min:max):",
            "Уровень вложенности (depth)": "Уровень (целое число):",
            "Предки узла (ID)": "ID узла:",
            "Потомки узла (ID)": "ID узла:",
            "Комбинированный (поддерево + фильтры)": "Атрибуты (k=v ... через пробел):",
        }
        self._param_label_var.set(labels.get(mode, "Параметр:"))
        if mode == "Комбинированный (поддерево + фильтры)":
            self._comb_frame.grid()
        else:
            self._comb_frame.grid_remove()

    def _run_current_query(self, use_index: bool) -> SearchResult:
        mode = self._query_mode.get()
        param = self._query_param.get().strip()

        if mode == "По названию (подстрока)":
            return self._search.find_in_subtree(
                name_contains=param, use_index=use_index
            )
        if mode == "Точный путь":
            return self._search.find_by_path(param, use_index=use_index)
        if mode == "Префикс пути":
            return self._search.find_by_path_prefix(param, use_index=use_index)
        if mode == "Атрибут (key=value)":
            kv = _parse_kv_string(param)
            if len(kv) != 1:
                raise ValueError("Укажите ровно одну пару key=value")
            key, val = next(iter(kv.items()))
            return self._search.find_by_attribute(key, val, use_index=use_index)
        if mode == "Числовой диапазон (key:min:max)":
            parts = param.split(":")
            if len(parts) != 3:
                raise ValueError("Ожидался формат key:min:max")
            min_v = float(parts[1]) if parts[1].strip() else None
            max_v = float(parts[2]) if parts[2].strip() else None
            return self._search.find_by_numeric_range(
                parts[0].strip(), min_val=min_v, max_val=max_v, use_index=use_index
            )
        if mode == "Уровень вложенности (depth)":
            return self._search.find_by_depth(int(param), use_index=use_index)
        if mode == "Предки узла (ID)":
            return self._search.find_ancestors(param, use_index=use_index)
        if mode == "Потомки узла (ID)":
            return self._search.find_descendants(param, use_index=use_index)

        filters = _parse_kv_string(param)
        root_id = self._comb_root.get().strip() or None
        depth_raw = self._comb_depth.get().strip()
        depth_val = int(depth_raw) if depth_raw else None
        name_sub = self._comb_name.get().strip() or None
        return self._search.find_in_subtree(
            root_id=root_id,
            filters=filters,
            depth=depth_val,
            name_contains=name_sub,
            use_index=use_index,
        )

    def _display_search_nodes(self, nodes: list[Node]) -> None:
        self._search_tree.delete(*self._search_tree.get_children())
        for node in nodes:
            attrs = ", ".join(f"{k}={v}" for k, v in node.attributes.items())
            self._search_tree.insert(
                "",
                tk.END,
                values=(node.node_id, node.name, node.depth, node.path, attrs),
            )

    def _on_search(self) -> None:
        try:
            res = self._run_current_query(use_index=self._use_index_var.get())
            self._display_search_nodes(res.nodes)
            mode_txt = "с индексом" if res.used_index else "без индекса"
            self._search_metrics_var.set(
                f"Режим: {mode_txt} | Найдено: {len(res.nodes)} | "
                f"Проверено узлов: {res.nodes_scanned} | Время: {res.elapsed_ms:.4f} мс"
            )
        except Exception as exc:
            messagebox.showerror("Ошибка поиска", str(exc))

    def _on_compare_search(self) -> None:
        try:
            comp = compare_query(
                scenario="Запрос GUI",
                indexed_fn=lambda: self._run_current_query(use_index=True),
                unindexed_fn=lambda: self._run_current_query(use_index=False),
                iterations=15,
            )
            res = self._run_current_query(use_index=True)
            self._display_search_nodes(res.nodes)
            self._search_metrics_var.set(
                f"Найдено: {comp.matched_count} | "
                f"С индексом: {comp.indexed_ms:.4f} мс ({comp.indexed_scanned} узл.) vs "
                f"Без индекса: {comp.unindexed_ms:.4f} мс ({comp.unindexed_scanned} узл.) | "
                f"Ускорение: {comp.speedup:.2f}x"
            )
        except Exception as exc:
            messagebox.showerror("Ошибка сравнения", str(exc))

    def _on_add_node(self) -> None:
        try:
            node_id = self._add_id.get().strip()
            name = self._add_name.get().strip() or node_id
            parent_id = self._add_parent.get().strip() or None
            attrs = _parse_kv_string(self._add_attrs.get())
            node = self._engine.add_node(node_id, name, parent_id=parent_id, attributes=attrs)
            self._refresh_all()
            self._tree.selection_set(node.node_id)
            self._tree.see(node.node_id)
            self._status_var.set(f"Добавлен узел {node.node_id} ({node.path}). Индекс обновлён.")
        except Exception as exc:
            messagebox.showerror("Ошибка добавления", str(exc))

    def _on_update_node(self) -> None:
        try:
            node_id = self._upd_id.get().strip()
            name = self._upd_name.get().strip() or None
            attrs_raw = self._upd_attrs.get().strip()
            attrs = _parse_kv_string(attrs_raw) if attrs_raw or self._upd_replace.get() else None
            node = self._engine.update_node(
                node_id,
                name=name,
                attributes=attrs,
                replace_attributes=self._upd_replace.get(),
            )
            self._refresh_all()
            self._tree.selection_set(node.node_id)
            self._tree.see(node.node_id)
            self._status_var.set(f"Обновлён узел {node.node_id}. Индекс синхронизирован.")
        except Exception as exc:
            messagebox.showerror("Ошибка обновления", str(exc))

    def _on_move_node(self) -> None:
        try:
            node_id = self._mod_id.get().strip()
            new_parent = self._mod_new_parent.get().strip() or None
            node = self._engine.move_node(node_id, new_parent)
            self._refresh_all()
            self._tree.selection_set(node.node_id)
            self._tree.see(node.node_id)
            self._status_var.set(f"Узел {node.node_id} перемещён в {node.path}. Индекс обновлён.")
        except Exception as exc:
            messagebox.showerror("Ошибка перемещения", str(exc))

    def _on_delete_node(self) -> None:
        node_id = self._mod_id.get().strip()
        if not node_id:
            return
        if not messagebox.askyesno(
            "Подтверждение удаления",
            f"Удалить узел '{node_id}' вместе со всеми его потомками?",
        ):
            return
        try:
            removed = self._engine.delete_node(node_id, recursive=True)
            self._refresh_all()
            self._show_node_details(None)
            self._status_var.set(f"Удалено узлов: {len(removed)}. Индекс обновлён.")
        except Exception as exc:
            messagebox.showerror("Ошибка удаления", str(exc))

    def _on_run_benchmark(self) -> None:
        try:
            if self._bench_source.get() == "current":
                target_db = self._db
            else:
                target_db = generate_synthetic_tree(
                    branching=self._bench_branching.get(),
                    max_depth=self._bench_depth.get(),
                    seed=42,
                )

            stats, comps = run_benchmark_suite(target_db, iterations=self._bench_iters.get())
            self._bench_summary.set(
                f"БД: {stats.node_count} узлов | Макс. глубина: {stats.max_depth} | "
                f"Построение индекса: {stats.build_time_ms:.3f} мс"
            )
            self._bench_tree.delete(*self._bench_tree.get_children())
            for item in comps:
                self._bench_tree.insert(
                    "",
                    tk.END,
                    values=(
                        item.scenario,
                        item.matched_count,
                        f"{item.indexed_ms:.4f}",
                        f"{item.unindexed_ms:.4f}",
                        item.indexed_scanned,
                        item.unindexed_scanned,
                        f"{item.speedup:.2f}x",
                        "Да" if item.results_equal else "Нет",
                    ),
                )
            self._status_var.set("Бенчмарк успешно завершён.")
        except Exception as exc:
            messagebox.showerror("Ошибка бенчмарка", str(exc))

    # --- Файловые операции ---

    def _on_open_db(self) -> None:
        path = filedialog.askopenfilename(
            title="Открыть иерархическую БД",
            filetypes=[("JSON / XML", "*.json *.xml"), ("Все файлы", "*.*")],
        )
        if not path:
            return
        try:
            self._load_file(Path(path))
        except Exception as exc:
            messagebox.showerror("Ошибка загрузки", str(exc))

    def _on_generate_dialog(self) -> None:
        dlg = tk.Toplevel(self)
        dlg.title("Генерация синтетического дерева")
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grab_set()

        b_var = tk.IntVar(value=3)
        d_var = tk.IntVar(value=4)
        ttk.Label(dlg, text="Ветвление (2–6):").grid(row=0, column=0, padx=10, pady=6, sticky=tk.W)
        ttk.Spinbox(dlg, from_=2, to=6, textvariable=b_var, width=8).grid(row=0, column=1, padx=10, pady=6)
        ttk.Label(dlg, text="Глубина (1–6):").grid(row=1, column=0, padx=10, pady=6, sticky=tk.W)
        ttk.Spinbox(dlg, from_=1, to=6, textvariable=d_var, width=8).grid(row=1, column=1, padx=10, pady=6)

        def apply() -> None:
            self._db = generate_synthetic_tree(branching=b_var.get(), max_depth=d_var.get())
            self._engine = HierarchicalIndexEngine(self._db)
            self._search = HierarchicalSearchEngine(self._engine)
            self._source_label = f"Синтетическое ({b_var.get()}^{d_var.get()})"
            self._refresh_all()
            self._status_var.set(f"Сгенерировано дерево: {len(self._db)} узлов")
            dlg.destroy()

        ttk.Button(dlg, text="Создать", command=apply).grid(
            row=2, column=0, columnspan=2, pady=(4, 10)
        )

    def _on_save_db(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Сохранить БД в JSON",
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
        )
        if not path:
            return
        try:
            save_to_json(self._db, path)
            self._status_var.set(f"БД сохранена: {path}")
        except Exception as exc:
            messagebox.showerror("Ошибка сохранения", str(exc))

    def _on_save_index(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Сохранить индекс",
            defaultextension=".idx.json",
            filetypes=[("Индекс JSON", "*.idx.json"), ("JSON", "*.json")],
        )
        if not path:
            return
        try:
            self._engine.save_index(path)
            self._status_var.set(f"Индекс сохранён: {path}")
        except Exception as exc:
            messagebox.showerror("Ошибка сохранения индекса", str(exc))

    def _on_load_index(self) -> None:
        path = filedialog.askopenfilename(
            title="Загрузить индекс",
            filetypes=[("Индекс JSON", "*.idx.json *.json"), ("Все файлы", "*.*")],
        )
        if not path:
            return
        try:
            self._engine.load_index(path)
            self._refresh_stats()
            self._status_var.set(f"Индекс загружен: {path}")
        except Exception as exc:
            messagebox.showerror("Ошибка загрузки индекса", str(exc))

    def _on_rebuild_index(self) -> None:
        stats = self._engine.build()
        self._refresh_stats()
        self._status_var.set(
            f"Индекс перестроен за {stats.build_time_ms:.3f} мс ({stats.node_count} узлов)"
        )


def launch_gui(initial_file: str | Path | None = None) -> int:
    app = HierarchicalIndexApp(initial_file=initial_file)
    app.mainloop()
    return 0
