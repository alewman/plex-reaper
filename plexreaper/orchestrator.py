"""High-level orchestration: Plex source + Radarr/Sonarr sinks."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from plexreaper.arr import ArrClient
from plexreaper.plex_db import PlexDatabase


class CleanupOrchestrator:
    """Drive the full cleanup workflow from a loaded config dict."""

    def __init__(self, config: dict) -> None:
        self.config = config
        self.plex_db = config.get("plex_database")
        self.radarr: Optional[ArrClient] = None
        self.sonarr: Optional[ArrClient] = None
        self.radarr_libraries: list[int] = []
        self.sonarr_libraries: list[int] = []

        radarr_cfg = config.get("radarr") or {}
        if radarr_cfg.get("api_key"):
            self.radarr = ArrClient(radarr_cfg["url"], radarr_cfg["api_key"], "radarr")
            self.radarr_libraries = list(radarr_cfg.get("library_ids", []) or [])

        sonarr_cfg = config.get("sonarr") or {}
        if sonarr_cfg.get("api_key"):
            self.sonarr = ArrClient(sonarr_cfg["url"], sonarr_cfg["api_key"], "sonarr")
            self.sonarr_libraries = list(sonarr_cfg.get("library_ids", []) or [])

        self.protected_genres = config.get("protected_genres", []) or []
        self.protected_patterns = config.get("protected_title_patterns", []) or []
        self.excluded_libraries = set(config.get("excluded_libraries", []) or [])

    # ---- connections -------------------------------------------------------

    def test_connections(self) -> dict:
        results = {"plex": False, "radarr": False, "sonarr": False}
        if self.plex_db and Path(self.plex_db).exists():
            results["plex"] = True
        if self.radarr:
            results["radarr"] = self.radarr.test_connection()
        if self.sonarr:
            results["sonarr"] = self.sonarr.test_connection()
        return results

    # ---- candidate search --------------------------------------------------

    def find_cleanup_candidates(
        self,
        *,
        min_days: int = 365,
        max_rating: Optional[float] = None,
        never_watched_only: bool = True,
        min_size_gb: float = 0.0,
    ) -> dict:
        if not self.plex_db:
            raise RuntimeError("plex_database not configured")

        all_libs: list[int] = [*self.radarr_libraries, *self.sonarr_libraries]
        lib_ids = [lid for lid in all_libs if lid not in self.excluded_libraries]

        with PlexDatabase(self.plex_db) as db:
            return db.find_deletion_candidates(
                library_ids=lib_ids or None,
                min_days_old=min_days,
                max_rating=max_rating,
                never_watched_only=never_watched_only,
                min_size_gb=min_size_gb,
                protected_genres=self.protected_genres,
                protected_title_patterns=self.protected_patterns,
            )

    # ---- execution ---------------------------------------------------------

    def _apply_action(self, client: ArrClient, arr_id: int, action: str) -> tuple[bool, bool]:
        if action == "unmonitor_and_delete":
            return client.unmonitor_and_delete(arr_id)
        if action == "unmonitor_only":
            return client.unmonitor(arr_id), False
        if action == "report_only":
            return True, False
        raise ValueError(f"Unknown action: {action!r}")

    def execute_cleanup(
        self,
        candidates: dict,
        *,
        dry_run: bool = True,
        action: str = "unmonitor_and_delete",
    ) -> dict:
        results = {
            "movies_processed": 0,
            "shows_processed": 0,
            "movies_failed": [],
            "shows_failed": [],
            "space_freed_gb": 0.0,
        }

        for movie in candidates.get("movies", []):
            if not (self.radarr and movie.tmdb_id):
                results["movies_failed"].append(f"{movie.title} (no Radarr/TMDB)")
                continue
            arr_item = self.radarr.find_by_tmdb_id(movie.tmdb_id)
            if not arr_item:
                results["movies_failed"].append(f"{movie.title} (not in Radarr)")
                continue

            if dry_run:
                print(f"[DRY-RUN] movie: {movie.title} ({movie.year}) — {movie.size_gb:.2f} GB")
                continue

            success, deleted = self._apply_action(self.radarr, arr_item["id"], action)
            if success:
                results["movies_processed"] += 1
                if deleted:
                    results["space_freed_gb"] += movie.size_gb
            else:
                results["movies_failed"].append(movie.title)

        for show in candidates.get("shows", []):
            if not (self.sonarr and show.tvdb_id):
                results["shows_failed"].append(f"{show.title} (no Sonarr/TVDB)")
                continue
            arr_item = self.sonarr.find_by_tvdb_id(show.tvdb_id)
            if not arr_item:
                results["shows_failed"].append(f"{show.title} (not in Sonarr)")
                continue

            if dry_run:
                print(f"[DRY-RUN] show: {show.title} ({show.year}) — {show.size_gb:.2f} GB")
                continue

            success, deleted = self._apply_action(self.sonarr, arr_item["id"], action)
            if success:
                results["shows_processed"] += 1
                if deleted:
                    results["space_freed_gb"] += show.size_gb
            else:
                results["shows_failed"].append(show.title)

        return results

    def execute_from_selection(
        self,
        selected: dict,
        *,
        dry_run: bool = True,
        action: str = "unmonitor_and_delete",
    ) -> dict:
        results = {
            "movies_processed": 0,
            "shows_processed": 0,
            "movies_failed": [],
            "shows_failed": [],
            "space_freed_gb": 0.0,
        }

        for sel in selected.get("movies", []):
            tmdb_id = sel.get("tmdb_id")
            if not (self.radarr and tmdb_id):
                results["movies_failed"].append(sel.get("line", "")[:80])
                continue
            arr_item = self.radarr.find_by_tmdb_id(tmdb_id)
            if not arr_item:
                results["movies_failed"].append(f"Not in Radarr: {sel.get('line', '')[:60]}")
                continue
            title = arr_item.get("title", "Unknown")
            size_gb = (arr_item.get("sizeOnDisk") or 0) / (1024 ** 3)

            if dry_run:
                print(f"[DRY-RUN] movie: {title} — {size_gb:.2f} GB")
                continue

            success, deleted = self._apply_action(self.radarr, arr_item["id"], action)
            if success:
                results["movies_processed"] += 1
                if deleted:
                    results["space_freed_gb"] += size_gb
            else:
                results["movies_failed"].append(title)

        for sel in selected.get("shows", []):
            tvdb_id = sel.get("tvdb_id")
            if not (self.sonarr and tvdb_id):
                results["shows_failed"].append(sel.get("line", "")[:80])
                continue
            arr_item = self.sonarr.find_by_tvdb_id(tvdb_id)
            if not arr_item:
                results["shows_failed"].append(f"Not in Sonarr: {sel.get('line', '')[:60]}")
                continue
            title = arr_item.get("title", "Unknown")
            stats = arr_item.get("statistics") or {}
            size_gb = (stats.get("sizeOnDisk") or 0) / (1024 ** 3)

            if dry_run:
                print(f"[DRY-RUN] show: {title} — {size_gb:.2f} GB")
                continue

            success, deleted = self._apply_action(self.sonarr, arr_item["id"], action)
            if success:
                results["shows_processed"] += 1
                if deleted:
                    results["space_freed_gb"] += size_gb
            else:
                results["shows_failed"].append(title)

        return results
