"""Allow ``python -m plexreaper`` to invoke the CLI."""

from plexreaper.cli import main

raise SystemExit(main())
