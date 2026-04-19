"""Shared criteria-matching helpers used by both backends."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Optional

from plexreaper.models import MOVIE, SHOW, MediaItem


def _compile_patterns(patterns: Optional[Iterable[str]]) -> list[re.Pattern]:
    compiled: list[re.Pattern] = []
    for pattern in patterns or []:
        try:
            compiled.append(re.compile(pattern))
        except re.error as exc:
            # Surface bad user regex but keep running.
            print(f"Warning: invalid regex pattern {pattern!r}: {exc}")
    return compiled


def partition_candidates(
    movies: list[MediaItem],
    shows: list[MediaItem],
    *,
    min_days_old: int = 365,
    max_rating: Optional[float] = None,
    never_watched_only: bool = False,
    min_size_gb: float = 0.0,
    protected_genres: Optional[Iterable[str]] = None,
    protected_title_patterns: Optional[Iterable[str]] = None,
) -> dict:
    """Split items into deletion candidates vs. protected vs. rejected.

    Returns a dict with keys ``movies``, ``shows``, ``protected``.
    """
    compiled = _compile_patterns(protected_title_patterns)
    protected_genres_lower = {g.lower() for g in (protected_genres or [])}

    def is_protected(item: MediaItem) -> bool:
        if protected_genres_lower and any(
            g.lower() in protected_genres_lower for g in item.genres
        ):
            return True
        return any(p.search(item.title) for p in compiled)

    def matches_criteria(item: MediaItem) -> bool:
        if item.days_in_library < min_days_old:
            return False
        if (
            max_rating is not None
            and item.best_rating is not None
            and item.best_rating > max_rating
        ):
            return False
        if never_watched_only and item.total_views > 0:
            return False
        return item.size_gb >= min_size_gb

    movie_candidates: list[MediaItem] = []
    show_candidates: list[MediaItem] = []
    protected_items: list[MediaItem] = []

    for m in movies:
        if not matches_criteria(m):
            continue
        (protected_items if is_protected(m) else movie_candidates).append(m)

    for s in shows:
        if not matches_criteria(s):
            continue
        (protected_items if is_protected(s) else show_candidates).append(s)

    return {
        "movies": movie_candidates,
        "shows": show_candidates,
        "protected": protected_items,
    }


__all__ = ["partition_candidates", "MOVIE", "SHOW"]
