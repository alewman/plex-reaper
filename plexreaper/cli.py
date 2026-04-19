"""Command-line entry point: ``plexreaper``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Union

from plexreaper import __version__
from plexreaper.config import load_config
from plexreaper.orchestrator import CleanupOrchestrator
from plexreaper.plex_api import PlexAPIClient
from plexreaper.plex_db import PlexDatabase
from plexreaper.selection import parse_selection_file, write_selection_list

PlexSource = Union[PlexDatabase, PlexAPIClient]


def _make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="plex-reaper",
        description="Find and prune unwatched, low-rated content from your Plex library.",
    )
    parser.add_argument("--version", action="version", version=f"plex-reaper {__version__}")
    parser.add_argument(
        "database",
        nargs="?",
        default=None,
        help="Path to a copy of the Plex SQLite database (optional if --use-api).",
    )
    parser.add_argument(
        "--use-api",
        action="store_true",
        help="Use the Plex HTTP API instead of the database (requires PLEX_URL + PLEX_TOKEN).",
    )
    parser.add_argument("--config", "-c", type=str, help="Path to a YAML config file.")
    parser.add_argument(
        "--list-libraries",
        action="store_true",
        help="List all Plex library sections (and user accounts, in DB mode) and exit.",
    )
    parser.add_argument(
        "--libraries",
        "-l",
        type=str,
        help="Comma-separated library IDs to analyze. Default: all movie/show libraries.",
    )
    parser.add_argument("--min-days", type=int, default=365, help="Minimum days in library (default: 365).")
    parser.add_argument("--max-rating", type=float, help="Only include items rated at or below this.")
    parser.add_argument("--never-watched", action="store_true", help="Only include items with zero plays.")
    parser.add_argument("--min-size", type=float, default=0.0, help="Minimum size in GB.")
    parser.add_argument(
        "--exclude-genres",
        type=str,
        help='Comma-separated genres to protect, e.g. "Sport,Documentary".',
    )
    parser.add_argument("--selection-list", type=str, help="Write a selection list for manual review.")
    parser.add_argument(
        "--process-selection",
        type=str,
        help="Execute cleanup on items marked [X] in a selection list file.",
    )
    parser.add_argument(
        "--arr-cleanup",
        action="store_true",
        help="Run the automatic cleanup pipeline (requires --config or a .env with *arr keys).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview actions without making changes.")
    parser.add_argument(
        "--test-connections",
        action="store_true",
        help="Test Plex / Radarr / Sonarr connectivity and exit.",
    )
    return parser


def _open_source(args, config: dict) -> PlexSource:
    """Open either the DB or the HTTP API based on flags and config."""
    use_api = args.use_api or (config.get("PLEX_URL") and config.get("PLEX_TOKEN"))
    if use_api:
        print("Using Plex API...")
        return PlexAPIClient(config["PLEX_URL"], config["PLEX_TOKEN"])

    db_path = args.database or config.get("plex_database")
    if not db_path:
        print(
            "Error: no Plex data source configured. Pass a database path, use --use-api, "
            "or set plex_database in your config file.",
            file=sys.stderr,
        )
        sys.exit(2)
    print(f"Using database: {db_path}")
    return PlexDatabase(db_path)


def _parse_library_ids(raw: Optional[str]) -> Optional[list[int]]:
    if not raw:
        return None
    return [int(x.strip()) for x in raw.split(",") if x.strip()]


def _print_candidate_summary(results: dict) -> None:
    protected_count = len(results.get("protected", []))
    print(
        f"\nFound {len(results['movies'])} movies and {len(results['shows'])} shows matching criteria"
    )
    if protected_count:
        print(f"Protected from deletion: {protected_count} items (excluded by genre/title rules)")
    print()

    def _top(section: str, items: list) -> None:
        if not items:
            return
        label = "Movies" if section == "movies" else "Shows"
        print(f"Top 20 {label} by size:")
        for it in sorted(items, key=lambda x: x.size_bytes, reverse=True)[:20]:
            rating_str = f"{it.best_rating:.1f}" if it.best_rating else "N/A"
            genres_str = f" [{', '.join(it.genres[:3])}]" if it.genres else ""
            print(f"  [{it.library_name}] {it.title} ({it.year}) — {it.size_gb:.2f} GB, Rating: {rating_str}{genres_str}")

    _top("movies", results.get("movies", []))
    print()
    _top("shows", results.get("shows", []))


def _cmd_test_connections(config: dict) -> int:
    print("\nTesting connections...")
    if config.get("PLEX_URL") and config.get("PLEX_TOKEN"):
        client = PlexAPIClient(config["PLEX_URL"], config["PLEX_TOKEN"])
        ok = client.test_connection()
        libs = client.get_libraries() if ok else []
        print(f"  plex: {'✓ Connected — ' + str(len(libs)) + ' libraries' if ok else '✗ Failed'}")
    else:
        print("  plex: skipped (set PLEX_URL and PLEX_TOKEN to enable)")

    orchestrator = CleanupOrchestrator(config)
    for service, ok in orchestrator.test_connections().items():
        if service == "plex":
            continue
        print(f"  {service}: {'✓ Connected' if ok else '✗ Failed or not configured'}")
    return 0


def _cmd_process_selection(args, config: dict) -> int:
    path = Path(args.process_selection)
    if not path.exists():
        print(f"Error: selection file not found: {path}", file=sys.stderr)
        return 2

    print(f"\nParsing selection file: {path}")
    selected = parse_selection_file(path)
    print(
        f"Found {len(selected['movies'])} movies and {len(selected['shows'])} shows marked for deletion"
    )
    if not selected["movies"] and not selected["shows"]:
        print("No items selected. Mark items with [X] and try again.")
        return 0

    orchestrator = CleanupOrchestrator(config)
    action = config.get("cleanup_action", "unmonitor_and_delete")

    if args.dry_run:
        print("\n=== DRY RUN MODE ===\n")
    results = orchestrator.execute_from_selection(selected, dry_run=args.dry_run, action=action)

    if not args.dry_run:
        print("\nResults:")
        print(f"  Movies processed: {results['movies_processed']}")
        print(f"  Shows processed:  {results['shows_processed']}")
        print(f"  Space freed:      {results['space_freed_gb']:.2f} GB")
        if results["movies_failed"]:
            print(f"\nFailed movies ({len(results['movies_failed'])}):")
            for fail in results["movies_failed"][:10]:
                print(f"  - {fail}")
        if results["shows_failed"]:
            print(f"\nFailed shows ({len(results['shows_failed'])}):")
            for fail in results["shows_failed"][:10]:
                print(f"  - {fail}")
    return 0


def _cmd_arr_cleanup(args, config: dict) -> int:
    orchestrator = CleanupOrchestrator(config)
    candidates = orchestrator.find_cleanup_candidates(
        min_days=args.min_days,
        max_rating=args.max_rating,
        never_watched_only=args.never_watched,
        min_size_gb=args.min_size,
    )

    total_size = sum(m.size_gb for m in candidates["movies"]) + sum(
        s.size_gb for s in candidates["shows"]
    )
    print(
        f"\nFound {len(candidates['movies'])} movies and {len(candidates['shows'])} shows to clean up"
    )
    print(f"Protected from deletion: {len(candidates.get('protected', []))} items")
    print(f"Potential space to free: {total_size:.2f} GB\n")

    if args.dry_run:
        print("=== DRY RUN MODE ===\n")
    action = config.get("cleanup_action", "unmonitor_and_delete")
    results = orchestrator.execute_cleanup(candidates, dry_run=args.dry_run, action=action)

    if not args.dry_run:
        print("\nResults:")
        print(f"  Movies processed: {results['movies_processed']}")
        print(f"  Shows processed:  {results['shows_processed']}")
        print(f"  Space freed:      {results['space_freed_gb']:.2f} GB")
        if results["movies_failed"]:
            print(f"Failed movies: {len(results['movies_failed'])}")
        if results["shows_failed"]:
            print(f"Failed shows: {len(results['shows_failed'])}")
    return 0


def _cmd_selection_list(args, config: dict, protected_genres: Optional[list[str]]) -> int:
    library_ids = _parse_library_ids(args.libraries)
    source = _open_source(args, config)
    try:
        candidates = source.find_deletion_candidates(
            library_ids=library_ids,
            min_days_old=args.min_days,
            max_rating=args.max_rating,
            never_watched_only=args.never_watched,
            min_size_gb=args.min_size,
            protected_genres=protected_genres or config.get("protected_genres"),
            protected_title_patterns=config.get("protected_title_patterns"),
        )
        write_selection_list(args.selection_list, candidates, include_protected=True)
    finally:
        source.close()
    return 0


def _cmd_default(args, config: dict, protected_genres: Optional[list[str]]) -> int:
    library_ids = _parse_library_ids(args.libraries)
    source = _open_source(args, config)
    try:
        if args.list_libraries:
            print("\nLibrary sections:")
            print("-" * 50)
            for lib in source.get_libraries():
                print(f"  {lib['id']:3}: {lib['name']} ({lib['type']})")
            if isinstance(source, PlexDatabase):
                print("\nAccounts / users:")
                print("-" * 50)
                for acc in source.get_accounts():
                    print(f"  {acc['id']:10}: {acc['name']}")
            return 0

        results = source.find_deletion_candidates(
            library_ids=library_ids,
            min_days_old=args.min_days,
            max_rating=args.max_rating,
            never_watched_only=args.never_watched,
            min_size_gb=args.min_size,
            protected_genres=protected_genres,
            protected_title_patterns=config.get("protected_title_patterns"),
        )
        _print_candidate_summary(results)
    finally:
        source.close()
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = _make_parser()
    args = parser.parse_args(argv)

    protected_genres: Optional[list[str]] = None
    if args.exclude_genres:
        protected_genres = [g.strip() for g in args.exclude_genres.split(",") if g.strip()]

    config = load_config(args.config)

    if args.test_connections:
        return _cmd_test_connections(config)
    if args.process_selection:
        return _cmd_process_selection(args, config)
    if args.arr_cleanup:
        return _cmd_arr_cleanup(args, config)
    if args.selection_list:
        return _cmd_selection_list(args, config, protected_genres)
    return _cmd_default(args, config, protected_genres)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
