"""HTTP API backend — use when you don't have filesystem access to the Plex DB."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Optional

from plexreaper.filters import partition_candidates
from plexreaper.models import MediaItem


class PlexAPIClient:
    """Minimal JSON client for the Plex HTTP API."""

    def __init__(self, base_url: str, token: str, timeout: int = 60) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._view_cache: Optional[dict] = None

    # ---- raw request -------------------------------------------------------

    def _request(self, endpoint: str) -> dict:
        url = f"{self.base_url}{endpoint}"
        sep = "&" if "?" in endpoint else "?"
        url = f"{url}{sep}X-Plex-Token={urllib.parse.quote(self.token, safe='')}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            print(f"Plex API error: {e.code} {e.reason}")
        except urllib.error.URLError as e:
            print(f"Plex connection error: {e.reason}")
        return {}

    def close(self) -> None:  # for interface symmetry with PlexDatabase
        pass

    def __enter__(self) -> PlexAPIClient:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # ---- auxiliary ---------------------------------------------------------

    def test_connection(self) -> bool:
        return bool(self._request("/").get("MediaContainer"))

    def get_libraries(self) -> list[dict]:
        result = self._request("/library/sections")
        sections = result.get("MediaContainer", {}).get("Directory", [])
        return [
            {"id": int(s["key"]), "name": s["title"], "type": s["type"]}
            for s in sections
        ]

    def _get_view_counts(self) -> dict:
        """Aggregate watch history → per-show and per-movie view stats."""
        if self._view_cache is not None:
            return self._view_cache

        print("Fetching watch history for view counts...")
        result = self._request("/status/sessions/history/all")
        items = result.get("MediaContainer", {}).get("Metadata", [])

        views: dict = {"shows": {}, "movies": {}}
        for item in items:
            kind = item.get("type")
            viewed_at = item.get("viewedAt")
            if kind == "episode":
                gp_key = item.get("grandparentKey", "").split("/")[-1]
                if not gp_key:
                    continue
                entry = views["shows"].setdefault(gp_key, {"views": 0, "last_viewed": None})
                entry["views"] += 1
                if viewed_at and (entry["last_viewed"] is None or viewed_at > entry["last_viewed"]):
                    entry["last_viewed"] = viewed_at
            elif kind == "movie":
                key = item.get("ratingKey")
                if not key:
                    continue
                entry = views["movies"].setdefault(str(key), {"views": 0, "last_viewed": None})
                entry["views"] += 1
                if viewed_at and (entry["last_viewed"] is None or viewed_at > entry["last_viewed"]):
                    entry["last_viewed"] = viewed_at

        print(f"  Found {len(views['shows'])} shows and {len(views['movies'])} movies with watch history")
        self._view_cache = views
        return views

    # ---- parsers -----------------------------------------------------------

    @staticmethod
    def _extract_guids(item: dict) -> str:
        guids: list[str] = []
        if item.get("guid"):
            guids.append(item["guid"])
        for g in item.get("Guid", []) or []:
            gid = g.get("id")
            if gid:
                guids.append(gid)
        return "|".join(guids)

    @staticmethod
    def _get_item_size(item: dict) -> int:
        total = 0
        for media in item.get("Media", []) or []:
            for part in media.get("Part", []) or []:
                total += part.get("size", 0) or 0
        return total

    @staticmethod
    def _get_file_path(item: dict) -> Optional[str]:
        for media in item.get("Media", []) or []:
            for part in media.get("Part", []) or []:
                if part.get("file"):
                    return part["file"]
        return None

    # ---- main queries ------------------------------------------------------

    def get_movies(self, library_ids: Optional[list[int]] = None) -> list[MediaItem]:
        libraries = self.get_libraries()
        view_data = self._get_view_counts()
        movies: list[MediaItem] = []

        for lib in libraries:
            if lib["type"] != "movie":
                continue
            if library_ids and lib["id"] not in library_ids:
                continue

            result = self._request(f"/library/sections/{lib['id']}/all?includeGuids=1")
            for item in result.get("MediaContainer", {}).get("Metadata", []) or []:
                rating_key = str(item.get("ratingKey", ""))
                stats = view_data["movies"].get(rating_key, {"views": 0, "last_viewed": None})

                added_at = (
                    datetime.fromtimestamp(item["addedAt"]) if item.get("addedAt") else datetime.now()
                )
                last_viewed = (
                    datetime.fromtimestamp(stats["last_viewed"]) if stats["last_viewed"] else None
                )

                movies.append(
                    MediaItem(
                        id=int(item.get("ratingKey", 0)),
                        title=item.get("title", "Unknown"),
                        year=item.get("year"),
                        rating=item.get("rating"),
                        audience_rating=item.get("audienceRating"),
                        added_at=added_at,
                        library_name=lib["name"],
                        library_id=lib["id"],
                        metadata_type=1,
                        size_bytes=self._get_item_size(item),
                        total_views=stats["views"],
                        last_viewed=last_viewed,
                        file_path=self._get_file_path(item),
                        guid=self._extract_guids(item),
                        genres=[g.get("tag", "") for g in item.get("Genre", []) or []],
                    )
                )
        return movies

    def get_shows(self, library_ids: Optional[list[int]] = None) -> list[MediaItem]:
        libraries = self.get_libraries()
        view_data = self._get_view_counts()
        shows: list[MediaItem] = []

        for lib in libraries:
            if lib["type"] != "show":
                continue
            if library_ids and lib["id"] not in library_ids:
                continue

            print(f"  Fetching shows from {lib['name']!r}...")
            result = self._request(f"/library/sections/{lib['id']}/all?includeGuids=1")
            for item in result.get("MediaContainer", {}).get("Metadata", []) or []:
                show_key = str(item.get("ratingKey", ""))
                stats = view_data["shows"].get(show_key, {"views": 0, "last_viewed": None})

                # Sum episode sizes — N calls per show, but Plex has no shortcut.
                total_size = 0
                leaves = self._request(f"/library/metadata/{show_key}/allLeaves")
                for ep in leaves.get("MediaContainer", {}).get("Metadata", []) or []:
                    total_size += self._get_item_size(ep)

                added_at = (
                    datetime.fromtimestamp(item["addedAt"]) if item.get("addedAt") else datetime.now()
                )
                last_viewed = (
                    datetime.fromtimestamp(stats["last_viewed"]) if stats["last_viewed"] else None
                )

                shows.append(
                    MediaItem(
                        id=int(show_key or 0),
                        title=item.get("title", "Unknown"),
                        year=item.get("year"),
                        rating=item.get("rating"),
                        audience_rating=item.get("audienceRating"),
                        added_at=added_at,
                        library_name=lib["name"],
                        library_id=lib["id"],
                        metadata_type=2,
                        size_bytes=total_size,
                        total_views=stats["views"],
                        last_viewed=last_viewed,
                        file_path=None,
                        guid=self._extract_guids(item),
                        genres=[g.get("tag", "") for g in item.get("Genre", []) or []],
                    )
                )
        return shows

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
