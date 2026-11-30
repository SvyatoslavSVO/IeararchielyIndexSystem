# Система автоматического индексирования иерархических баз данных

Программный инструмент на Python для автоматического построения, инкрементального поддержания и использования многокомпонентных индексов в иерархических (древовидных) базах данных.

## Основные возможности

- **Автоматическое индексирование без ручного описания схемы:** при загрузке БД система автоматически строит три взаимосвязанных индекса:
  - `PathIndex` — префиксное дерево (Trie) и хэш-таблица по материализованным путям узлов (`/company/dept_it/...`);
  - `HierarchyIndex` — индекс отношений «предок–потомок» и уровней вложенности (`depth`);
  - `AttributeIndex` — инвертированный индекс по всем атрибутам узлов, именам и числовым значениям (с разделением типов `bool` и `int`).
- **Инкрементальное обновление:** операции добавления (`add`), изменения (`update`), перемещения поддерева (`move`) и удаления (`delete`) синхронно обновляют затронутые узлы в индексах без полной перестройки.
- **Сохранение и загрузка индекса:** сериализация построенного индекса в JSON с проверкой согласованности по числу узлов.
- **Гибкий поиск и сравнение производительности:** поиск по пути, префиксу пути, атрибуту, числовому диапазону, уровню вложенности, предкам/потомкам и комбинированным фильтрам в поддереве — с возможностью сравнить скорость и число проверенных узлов с индексом и без него.
- **Три режима интерфейса:** десктопный GUI (`tkinter`), однократные CLI-команды и интерактивная консоль (REPL).
- **Работа с разными форматами:** загрузка вложенного и плоского JSON, импорт XML, экспорт в JSON, генерация синтетических деревьев для нагрузочных тестов.

## Требования

- Python **3.10+** (протестировано на Python 3.14).
- Внешние зависимости не требуются — используется только стандартная библиотека Python.

## Структура проекта

```text
.
├── main.py                         # Точка входа CLI-приложения
├── LICENSE                         # Лицензия MIT
├── README.md                       # Документация проекта
├── data/
│   ├── organization.json           # Демонстрационная БД (организационная структура, 22 узла)
│   └── catalog.xml                 # Демонстрационная БД (каталог оборудования, 17 узлов)
├── src/
│   ├── core/
│   │   ├── models.py               # Модель Node и HierarchicalDatabase
│   │   └── parser.py               # Парсеры JSON/XML, экспорт, генератор деревьев
│   ├── index/
│   │   ├── structures.py           # PathIndex, HierarchyIndex, AttributeIndex
│   │   └── engine.py               # HierarchicalIndexEngine и статистика IndexStats
│   ├── search/
│   │   ├── query.py                # HierarchicalSearchEngine (с индексом и без него)
│   │   └── benchmark.py            # Сравнение производительности запросов
│   └── cli/
│       ├── app.py                  # Подкоманды CLI и интерактивный режим (REPL)
│       └── formatter.py            # Форматирование дерева, таблиц и результатов
└── tests/
    ├── test_models_and_parser.py   # Тесты модели БД и парсеров
    ├── test_index_engine.py        # Тесты индексации, инкрементальных операций и сериализации
    └── test_search_and_cli.py      # Тесты поиска, бенчмарков и CLI
```

## Установка и запуск (PowerShell)

Клонирование репозитория:

```powershell
git clone https://github.com/SvyatoslavSVO/IeararchielyIndexSystem.git
cd IeararchielyIndexSystem
```

Проверка справки по командам:

```powershell
python main.py --help
```

## Примеры использования

### 1. Просмотр структуры БД и статистики автоматического индекса

```powershell
python main.py inspect data/organization.json
python main.py inspect data/catalog.xml --max-depth 2
```

### 2. Поиск по индексу и сравнение с полным перебором

Поиск по точному пути:

```powershell
python main.py search data/organization.json --path /company/dept_it/team_backend/emp_101
```

Комбинированный поиск в поддереве с замером ускорения (`--compare`):

```powershell
python main.py search data/organization.json --root dept_it --attr grade=senior --compare --iterations 20
```

Поиск по числовому диапазону в XML-каталоге:

```powershell
python main.py search data/catalog.xml --range price:200000:600000 --compare
```

Поиск предков и потомков узла:

```powershell
python main.py search data/organization.json --ancestors emp_101
python main.py search data/organization.json --descendants dept_ops
```

### 3. Построение и повторное использование сохранённого индекса

```powershell
python main.py build-index data/catalog.xml -o catalog.idx.json
python main.py search data/catalog.xml --index-file catalog.idx.json --attr vendor=AstraTech
```

### 4. Сравнение производительности (бенчмарк)

На синтетическом дереве (ветвление 3, глубина 6 — 1093 узла):

```powershell
python main.py benchmark --branching 3 --depth 6 --iterations 20
```

На пользовательском файле БД:

```powershell
python main.py benchmark data/organization.json --iterations 50
```

### 5. Интерактивный режим (REPL)

```powershell
python main.py interactive data/organization.json
```

В интерактивном режиме доступны команды `tree`, `stats`, `path`, `prefix`, `attr`, `depth`, `ancestors`, `descendants`, `add`, `update`, `move`, `delete`, `mode index|scan`, `save-db`, `save-index`, `bench`, `help`, `exit`.

### 6. Графический интерфейс (GUI)

```powershell
python main.py gui
python main.py gui data/catalog.xml
```

Окно приложения включает дерево БД, карточку свойств узла, вкладки «Поиск и сравнение», «Редактирование» (с инкрементальным переиндексированием), «Бенчмарк» и «Статистика индекса».

## Запуск тестов

```powershell
python -m unittest discover -s tests -v
```

## Форматы входных данных

- **Вложенный JSON:** объект узла с полями `id`, `name`, `attributes` и массивом `children`.
- **Плоский JSON:** объект `{"nodes": [...]}` или массив объектов с полями `id`, `name`, `parent_id`, `attributes` (порядок записей может быть произвольным).
- **XML:** стандартное XML-дерево; атрибуты тегов (`id`, `name` и произвольные поля) и текстовое содержимое автоматически преобразуются в типизированные атрибуты узлов.

## Лицензия

Проект распространяется на условиях лицензии MIT. Подробности см. в файле [LICENSE](LICENSE).
