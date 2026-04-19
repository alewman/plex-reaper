"""Unit tests for filter logic and selection parsing (no network / DB required)."""

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from plexreaper.filters import partition_candidates
from plexreaper.models import MOVIE, SHOW, MediaItem
from plexreaper.selection import parse_selection_file, write_selection_list


def _item(
    *,
    id: int = 1,
    title: str = "Test",
    year: int = 2020,
    rating: float | None = 3.0,
    genres: list[str] | None = None,
    days_ago: int = 800,
    views: int = 0,
    size_gb: float = 5.0,
    metadata_type: int = MOVIE,
    guid: str = "com.plexapp.agents.imdb://tt1234567|tmdb://550",
) -> MediaItem:
    added_at = datetime.now() - timedelta(days=days_ago)
    return MediaItem(
        id=id,
        title=title,
        year=year,
        rating=rating,
        audience_rating=None,
        added_at=added_at,
        library_name="Movies",
        library_id=1,
        metadata_type=metadata_type,
        size_bytes=int(size_gb * (1024 ** 3)),
        total_views=views,
        last_viewed=None,
        guid=guid,
        genres=genres or [],
    )


class TestFilters:
    def test_min_days_excludes_new_items(self):
        new_movie = _item(id=1, days_ago=30)
        old_movie = _item(id=2, days_ago=800)
        result = partition_candidates([new_movie, old_movie], [], min_days_old=365)
        assert [m.id for m in result["movies"]] == [2]

    def test_max_rating_excludes_highly_rated(self):
        low = _item(id=1, rating=3.0)
        high = _item(id=2, rating=8.5)
        result = partition_candidates([low, high], [], max_rating=5.0)
        assert [m.id for m in result["movies"]] == [1]

    def test_never_watched_only(self):
        watched = _item(id=1, views=5)
        unwatched = _item(id=2, views=0)
        result = partition_candidates([watched, unwatched], [], never_watched_only=True)
        assert [m.id for m in result["movies"]] == [2]

    def test_min_size_filter(self):
        small = _item(id=1, size_gb=0.1)
        big = _item(id=2, size_gb=10.0)
        result = partition_candidates([small, big], [], min_size_gb=1.0)
        assert [m.id for m in result["movies"]] == [2]

    def test_protected_genres_case_insensitive(self):
        sport = _item(id=1, genres=["sport"])
        drama = _item(id=2, genres=["Drama"])
        result = partition_candidates([sport, drama], [], protected_genres=["Sport"])
        assert [m.id for m in result["movies"]] == [2]
        assert [p.id for p in result["protected"]] == [1]

    def test_protected_title_patterns(self):
        imax = _item(id=1, title="Big Movie IMAX Edition")
        normal = _item(id=2, title="Big Movie")
        result = partition_candidates(
            [imax, normal], [], protected_title_patterns=[r"(?i)\bIMAX\b"]
        )
        assert [m.id for m in result["movies"]] == [2]
        assert [p.id for p in result["protected"]] == [1]

    def test_invalid_regex_does_not_crash(self, capsys):
        item = _item(id=1)
        result = partition_candidates([item], [], protected_title_patterns=["[unclosed"])
        captured = capsys.readouterr()
        assert "invalid regex" in captured.out.lower()
        assert [m.id for m in result["movies"]] == [1]


class TestGuidParsing:
    def test_tmdb_id(self):
        m = _item(guid="plex://movie/x|tmdb://550|imdb://tt0137523")
        assert m.tmdb_id == 550

    def test_tvdb_id(self):
        m = _item(guid="plex://show/x|tvdb://12345")
        assert m.tvdb_id == 12345

    def test_imdb_id(self):
        m = _item(guid="imdb://tt0137523")
        assert m.imdb_id == "tt0137523"

    def test_missing_ids(self):
        m = _item(guid="")
        assert m.tmdb_id is None
        assert m.tvdb_id is None
        assert m.imdb_id is None


class TestSelectionRoundTrip:
    def test_write_and_parse(self, tmp_path: Path):
        movie = _item(id=1, title="Bad Movie", guid="tmdb://111")
        show = _item(id=2, title="Stale Show", metadata_type=SHOW, guid="tvdb://222")
        protected = _item(id=3, title="Sport Thing", genres=["Sport"])

        candidates = {"movies": [movie], "shows": [show], "protected": [protected]}
        out = tmp_path / "candidates.txt"
        write_selection_list(out, candidates)

        # Nothing marked yet.
        assert parse_selection_file(out) == {"movies": [], "shows": []}

        # Mark the movie and show, but also try marking the protected item —
        # protected items must still be ignored even if the user edits them.
        lines = out.read_text().splitlines()
        rewritten: list[str] = []
        for line in lines:
            if "Bad Movie" in line and line.startswith("[ ]") or "Stale Show" in line and line.startswith("[ ]"):
                line = "[X]" + line[3:]
            elif "Sport Thing" in line and line.startswith("[P]"):
                # Try (and fail) to override the protection flag.
                line = "[X]" + line[3:]
            rewritten.append(line)
        out.write_text("\n".join(rewritten) + "\n")

        parsed = parse_selection_file(out)
        assert [m["tmdb_id"] for m in parsed["movies"]] == [111]
        assert [s["tvdb_id"] for s in parsed["shows"]] == [222]
        # Protected block never contributes to selections.
        assert all(m.get("tmdb_id") != 3 for m in parsed["movies"])


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-v"]))
