"""Data model shared by the database and API backends."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

# Plex metadata_type constants
MOVIE = 1
SHOW = 2
SEASON = 3
EPISODE = 4


@dataclass
class MediaItem:
    """A movie or TV show surfaced by either the DB or the Plex HTTP API."""

    id: int
    title: str
    year: Optional[int]
    rating: Optional[float]           # Critic rating
    audience_rating: Optional[float]  # Audience rating
    added_at: datetime
    library_name: str
    library_id: int
    metadata_type: int                # MOVIE or SHOW
    size_bytes: int
    total_views: int
    last_viewed: Optional[datetime]
    file_path: Optional[str] = None
    guid: Optional[str] = None        # pipe-joined Plex + external GUIDs
    genres: list[str] = field(default_factory=list)

    # ---- derived properties -------------------------------------------------

    @property
    def best_rating(self) -> Optional[float]:
        """Prefer audience rating; fall back to critic rating."""
        return self.audience_rating if self.audience_rating else self.rating

    @property
    def size_gb(self) -> float:
        return self.size_bytes / (1024 ** 3)

    @property
    def tmdb_id(self) -> Optional[int]:
        if self.guid and "tmdb://" in self.guid:
            m = re.search(r"tmdb://(\d+)", self.guid)
            if m:
                return int(m.group(1))
        return None

    @property
    def tvdb_id(self) -> Optional[int]:
        if self.guid and "tvdb://" in self.guid:
            m = re.search(r"tvdb://(\d+)", self.guid)
            if m:
                return int(m.group(1))
        return None

    @property
    def imdb_id(self) -> Optional[str]:
        if self.guid and "imdb://" in self.guid:
            m = re.search(r"imdb://(tt\d+)", self.guid)
            if m:
                return m.group(1)
        return None

    @property
    def days_in_library(self) -> int:
        return (datetime.now() - self.added_at).days

    @property
    def days_since_watched(self) -> Optional[int]:
        if self.last_viewed:
            return (datetime.now() - self.last_viewed).days
        return None
