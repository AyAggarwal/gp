# gpai

One product: a model, one agent loop, and typed tools over GP's own Postgres tables. The plan is the Notion page
"GPAI Redo: Platform Plan".

## Five primitives (the whole platform; no new abstraction until three apps need it)

- **Table**: a SQLModel class; Alembic migrates it (`alembic revision --autogenerate`). A new business noun is a new
  table, never a `kind` column with JSONB fields.
- **Tool**: one typed function, served as an API route and as an agent tool. Agents read and draft; only an approved
  review has an outside effect.
- **Function** (`runtime/functions.py`): prompt, tools, typed output; one DBOS workflow per call; leaves a `runs` row
  and a pending `reviews` row per draft.
- **Document** (`runtime/models.py`): every input stored once by hash; every quote points into one.
- **Review** (`runtime/reviews.py`): one decision on one draft. It is the action log, the label and the eval case.

DBOS only executes; history lives in `runs` and `reviews`. DBOS workflows that ended 30+ days ago are deleted nightly.

## Layout

`runtime/` (agent loop, functions, reviews, DBOS) · `gpai/models/` · `gpai/api/` · `gpai/apps/<app>/` ·
`gpai/ui/` (React + shadcn) · `migrations/` · `tests/` (real Postgres via pytest-postgresql).

## The lab

Coding tasks are typed rows (`gpai/models/tasks.py`) with blockers. `gpai lab` runs the coder (GLM, bubblewrap) on
each runnable task: scope guard, `make check` with one repair, then a code review in gpai. Approving it lands the
branch on main. Write tasks small: one behaviour, its files, its tests and what each asserts.

## Commands

`make check` is the gate (lint, types, dead code, UI types, tests). `make fast T=tests/...` while working.
`make ui` builds the UI. `gpai serve | lab | migrate | openapi`.

Rules: real Postgres in tests; no `type: ignore` or `noqa` without a reason; settings from `gpai.toml`, secrets from
files it names; fixtures stay synthetic.
