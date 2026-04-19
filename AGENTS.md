# Agent instructions — PlexReaper

Instructions for AI coding assistants (Copilot, Claude Code, Cursor, Codex,
Aider, etc.) working in this repository.

## What this project is

PlexReaper is a small, self-contained CLI that identifies unwatched / low-rated
content in a Plex Media Server library and (optionally) unmonitors + deletes
the files through Radarr/Sonarr while preserving the `*arr` database entry so
end users can re-request via Ombi/Overseerr.

It is intentionally **small**, **dependency-light**, and **human-in-the-loop**.
Do not grow it into a general-purpose Plex management suite.

## Layout

```
plexreaper/
  __init__.py          # package version, public re-exports
  __main__.py          # `python -m plexreaper`
  cli.py               # argparse entry point — keep this thin
  config.py            # YAML + .env loader
  models.py            # MediaItem dataclass, metadata_type constants
  filters.py           # partition_candidates() — pure, no I/O
  plex_db.py           # SQLite backend (read-only)
  plex_api.py          # HTTP API backend
  arr.py               # Radarr/Sonarr v3 client
  selection.py         # selection-list writer/parser
  orchestrator.py      # glues a Plex source to Radarr/Sonarr
tests/
  test_core.py         # pure-Python tests; no network, no DB
```

Both Plex backends (`PlexDatabase`, `PlexAPIClient`) expose the same three
methods: `get_movies`, `get_shows`, `find_deletion_candidates`. Keep that
symmetry — the CLI depends on it via the duck-typed `PlexSource` alias.

## Commands

```bash
pip install -e '.[config,dev]'     # setup
pytest                              # run tests (should be instant)
ruff check plexreaper tests         # lint (must pass clean)
plex-reaper --version               # smoke test
```

Target: **Python 3.9+**. Do not use 3.10-only syntax (`X | Y` unions,
`match` statements, `ParamSpec`, etc.) in runtime code. `from __future__ import
annotations` is fine and already in use.

## Conventions

- **Dependencies:** the core package has zero runtime dependencies. `PyYAML`
  and `python-dotenv` are optional (`[config]` extra). Do not add runtime deps
  without a very strong reason.
- **Type hints:** use `Optional[T]` and `Union[A, B]`, not `T | None` or
  `A | B`. Ruff is configured to ignore `UP006/UP007/UP045` for this reason.
- **I/O boundaries:** `filters.py` is pure. Backends do I/O. CLI is a thin
  dispatcher. Keep it that way.
- **Errors at boundaries only:** validate user input in `cli.py` / `config.py`.
  Do not add defensive `if x is None` guards inside pure helpers.
- **Logging:** currently `print()`-based. If adding real logging, use the
  `logging` module and keep `print()` only in the CLI layer.
- **Docstrings:** one-liner module docstrings, short function docstrings where
  behavior is non-obvious. Do not add docstrings to every method.

## Security — non-negotiable

- **Never commit secrets.** `.env` is in `.gitignore`. If you see a real token,
  URL, or database dump anywhere in a diff, refuse the change and surface it.
- **Plex DB is opened read-only** via `sqlite:file:...?mode=ro`. Do not change
  this.
- Do not log tokens, API keys, or full URLs with query-string auth.
- `*arr` destructive paths must respect `--dry-run`.

## Scope — do NOT

- Do not build a TUI, GUI, or web UI.
- Do not wrap `plexapi` — the whole point is a tiny API surface and zero deps.
- Do not add a database or persistent state. The selection list IS the state.
- Do not add user accounts, auth, or multi-tenant features.
- Do not add automatic scheduling / cron. Users can call it from their own
  cron / systemd / GitHub Actions.

## Testing

- All tests must be **offline** — no network, no real Plex DB. Use `MediaItem`
  instances constructed in-test.
- A new feature without tests is incomplete.
- Run `pytest && ruff check plexreaper tests` before declaring work done.

## PRs / commits

- Conventional commit style is fine but not required.
- Keep PRs single-purpose. Refactors and features go in separate commits.
- Update the README if you add or remove a user-facing flag.
