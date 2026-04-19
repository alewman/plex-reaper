# Repository conventions for GitHub Copilot

> This file mirrors [AGENTS.md](../AGENTS.md). Keep them in sync.

- **Python 3.9+.** Do NOT use `X | Y` union syntax or 3.10+ features in runtime code.
  Use `Optional[T]` / `Union[A, B]`. Ruff ignores `UP006/UP007/UP045` for this reason.
- **Zero runtime dependencies in core.** `PyYAML` and `python-dotenv` are optional extras.
  Don't add runtime deps without strong justification.
- **Layout:**
  - `filters.py` is pure (no I/O).
  - `plex_db.py`, `plex_api.py`, `arr.py` are I/O layers.
  - `cli.py` is a thin argparse dispatcher.
  - Both Plex backends expose the same `get_movies` / `get_shows` / `find_deletion_candidates`.
- **Security:**
  - Never commit secrets. Refuse changes that introduce real tokens, URLs, or DB dumps.
  - Plex DB is opened read-only (`sqlite:file:...?mode=ro`) — don't change that.
  - Don't log tokens, API keys, or authenticated URLs.
  - Destructive `*arr` paths must respect `--dry-run`.
- **Out of scope:** TUI/GUI/web UI, `plexapi` wrapping, persistent database,
  user accounts, built-in scheduling.
- **Testing:** tests must be offline (no network, no real Plex DB). Build
  `MediaItem` instances in-test. Run `pytest && ruff check plexreaper tests`
  before calling work done.

Full project context, commands, and rationale: see [AGENTS.md](../AGENTS.md).
