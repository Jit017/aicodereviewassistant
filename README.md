# AI Code Review Assistant

A full-stack **Python static analysis** tool: paste or upload Python source, get **automated feedback** on structure, common bugs, code smells, a **numeric quality score (0–100)**, and an **algorithmic complexity estimate** (e.g. O(n), O(n²)) derived from loop nesting. Results can be **stored in SQLite** and browsed via a **REST API** and a **simple web UI** (HTML + JavaScript).

**Repository:** [github.com/Jit017/aicodereviewassistant](https://github.com/Jit017/aicodereviewassistant)

---

## Table of contents

1. [Overview](#overview)
2. [Features](#features)
3. [Architecture](#architecture)
4. [Tech stack](#tech-stack)
5. [Project structure](#project-structure)
6. [Installation](#installation)
7. [Running locally](#running-locally)
8. [Configuration](#configuration)
9. [API reference](#api-reference)
10. [How analysis works](#how-analysis-works)
11. [Scoring and complexity](#scoring-and-complexity)
12. [Database schema](#database-schema)
13. [Security and privacy](#security-and-privacy)
14. [Limitations](#limitations)
15. [Contributing](#contributing)
16. [License](#license)

---

## Overview

This project targets **learning, demos, and lightweight reviews**: it parses Python with the standard library **`ast`** module (no execution of user code), walks the tree to collect metrics and issues, combines them into a score, and optionally persists each run to **SQLite** for history.

It is **not** a replacement for production-grade tooling (Ruff, pylint, mypy, Bandit, etc.) but demonstrates a clean **FastAPI** layout, **SQLAlchemy** persistence, and a **minimal frontend** served as static files.

---

## Features

| Area | What it does |
|------|----------------|
| **Input** | Paste code in the browser or upload a `.py` file. |
| **Structure** | Lists functions and classes (with line spans where available). |
| **Loops** | Measures **maximum loop nesting** (`for` / `while` / `async for`). |
| **Bugs / smells** | Flags unused imports, likely unused locals, unreachable code after `return`/`raise` in the same block, functions longer than 50 lines, bare `except`, `from m import *`, and long parameter lists. |
| **Score** | Single **0–100** score with a transparent penalty breakdown. |
| **Complexity hint** | Maps nesting depth to **O(1)**, **O(n)**, **O(n²)**, or **O(n^k)** (heuristic; assumes loops scale with input size). |
| **Persistence** | Each successful analysis is saved to SQLite (full source + JSON issues + score + timestamp). |
| **History** | `GET /analysis-history` and the UI show recent runs. |

---

## Architecture

```text
┌─────────────┐     HTTP/JSON      ┌──────────────┐
│  Browser    │ ◄────────────────► │   FastAPI    │
│ (HTML/JS)   │                    │   main.py    │
└─────────────┘                    └──────┬───────┘
                                        │
                    ┌───────────────────┼───────────────────┐
                    ▼                   ▼                   ▼
            ┌───────────────┐   ┌──────────────┐   ┌──────────────┐
            │ ast_analyzer  │   │ complexity_  │   │  SQLite via  │
            │ (AST walk)    │   │ checker      │   │  SQLAlchemy  │
            └───────────────┘   └──────────────┘   └──────────────┘
```

1. **Client** sends Python source to `POST /analyze-code`.
2. **`ast.parse`** builds an AST; visitors collect nesting, structure, and issues.
3. **`complexity_checker`** turns metrics into a score and a Big-O style label.
4. **ORM** writes a row to `analysis_results` and returns JSON to the client.

---

## Tech stack

| Layer | Technology |
|-------|------------|
| Runtime | Python 3.10+ |
| Web framework | [FastAPI](https://fastapi.tiangolo.com/) |
| Server | [Uvicorn](https://www.uvicorn.org/) |
| ORM / DB | [SQLAlchemy 2](https://www.sqlalchemy.org/) + **SQLite** |
| Validation | [Pydantic](https://docs.pydantic.dev/) v2 |
| Analysis | Standard library **`ast`** only (no third-party analyzers) |
| Frontend | Static **HTML** + **JavaScript** (no build step) |

---

## Project structure

```text
ai-code-review/
├── main.py                 # FastAPI app, routes, CORS, static UI
├── requirements.txt
├── README.md
├── LICENSE
├── .gitignore              # Excludes venv, DBs, caches, secrets
├── data/                   # SQLite file created at runtime (ignored by git)
│   └── .gitkeep
├── analyzer/
│   ├── ast_analyzer.py     # AST parsing, visitors, issue list
│   └── complexity_checker.py  # Score formula + O(n^k) label from nesting
├── database/
│   ├── models.py           # SQLAlchemy model: AnalysisResult
│   └── db.py               # Engine, session, init_db()
└── frontend/
    ├── index.html          # UI layout and styles
    └── script.js           # Fetch API, render score/issues/history
```

---

## Installation

Clone the repository and create a virtual environment (recommended):

```bash
git clone https://github.com/Jit017/aicodereviewassistant.git
cd aicodereviewassistant
python3 -m venv .venv
source .venv/bin/activate          # Linux / macOS
# .venv\Scripts\activate           # Windows
pip install --upgrade pip
pip install -r requirements.txt
```

---

## Running locally

**Option A — Uvicorn (recommended for development):**

```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

**Option B — Python entrypoint:**

```bash
python main.py
```

Then open:

| URL | Purpose |
|-----|---------|
| [http://127.0.0.1:8000](http://127.0.0.1:8000) | Web UI |
| [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) | OpenAPI (Swagger) |
| [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc) | ReDoc |

---

## Configuration

| Variable | Description |
|----------|-------------|
| `DATABASE_URL` | SQLAlchemy URL. Default: `sqlite:///.../data/app.db` under the project directory. Example override: `sqlite:////absolute/path/to/review.db` |

On first startup, the app creates the `data/` directory (if missing) and the SQLite file when the first analysis is saved.

---

## API reference

### `POST /analyze-code`

**Request body (JSON):**

```json
{
  "code": "def hello():\n    print('hi')\n"
}
```

**Success (200):** JSON including:

- `score` — float 0–100  
- `issues` — array of objects (`severity`, `category`, `message`, `line`, `suggestion`)  
- `suggestions` — deduplicated suggestion strings  
- `complexity_estimate` — `label`, `description`, `nesting_depth`  
- `score_breakdown` — penalties and `final_score`  
- `metrics` — counts (functions, classes, nesting, long functions, issue counts, etc.)

**Error (400):** Invalid Python syntax — `detail` includes parser information (`lineno`, `offset`, `text` when available).

Each successful call **persists** the full source text, score, and serialized issues to the database.

---

### `GET /analysis-history`

**Query parameters:**

| Name | Default | Max | Description |
|------|---------|-----|-------------|
| `limit` | 50 | 200 | Number of recent rows (newest first) |

**Response:** JSON array of objects with `id`, `score`, `issues`, `created_at`, `code_preview` (truncated source).

---

### `GET /health`

Returns `{"status": "ok"}` for load balancers and monitoring.

---

## How analysis works

1. **Parse** — `ast.parse(source)`; syntax errors are not caught silently.  
2. **Walk** — Collect function/class nodes, measure **loop nesting depth** with a dedicated visitor.  
3. **Imports** — Module-level imports are compared to **name loads** across the full module for a simple **unused import** check.  
4. **Locals** — Per function, a best-effort **assigned vs. used** check for simple names (underscore-prefixed names are skipped).  
5. **Unreachable code** — Within sequential statement lists (e.g. function body), statements after `return` or `raise` are flagged.  
6. **Smells** — e.g. bare `except`, star-imports, many parameters.  

No subprocess, no `exec`, no sandboxed VM — analysis is pure AST.

---

## Scoring and complexity

- **Quality score** combines caps on penalties for: loop nesting depth, number of “long” functions, **warning**-severity issues, and **informational** code-smell issues (so the same issue is not double-counted across categories).  
- **Big-O label** is **not** a formal complexity proof: it assumes nested loops each iterate over input-sized collections, so depth 1 → **O(n)**, depth 2 → **O(n²)**, etc.

---

## Database schema

Table **`analysis_results`**:

| Column | Type | Notes |
|--------|------|--------|
| `id` | INTEGER | Primary key, autoincrement |
| `code_text` | TEXT | Full submitted source |
| `score` | FLOAT | Final score |
| `issues` | TEXT | JSON array of issue objects |
| `created_at` | DATETIME | UTC timestamp |

The SQLite file under `data/` is **gitignored** — do not commit databases that may contain proprietary or private code.

---

## Security and privacy

- **Do not** commit `.env` files with secrets, local databases with sensitive code, or API keys.  
- This app **stores submitted code** in SQLite by design; run it only on trusted networks or disable persistence if you fork the project.  
- **CORS** is currently permissive (`allow_origins=["*"]`) for local demos — tighten for production (specific origins).  

---

## Limitations

- No **type checking** (mypy/pyright).  
- No **security** scanning (Bandit, etc.).  
- **Unused name** detection is heuristic (scopes, comprehensions, and dynamic `getattr` are imperfect).  
- **Complexity** is a nesting-based estimate, not real asymptotic analysis.  

For production repositories, combine this style of tool with established linters and CI gates.

---

## Contributing

Issues and pull requests are welcome. Please keep changes focused, match existing style, and avoid committing virtualenvs, databases, or editor junk (see `.gitignore`).

---

## License

This project is released under the [MIT License](LICENSE).
