"""Selection-list format: write candidates to a text file, parse selections back."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Union

_HEADER_BAR = "=" * 90
_SUB_BAR = "-" * 90


def write_selection_list(
    output_path: Union[str, Path],
    candidates: dict,
    include_protected: bool = True,
) -> None:
    """Write a reviewable selection list. Users mark ``[X]`` to select."""
    movies = sorted(candidates.get("movies", []), key=lambda x: x.size_bytes, reverse=True)
    shows = sorted(candidates.get("shows", []), key=lambda x: x.size_bytes, reverse=True)
    protected = candidates.get("protected", []) if include_protected else []

    total_movie_size = sum(m.size_gb for m in movies)
    total_show_size = sum(s.size_gb for s in shows)

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(_HEADER_BAR + "\n")
        f.write("PLEXREAPER — SELECTION LIST\n")
        f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(_HEADER_BAR + "\n\n")
        f.write("INSTRUCTIONS:\n")
        f.write("  1. Review the items below.\n")
        f.write("  2. Change [ ] to [X] for items you want to DELETE.\n")
        f.write("  3. Save this file.\n")
        f.write("  4. Run: plex-reaper --process-selection <this_file>\n\n")
        f.write("FORMAT: [flag] | SIZE | RATING | TITLE (YEAR) | LIBRARY | GENRES | ID\n")
        f.write(_HEADER_BAR + "\n\n")

        f.write(f"MOVIES ({len(movies)} items, {total_movie_size:.2f} GB total)\n")
        f.write(_SUB_BAR + "\n")
        for m in movies:
            rating_str = f"{m.best_rating:.1f}" if m.best_rating else "N/A"
            genres_str = ", ".join(m.genres[:3]) if m.genres else "Unknown"
            ident = f"tmdb:{m.tmdb_id}" if m.tmdb_id else f"plex:{m.id}"
            f.write(
                f"[ ] | {m.size_gb:7.2f} GB | {rating_str:>4} | "
                f"{m.title} ({m.year or 'N/A'}) | {m.library_name} | {genres_str} | {ident}\n"
            )
        f.write("\n")

        f.write(f"TV SHOWS ({len(shows)} items, {total_show_size:.2f} GB total)\n")
        f.write(_SUB_BAR + "\n")
        for s in shows:
            rating_str = f"{s.best_rating:.1f}" if s.best_rating else "N/A"
            genres_str = ", ".join(s.genres[:3]) if s.genres else "Unknown"
            ident = f"tvdb:{s.tvdb_id}" if s.tvdb_id else f"plex:{s.id}"
            f.write(
                f"[ ] | {s.size_gb:7.2f} GB | {rating_str:>4} | "
                f"{s.title} ({s.year or 'N/A'}) | {s.library_name} | {genres_str} | {ident}\n"
            )
        f.write("\n")

        if protected:
            f.write(_HEADER_BAR + "\n")
            f.write(f"PROTECTED ITEMS (not eligible for deletion) — {len(protected)} items\n")
            f.write(_SUB_BAR + "\n")
            for item in sorted(protected, key=lambda x: x.size_bytes, reverse=True)[:50]:
                type_str = "Movie" if item.metadata_type == 1 else "Show"
                genres_str = ", ".join(item.genres[:3]) if item.genres else "Unknown"
                f.write(
                    f"[P] | {item.size_gb:7.2f} GB | {type_str:5} | "
                    f"{item.title} ({item.year or 'N/A'}) | {genres_str}\n"
                )

        f.write("\n" + _HEADER_BAR + "\n")
        f.write("END OF LIST\n")

    print(f"Selection list exported to: {output_path}")
    print(f"  Movies: {len(movies)} ({total_movie_size:.2f} GB)")
    print(f"  Shows: {len(shows)} ({total_show_size:.2f} GB)")
    if protected:
        print(f"  Protected: {len(protected)} (not selectable)")


def parse_selection_file(file_path: Union[str, Path]) -> dict:
    """Return the items the user has marked ``[X]`` (or ``[x]``).

    Items inside the PROTECTED block are ignored even if someone edits their
    flag — those are by definition off-limits.
    """
    selected: dict = {"movies": [], "shows": []}
    current_section: str | None = None

    with open(file_path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if line.startswith("MOVIES ("):
                current_section = "movies"
                continue
            if line.startswith("TV SHOWS ("):
                current_section = "shows"
                continue
            if line.startswith("PROTECTED ITEMS"):
                current_section = None
                continue

            # Bugfix from earlier version: precedence parens matter here.
            if current_section and (line.startswith("[X]") or line.startswith("[x]")):
                entry = {"line": line}
                if (m := re.search(r"tmdb:(\d+)", line)):
                    entry["tmdb_id"] = int(m.group(1))
                    selected["movies"].append(entry)
                elif (m := re.search(r"tvdb:(\d+)", line)):
                    entry["tvdb_id"] = int(m.group(1))
                    selected["shows"].append(entry)
                elif (m := re.search(r"plex:(\d+)", line)):
                    entry["plex_id"] = int(m.group(1))
                    selected[current_section].append(entry)

    return selected
