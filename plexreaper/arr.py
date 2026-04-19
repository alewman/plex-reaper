"""Radarr / Sonarr v3 API client."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Optional


class ArrClient:
    """Thin wrapper over Radarr/Sonarr v3 REST APIs."""

    def __init__(self, base_url: str, api_key: str, arr_type: str = "radarr", timeout: int = 30) -> None:
        if arr_type not in ("radarr", "sonarr"):
            raise ValueError(f"arr_type must be 'radarr' or 'sonarr', got {arr_type!r}")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.arr_type = arr_type
        self.timeout = timeout

    # ---- request -----------------------------------------------------------

    def _request(self, method: str, endpoint: str, data: Optional[dict] = None) -> dict:
        url = f"{self.base_url}/api/v3/{endpoint}"
        headers = {"X-Api-Key": self.api_key, "Content-Type": "application/json"}
        req = urllib.request.Request(url, headers=headers, method=method)
        if data is not None:
            req.data = json.dumps(data).encode("utf-8")

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                if 200 <= response.status < 300:
                    body = response.read().decode("utf-8")
                    if not body.strip():
                        return {"success": True}
                    return json.loads(body)
        except urllib.error.HTTPError as e:
            print(f"{self.arr_type} API error: {e.code} {e.reason}")
        except urllib.error.URLError as e:
            print(f"{self.arr_type} connection error: {e.reason}")
        return {}

    # ---- capabilities ------------------------------------------------------

    def test_connection(self) -> bool:
        return bool(self._request("GET", "system/status"))

    @property
    def _item_endpoint(self) -> str:
        return "movie" if self.arr_type == "radarr" else "series"

    def get_all_items(self) -> list[dict]:
        return self._request("GET", self._item_endpoint) or []

    def find_by_tmdb_id(self, tmdb_id: int) -> Optional[dict]:
        if self.arr_type != "radarr":
            return None
        results = self._request("GET", f"movie?tmdbId={tmdb_id}")
        if isinstance(results, list) and results:
            return results[0]
        return None

    def find_by_tvdb_id(self, tvdb_id: int) -> Optional[dict]:
        if self.arr_type != "sonarr":
            return None
        results = self._request("GET", f"series?tvdbId={tvdb_id}")
        if isinstance(results, list) and results:
            return results[0]
        return None

    def unmonitor(self, item_id: int) -> bool:
        item = self._request("GET", f"{self._item_endpoint}/{item_id}")
        if not item or "id" not in item:
            return False
        item["monitored"] = False
        if self.arr_type == "sonarr":
            for season in item.get("seasons", []) or []:
                season["monitored"] = False
        return bool(self._request("PUT", f"{self._item_endpoint}/{item_id}", item))

    def delete_files(self, item_id: int) -> bool:
        """Delete on-disk files but keep the *arr database entry."""
        if self.arr_type == "radarr":
            movie = self._request("GET", f"movie/{item_id}")
            if movie and movie.get("movieFile"):
                file_id = movie["movieFile"].get("id")
                if file_id:
                    self._request("DELETE", f"moviefile/{file_id}")
                    return True
            return False

        # Sonarr
        episodes = self._request("GET", f"episodefile?seriesId={item_id}")
        if isinstance(episodes, list) and episodes:
            for ep in episodes:
                if ep.get("id"):
                    self._request("DELETE", f"episodefile/{ep['id']}")
            return True
        return False

    def unmonitor_and_delete(self, item_id: int) -> tuple[bool, bool]:
        unmonitored = self.unmonitor(item_id)
        deleted = self.delete_files(item_id) if unmonitored else False
        return unmonitored, deleted
