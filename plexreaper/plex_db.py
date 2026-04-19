"""Read-only Plex SQLite database backend.

This is usually faster than the HTTP API for large libraries, but it requires
a copy of the Plex database file. Plex writes aggressively to its DB — always
work on a *copy* rather than opening the live file.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Optional

from plexreaper.filters import partition_candidates
from plexreaper.models import MediaItem

# Plex library_sections.section_type codes
_SECTION_TYPE_MAP = {1: "movie", 2: "show", 8: "music", 13: "photo"}

# Plex tag_type codes
_TAG_TYPE_GENRE = 1
_TAG_TYPE_EXTERNAL_GUID = 314


class PlexDatabase:
    """Query a Plex SQLite database for media items and watch state."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        # Open read-only to be extra safe.
        self.conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> PlexDatabase:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # ---- library / account introspection -----------------------------------

    def get_libraries(self) -> list[dict]:
        cursor = self.conn.execute(
            "SELECT id, name, section_type FROM library_sections ORDER BY id"
        )
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "type": _SECTION_TYPE_MAP.get(row["section_type"], "other"),
            }
            for row in cursor.fetchall()
        ]

    def get_accounts(self) -> list[dict]:
        cursor = self.conn.execute("SELECT id, name FROM accounts WHERE name != ''")
        return [{"id": row["id"], "name": row["name"]} for row in cursor.fetchall()]

    # ---- bulk helpers ------------------------------------------------------

    def _get_genres(self) -> dict[int, list[str]]:
        cursor = self.conn.execute(
            """
            SELECT tg.metadata_item_id, GROUP_CONCAT(t.tag, '|') AS genres
            FROM taggings tg
            JOIN tags t ON t.id = tg.tag_id
            WHERE t.tag_type = ?
            GROUP BY tg.metadata_item_id
            """,
            (_TAG_TYPE_GENRE,),
        )
        return {
            row["metadata_item_id"]: row["genres"].split("|") if row["genres"] else []
            for row in cursor.fetchall()
        }

    def _get_external_guids(self) -> dict[int, str]:
        cursor = self.conn.execute(
            """
            SELECT tg.metadata_item_id, GROUP_CONCAT(t.tag, '|') AS guids
            FROM taggings tg
            JOIN tags t ON t.id = tg.tag_id
            WHERE t.tag_type = ?
            GROUP BY tg.metadata_item_id
            """,
            (_TAG_TYPE_EXTERNAL_GUID,),
        )
        return {row["metadata_item_id"]: row["guids"] or "" for row in cursor.fetchall()}

    def _get_view_counts(self) -> dict[str, dict]:
        cursor = self.conn.execute(
            """
            SELECT guid,
                   SUM(view_count) AS total_views,
                   MAX(last_viewed_at) AS last_viewed
            FROM metadata_item_settings
            WHERE view_count > 0
            GROUP BY guid
            """
        )
        return {
            row["guid"]: {
                "views": row["total_views"],
                "last_viewed": datetime.fromtimestamp(row["last_viewed"])
                if row["last_viewed"]
                else None,
            }
            for row in cursor.fetchall()
        }

    def _get_media_sizes(self) -> dict[int, int]:
        cursor = self.conn.execute(
            """
            SELECT mi.metadata_item_id, SUM(mp.size) AS total_size
            FROM media_items mi
            JOIN media_parts mp ON mp.media_item_id = mi.id
            WHERE mp.size IS NOT NULL
            GROUP BY mi.metadata_item_id
            """
        )
        return {row["metadata_item_id"]: row["total_size"] or 0 for row in cursor.fetchall()}

    def _get_file_paths(self) -> dict[int, str]:
        cursor = self.conn.execute(
            """
            SELECT mi.metadata_item_id, mp.file
            FROM media_items mi
            JOIN media_parts mp ON mp.media_item_id = mi.id
            GROUP BY mi.metadata_item_id
            """
        )
        return {row["metadata_item_id"]: row["file"] for row in cursor.fetchall() if row["file"]}

    # ---- main queries ------------------------------------------------------

    def get_movies(self, library_ids: Optional[list[int]] = None) -> list[MediaItem]:
        view_counts = self._get_view_counts()
        sizes = self._get_media_sizes()
        file_paths = self._get_file_paths()
        genres = self._get_genres()
        external_guids = self._get_external_guids()

        query = """
            SELECT m.id, m.title, m.year, m.rating, m.audience_rating, m.added_at, m.guid,
                   m.library_section_id, m.metadata_type, ls.name AS library_name
            FROM metadata_items m
            JOIN library_sections ls ON ls.id = m.library_section_id
            WHERE m.metadata_type = 1
        """
        params: tuple = ()
        if library_ids:
            placeholders = ",".join("?" * len(library_ids))
            query += f" AND m.library_section_id IN ({placeholders})"
            params = tuple(library_ids)

        cursor = self.conn.execute(query, params)
        movies: list[MediaItem] = []
        for row in cursor.fetchall():
            view_info = view_counts.get(row["guid"], {"views": 0, "last_viewed": None})
            combined_guid = row["guid"] or ""
            ext = external_guids.get(row["id"], "")
            if ext:
                combined_guid = f"{combined_guid}|{ext}"
            movies.append(
                MediaItem(
                    id=row["id"],
                    title=row["title"],
                    year=row["year"],
                    rating=row["rating"],
                    audience_rating=row["audience_rating"],
                    added_at=datetime.fromtimestamp(row["added_at"])
                    if row["added_at"]
                    else datetime.now(),
                    library_name=row["library_name"],
                    library_id=row["library_section_id"],
                    metadata_type=row["metadata_type"],
                    size_bytes=sizes.get(row["id"], 0),
                    total_views=view_info["views"],
                    last_viewed=view_info["last_viewed"],
                    file_path=file_paths.get(row["id"]),
                    guid=combined_guid,
                    genres=genres.get(row["id"], []),
                )
            )
        return movies

    def get_shows(self, library_ids: Optional[list[int]] = None) -> list[MediaItem]:
        genres = self._get_genres()
        external_guids = self._get_external_guids()

        # Episode view counts aggregated per show.
        cursor = self.conn.execute(
            """
            SELECT show.id AS show_id,
                   SUM(COALESCE(mis.view_count, 0)) AS total_views,
                   MAX(mis.last_viewed_at) AS last_viewed
            FROM metadata_items show
            LEFT JOIN metadata_items season
                ON season.parent_id = show.id AND season.metadata_type = 3
            LEFT JOIN metadata_items episode
                ON episode.parent_id = season.id AND episode.metadata_type = 4
            LEFT JOIN metadata_item_settings mis ON mis.guid = episode.guid
            WHERE show.metadata_type = 2
            GROUP BY show.id
            """
        )
        show_views = {
            row["show_id"]: {
                "views": row["total_views"] or 0,
                "last_viewed": datetime.fromtimestamp(row["last_viewed"])
                if row["last_viewed"]
                else None,
            }
            for row in cursor.fetchall()
        }

        # Total bytes per show.
        cursor = self.conn.execute(
            """
            SELECT show.id AS show_id, SUM(mp.size) AS total_size
            FROM metadata_items show
            LEFT JOIN metadata_items season
                ON season.parent_id = show.id AND season.metadata_type = 3
            LEFT JOIN metadata_items episode
                ON episode.parent_id = season.id AND episode.metadata_type = 4
            LEFT JOIN media_items mi ON mi.metadata_item_id = episode.id
            LEFT JOIN media_parts mp ON mp.media_item_id = mi.id
            WHERE show.metadata_type = 2
            GROUP BY show.id
            """
        )
        show_sizes = {row["show_id"]: row["total_size"] or 0 for row in cursor.fetchall()}

        # A representative file path for each show (first episode we see).
        cursor = self.conn.execute(
            """
            SELECT show.id AS show_id, mp.file
            FROM metadata_items show
            LEFT JOIN metadata_items season
                ON season.parent_id = show.id AND season.metadata_type = 3
            LEFT JOIN metadata_items episode
                ON episode.parent_id = season.id AND episode.metadata_type = 4
            LEFT JOIN media_items mi ON mi.metadata_item_id = episode.id
            LEFT JOIN media_parts mp ON mp.media_item_id = mi.id
            WHERE show.metadata_type = 2 AND mp.file IS NOT NULL
            GROUP BY show.id
            """
        )
        show_paths = {row["show_id"]: row["file"] for row in cursor.fetchall()}

        query = """
            SELECT m.id, m.title, m.year, m.rating, m.audience_rating, m.added_at, m.guid,
                   m.library_section_id, m.metadata_type, ls.name AS library_name
            FROM metadata_items m
            JOIN library_sections ls ON ls.id = m.library_section_id
            WHERE m.metadata_type = 2
        """
        params: tuple = ()
        if library_ids:
            placeholders = ",".join("?" * len(library_ids))
            query += f" AND m.library_section_id IN ({placeholders})"
            params = tuple(library_ids)

        cursor = self.conn.execute(query, params)
        shows: list[MediaItem] = []
        for row in cursor.fetchall():
            view_info = show_views.get(row["id"], {"views": 0, "last_viewed": None})
            combined_guid = row["guid"] or ""
            ext = external_guids.get(row["id"], "")
            if ext:
                combined_guid = f"{combined_guid}|{ext}"
            shows.append(
                MediaItem(
                    id=row["id"],
                    title=row["title"],
                    year=row["year"],
                    rating=row["rating"],
                    audience_rating=row["audience_rating"],
                    added_at=datetime.fromtimestamp(row["added_at"])
                    if row["added_at"]
                    else datetime.now(),
                    library_name=row["library_name"],
                    library_id=row["library_section_id"],
                    metadata_type=row["metadata_type"],
                    size_bytes=show_sizes.get(row["id"], 0),
                    total_views=view_info["views"],
                    last_viewed=view_info["last_viewed"],
                    file_path=show_paths.get(row["id"]),
                    guid=combined_guid,
                    genres=genres.get(row["id"], []),
                )
            )
        return shows

    # ---- high-level API ----------------------------------------------------

    def find_deletion_candidates(
        self,
        library_ids: Optional[list[int]] = None,
        *,
        min_days_old: int = 365,
        max_rating: Optional[float] = None,
        never_watched_only: bool = False,
        min_size_gb: float = 0.0,
        protected_genres: Optional[list[str]] = None,
        protected_title_patterns: Optional[list[str]] = None,
    ) -> dict:
        return partition_candidates(
            self.get_movies(library_ids),
            self.get_shows(library_ids),
            min_days_old=min_days_old,
            max_rating=max_rating,
            never_watched_only=never_watched_only,
            min_size_gb=min_size_gb,
            protected_genres=protected_genres,
            protected_title_patterns=protected_title_patterns,
        )
