"""Unit tests for discover catalog ingestion (services/igdb_catalog.py)."""
from datetime import datetime, timedelta, timezone

import pytest
from unittest.mock import AsyncMock, patch

from services.igdb_catalog import (
    NEW_RELEASE_INGEST_WINDOW_DAYS,
    NEW_RELEASE_PLATFORM_IDS,
    UPCOMING_RELEASE_INGEST_WINDOW_DAYS,
    _extract_steam_appid,
    _parse_catalog_game,
    _upsert_catalog_game,
    backfill_artwork_url,
    backfill_cover_url,
    backfill_platforms,
    backfill_version_parent,
    fetch_catalog_batch,
    fetch_new_releases_batch,
    fetch_upcoming_releases_batch,
    ingest_catalog,
    ingest_new_releases,
    ingest_upcoming_releases,
)
from tests.conftest import make_game


class TestExtractSteamAppid:
    def test_returns_steam_uid_when_external_game_source_is_1(self):
        assert _extract_steam_appid({"external_games": [{"uid": "12345", "external_game_source": 1}]}) == 12345

    def test_returns_none_when_no_steam(self):
        assert _extract_steam_appid({"external_games": [{"uid": "99", "external_game_source": 2}]}) is None

    def test_returns_none_when_empty_external_games(self):
        assert _extract_steam_appid({"external_games": []}) is None
        assert _extract_steam_appid({}) is None

    def test_first_steam_wins(self):
        assert _extract_steam_appid({
            "external_games": [
                {"uid": "111", "external_game_source": 2},
                {"uid": "222", "external_game_source": 1},
            ]
        }) == 222


class TestParseCatalogGame:
    def test_minimal(self):
        out = _parse_catalog_game({"id": 100, "name": "Foo"})
        assert out["igdb_id"] == 100
        assert out["name"] == "Foo"
        assert out["genres"] == []
        assert out["steam_appid"] is None

    def test_full_parsing(self):
        igdb = {
            "id": 200,
            "name": "Elden Ring",
            "summary": "A soulslike.",
            "genres": [{"name": "RPG"}, {"name": "Action"}],
            "themes": [{"name": "Dark Fantasy"}],
            "game_modes": [{"name": "Single player"}],
            "player_perspectives": [{"name": "Third person"}],
            "involved_companies": [
                {"developer": True, "company": {"name": "FromSoftware"}},
                {"publisher": True, "company": {"name": "Bandai"}},
            ],
            "rating": 95.5,
            "rating_count": 10000,
            "aggregated_rating": 92.0,
            "first_release_date": 1645689600,
            "external_games": [{"uid": "1245620", "external_game_source": 1}],
        }
        out = _parse_catalog_game(igdb)
        assert out["igdb_id"] == 200
        assert out["name"] == "Elden Ring"
        assert out["genres"] == ["RPG", "Action"]
        assert out["themes"] == ["Dark Fantasy"]
        assert out["developer"] == "FromSoftware"
        assert out["publisher"] == "Bandai"
        assert out["igdb_rating"] == 95.5
        assert out["release_year"] == 2022
        assert out["first_release_date"] == datetime.fromtimestamp(1645689600, tz=timezone.utc)
        assert out["steam_appid"] == 1245620
        assert "header_image" not in out

    def test_parses_igdb_status(self):
        """Relying on first_release_date alone can let a wrong/early IGDB
        date mislabel an unreleased game as "Released N days ago" — this
        is the cross-check field."""
        assert _parse_catalog_game({"id": 1, "name": "A", "status": 7})["igdb_status"] == 7

    def test_igdb_status_is_none_when_absent(self):
        assert _parse_catalog_game({"id": 1, "name": "A"})["igdb_status"] is None

    def test_first_release_date_none_when_missing(self):
        out = _parse_catalog_game({"id": 400, "name": "No Date"})
        assert out["first_release_date"] is None
        assert out["release_year"] is None

    def test_never_produces_a_header_image_key(self):
        """header_image must never be sourced from IGDB's cover art — it's
        portrait box art, not a landscape banner, and every consumer of
        header_image renders it with a blind landscape object-cover crop.
        Without this, a portrait cover lands in real landscape hero slots
        across Library and Discover alike."""
        igdb = {"id": 300, "name": "With Cover", "cover": {"url": "//images.igdb.com/igdb/image/upload/t_thumb/abc.jpg"}}
        out = _parse_catalog_game(igdb)
        assert "header_image" not in out

    def test_igdb_cover_url_from_cover(self):
        """Regression test: igdb_cover_url gives IGDB's portrait cover its
        own, correctly-typed home — GameCard's portrait grid (Library/
        Catalog) needs a real portrait fallback for non-Steam games, and
        header_image is landscape-only now (see the test above)."""
        igdb = {"id": 301, "name": "With Cover", "cover": {"url": "//images.igdb.com/igdb/image/upload/t_thumb/abc.jpg"}}
        out = _parse_catalog_game(igdb)
        assert out["igdb_cover_url"] == "https://images.igdb.com/igdb/image/upload/t_cover_big/abc.jpg"

    def test_igdb_cover_url_is_none_when_no_cover(self):
        out = _parse_catalog_game({"id": 309, "name": "No Cover"})
        assert out.get("igdb_cover_url") is None

    def test_igdb_artwork_url_from_artworks(self):
        igdb = {
            "id": 302, "name": "With Artwork",
            "artworks": [{"url": "//images.igdb.com/igdb/image/upload/t_thumb/wide.jpg", "width": 1920, "height": 1080}],
        }
        out = _parse_catalog_game(igdb)
        assert out["igdb_artwork_url"] == "https://images.igdb.com/igdb/image/upload/t_1080p/wide.jpg"
        assert out["igdb_artwork_width"] == 1920
        assert out["igdb_artwork_height"] == 1080
        assert out["igdb_artwork_candidates"] is None

    def test_no_artworks_is_none(self):
        igdb = {"id": 303, "name": "No Artwork"}
        out = _parse_catalog_game(igdb)
        assert out.get("igdb_artwork_url") is None

    def test_dlcs_and_expansions_are_combined_into_one_field(self):
        igdb = {"id": 304, "name": "Has DLC", "dlcs": [111, 222], "expansions": [333]}
        out = _parse_catalog_game(igdb)
        assert out["igdb_dlc_ids"] == [111, 222, 333]

    def test_only_dlcs_present(self):
        igdb = {"id": 305, "name": "DLC Only", "dlcs": [111]}
        out = _parse_catalog_game(igdb)
        assert out["igdb_dlc_ids"] == [111]

    def test_only_expansions_present(self):
        igdb = {"id": 306, "name": "Expansion Only", "expansions": [333]}
        out = _parse_catalog_game(igdb)
        assert out["igdb_dlc_ids"] == [333]

    def test_no_dlcs_or_expansions_is_none(self):
        igdb = {"id": 307, "name": "No DLC"}
        out = _parse_catalog_game(igdb)
        assert out.get("igdb_dlc_ids") is None

    def test_platforms_are_flattened_to_names(self):
        igdb = {
            "id": 308, "name": "Multi-Platform",
            "platforms": [{"id": 6, "name": "PC (Microsoft Windows)"}, {"id": 167, "name": "PlayStation 5"}],
        }
        out = _parse_catalog_game(igdb)
        assert out["igdb_platforms"] == ["PC (Microsoft Windows)", "PlayStation 5"]

    def test_no_platforms_is_empty_list(self):
        igdb = {"id": 310, "name": "No Platforms Listed"}
        out = _parse_catalog_game(igdb)
        assert out["igdb_platforms"] == []


class TestUpsertCatalogGame:
    def test_insert_new_by_igdb_id(self, db):
        parsed = {
            "igdb_id": 99999,
            "name": "Catalog Only",
            "steam_appid": None,
            "genres": ["Puzzle"],
            "themes": [],
            "game_modes": [],
            "player_perspectives": [],
            "developer": "Dev",
            "publisher": None,
            "release_year": 2020,
            "igdb_rating": 80.0,
            "igdb_rating_count": 100,
            "igdb_aggregated_rating": 78.0,
        }
        game = _upsert_catalog_game(db, parsed)
        assert game.id is not None
        assert game.igdb_id == 99999
        assert game.steam_appid is None
        assert game.name == "Catalog Only"
        assert game.igdb_enriched_at is not None

    def test_insert_new_persists_igdb_cover_url(self, db):
        parsed = {
            "igdb_id": 99997,
            "name": "Has Cover",
            "steam_appid": None,
            "genres": ["RPG"],
            "themes": [],
            "game_modes": [],
            "player_perspectives": [],
            "developer": None,
            "publisher": None,
            "release_year": 2022,
            "igdb_rating": None,
            "igdb_rating_count": None,
            "igdb_aggregated_rating": None,
            "igdb_cover_url": "https://images.igdb.com/igdb/image/upload/t_cover_big/xyz.jpg",
        }
        game = _upsert_catalog_game(db, parsed)
        assert game.igdb_cover_url == "https://images.igdb.com/igdb/image/upload/t_cover_big/xyz.jpg"

    def test_insert_new_persists_igdb_dlc_ids(self, db):
        parsed = {
            "igdb_id": 99998,
            "name": "Has DLC",
            "steam_appid": None,
            "genres": ["RPG"],
            "themes": [],
            "game_modes": [],
            "player_perspectives": [],
            "developer": None,
            "publisher": None,
            "release_year": 2022,
            "igdb_rating": None,
            "igdb_rating_count": None,
            "igdb_aggregated_rating": None,
            "igdb_dlc_ids": [111, 222],
        }
        game = _upsert_catalog_game(db, parsed)
        assert game.igdb_dlc_ids == [111, 222]

    def test_update_existing_sets_igdb_dlc_ids(self, db):
        from models import Game
        existing = Game(steam_appid=None, igdb_id=77776, name="Old Name", igdb_dlc_ids=None)
        db.add(existing)
        db.commit()
        db.refresh(existing)

        parsed = {
            "igdb_id": 77776,
            "name": "Old Name",
            "steam_appid": None,
            "genres": ["RPG"],
            "themes": [],
            "game_modes": [],
            "player_perspectives": [],
            "developer": None,
            "publisher": None,
            "release_year": 2022,
            "igdb_rating": None,
            "igdb_rating_count": None,
            "igdb_aggregated_rating": None,
            "igdb_dlc_ids": [333],
        }
        game = _upsert_catalog_game(db, parsed)
        assert game.igdb_dlc_ids == [333]

    def test_insert_new_persists_igdb_platforms(self, db):
        parsed = {
            "igdb_id": 99996,
            "name": "Multi-Platform Game",
            "steam_appid": None,
            "genres": ["RPG"],
            "themes": [],
            "game_modes": [],
            "player_perspectives": [],
            "developer": None,
            "publisher": None,
            "release_year": 2022,
            "igdb_rating": None,
            "igdb_rating_count": None,
            "igdb_aggregated_rating": None,
            "igdb_platforms": ["PC (Microsoft Windows)", "Xbox Series X|S"],
        }
        game = _upsert_catalog_game(db, parsed)
        assert game.igdb_platforms == ["PC (Microsoft Windows)", "Xbox Series X|S"]

    def test_update_existing_sets_igdb_platforms(self, db):
        from models import Game
        existing = Game(steam_appid=None, igdb_id=77775, name="Old Name", igdb_platforms=None)
        db.add(existing)
        db.commit()
        db.refresh(existing)

        parsed = {
            "igdb_id": 77775,
            "name": "Old Name",
            "steam_appid": None,
            "genres": ["RPG"],
            "themes": [],
            "game_modes": [],
            "player_perspectives": [],
            "developer": None,
            "publisher": None,
            "release_year": 2022,
            "igdb_rating": None,
            "igdb_rating_count": None,
            "igdb_aggregated_rating": None,
            "igdb_platforms": ["PlayStation 5"],
        }
        game = _upsert_catalog_game(db, parsed)
        assert game.igdb_platforms == ["PlayStation 5"]

    def test_update_existing_never_clobbers_a_real_header_image(self, db):
        """A weekly catalog re-ingest used to unconditionally overwrite
        header_image with
        parsed["header_image"] on every refresh — silently replacing a real
        Steam banner with IGDB's portrait cover on the very next ingest.
        Since _parse_catalog_game no longer produces a header_image key at
        all, the update loop (which only setattrs keys present in parsed)
        can never touch it again."""
        from models import Game
        existing = Game(
            steam_appid=570, igdb_id=77777, name="Real Banner",
            header_image="https://cdn.cloudflare.steamstatic.com/steam/apps/570/header.jpg",
        )
        db.add(existing)
        db.commit()
        db.refresh(existing)

        parsed = {
            "igdb_id": 77777,
            "name": "Real Banner",
            "steam_appid": 570,
            "genres": ["Action"],
            "themes": [],
            "game_modes": [],
            "player_perspectives": [],
            "developer": None,
            "publisher": None,
            "release_year": 2013,
            "igdb_rating": None,
            "igdb_rating_count": None,
            "igdb_aggregated_rating": None,
        }
        game = _upsert_catalog_game(db, parsed)
        assert game.header_image == "https://cdn.cloudflare.steamstatic.com/steam/apps/570/header.jpg"

    def test_insert_new_with_steam_appid(self, db):
        parsed = {
            "igdb_id": 88888,
            "name": "Steam Game",
            "steam_appid": 123456,
            "genres": ["Action"],
            "themes": [],
            "game_modes": [],
            "player_perspectives": [],
            "developer": None,
            "publisher": None,
            "release_year": 2021,
            "igdb_rating": 70.0,
            "igdb_rating_count": None,
            "igdb_aggregated_rating": None,
        }
        game = _upsert_catalog_game(db, parsed)
        assert game.steam_appid == 123456
        assert game.igdb_id == 88888

    def test_update_existing_by_igdb_id(self, db):
        from models import Game
        existing = Game(
            steam_appid=None,
            igdb_id=77777,
            name="Old Name",
            igdb_enriched_at=None,
        )
        db.add(existing)
        db.commit()
        db.refresh(existing)

        parsed = {
            "igdb_id": 77777,
            "name": "Updated Name",
            "steam_appid": None,
            "genres": ["RPG"],
            "themes": [],
            "game_modes": [],
            "player_perspectives": [],
            "developer": "Dev",
            "publisher": None,
            "release_year": 2022,
            "igdb_rating": 85.0,
            "igdb_rating_count": None,
            "igdb_aggregated_rating": None,
        }
        game = _upsert_catalog_game(db, parsed)
        assert game.id == existing.id
        assert game.name == "Updated Name"
        assert game.igdb_rating == 85.0
        assert game.igdb_enriched_at is not None


@pytest.mark.asyncio
class TestBackfillVersionParent:
    async def test_populates_version_parent_for_a_scoped_edition(self, db):
        game = make_game(db, steam_appid=1, igdb_id=113345, name="NieR:Automata - YoRHa Edition")
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = [{"id": 113345, "version_parent": 11208}]
            updated = await backfill_version_parent(db, game_ids=[game.id])

        assert updated == 1
        db.refresh(game)
        assert game.igdb_version_parent == 11208

    async def test_ignores_unenriched_and_unmatched_games(self, db):
        unmatched = make_game(db, steam_appid=2, igdb_id=None, name="Not Yet Matched")
        unenriched = make_game(db, steam_appid=3, igdb_id=555, name="Not Enriched", igdb_enriched_at=None)
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            updated = await backfill_version_parent(db, game_ids=[unmatched.id, unenriched.id])

        assert updated == 0
        mock_query.assert_not_called()

    async def test_batches_requests_past_the_igdb_page_size(self, db):
        games = [
            make_game(db, steam_appid=100 + i, igdb_id=1000 + i, name=f"Game {i}")
            for i in range(3)
        ]
        with patch("services.igdb_catalog.BATCH_SIZE", 2), \
             patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.side_effect = [
                [{"id": 1000, "version_parent": None}, {"id": 1001, "version_parent": None}],
                [{"id": 1002, "version_parent": None}],
            ]
            await backfill_version_parent(db, game_ids=[g.id for g in games])

        assert mock_query.call_count == 2


@pytest.mark.asyncio
class TestBackfillCoverUrl:
    """GameCard's portrait grid (Library/Catalog) needs igdb_cover_url for
    any non-Steam game, but the
    column didn't exist until 0063 — no amount of past enrichment
    populated it, so every already-matched row needs this targeted
    re-fetch, not just future ones."""

    async def test_populates_cover_url_for_a_matched_game(self, db):
        game = make_game(db, steam_appid=None, igdb_id=113345, name="Hollow Knight")
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = [{"id": 113345, "cover": {"url": "//images.igdb.com/igdb/image/upload/t_thumb/abc.jpg"}}]
            updated = await backfill_cover_url(db, game_ids=[game.id])

        assert updated == 1
        db.refresh(game)
        assert game.igdb_cover_url == "https://images.igdb.com/igdb/image/upload/t_cover_big/abc.jpg"

    async def test_ignores_unenriched_unmatched_and_already_populated_games(self, db):
        unmatched = make_game(db, steam_appid=2, igdb_id=None, name="Not Yet Matched")
        unenriched = make_game(db, steam_appid=3, igdb_id=555, name="Not Enriched", igdb_enriched_at=None)
        already_has_one = make_game(
            db, steam_appid=4, igdb_id=556, name="Already Has A Cover",
            igdb_cover_url="https://images.igdb.com/igdb/image/upload/t_cover_big/existing.jpg",
        )
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            updated = await backfill_cover_url(
                db, game_ids=[unmatched.id, unenriched.id, already_has_one.id],
            )

        assert updated == 0
        mock_query.assert_not_called()

    async def test_skips_a_game_igdb_has_no_cover_for(self, db):
        game = make_game(db, steam_appid=None, igdb_id=999, name="No Cover On IGDB")
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = [{"id": 999}]  # no "cover" key at all
            updated = await backfill_cover_url(db, game_ids=[game.id])

        assert updated == 0
        db.refresh(game)
        assert game.igdb_cover_url is None

    async def test_batches_requests_past_the_igdb_page_size(self, db):
        games = [
            make_game(db, steam_appid=100 + i, igdb_id=2000 + i, name=f"Game {i}")
            for i in range(3)
        ]
        with patch("services.igdb_catalog.BATCH_SIZE", 2), \
             patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.side_effect = [
                [{"id": 2000, "cover": {"url": "//images.igdb.com/igdb/image/upload/t_thumb/a.jpg"}},
                 {"id": 2001, "cover": {"url": "//images.igdb.com/igdb/image/upload/t_thumb/b.jpg"}}],
                [{"id": 2002, "cover": {"url": "//images.igdb.com/igdb/image/upload/t_thumb/c.jpg"}}],
            ]
            updated = await backfill_cover_url(db, game_ids=[g.id for g in games])

        assert mock_query.call_count == 2
        assert updated == 3


@pytest.mark.asyncio
class TestBackfillArtworkUrl:
    """select_artwork_candidates used to reject any candidate below a
    fixed metadata-width floor —
    IGDB's reported artworks.width does not reliably match what the
    t_1080p CDN transform actually serves ("Code Vein II: Mask of Idris"
    reports 1120x740 but serves a genuinely sharp 1635x1080), so the floor
    wrongly emptied igdb_artwork_url for real, good candidates. The
    selection bug is fixed; this repairs the rows it already touched."""

    async def test_populates_artwork_for_a_matched_game(self, db):
        game = make_game(db, steam_appid=None, igdb_id=113345, name="Code Vein II: Mask of Idris")
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = [{
                "id": 113345,
                "artworks": [{"url": "//images.igdb.com/igdb/image/upload/t_thumb/ar6gk4.jpg", "width": 1120, "height": 740}],
            }]
            updated = await backfill_artwork_url(db, game_ids=[game.id])

        assert updated == 1
        db.refresh(game)
        assert game.igdb_artwork_url == "https://images.igdb.com/igdb/image/upload/t_1080p/ar6gk4.jpg"
        assert game.igdb_artwork_width == 1120
        assert game.igdb_artwork_height == 740

    async def test_ignores_unenriched_unmatched_and_already_populated_games(self, db):
        unmatched = make_game(db, steam_appid=2, igdb_id=None, name="Not Yet Matched")
        unenriched = make_game(db, steam_appid=3, igdb_id=555, name="Not Enriched", igdb_enriched_at=None)
        already_has_one = make_game(
            db, steam_appid=4, igdb_id=556, name="Already Has Artwork",
            igdb_artwork_url="https://images.igdb.com/igdb/image/upload/t_1080p/existing.jpg",
        )
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            updated = await backfill_artwork_url(
                db, game_ids=[unmatched.id, unenriched.id, already_has_one.id],
            )

        assert updated == 0
        mock_query.assert_not_called()

    async def test_skips_a_game_with_no_landscape_artwork_on_igdb(self, db):
        game = make_game(db, steam_appid=None, igdb_id=999, name="No Landscape Artwork")
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = [{"id": 999, "artworks": [{"url": "//images.igdb.com/igdb/image/upload/t_thumb/portrait.jpg", "width": 800, "height": 1200}]}]
            updated = await backfill_artwork_url(db, game_ids=[game.id])

        assert updated == 0
        db.refresh(game)
        assert game.igdb_artwork_url is None

    async def test_batches_requests_past_the_igdb_page_size(self, db):
        games = [
            make_game(db, steam_appid=100 + i, igdb_id=3000 + i, name=f"Game {i}")
            for i in range(3)
        ]
        with patch("services.igdb_catalog.BATCH_SIZE", 2), \
             patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.side_effect = [
                [{"id": 3000, "artworks": [{"url": "//images.igdb.com/igdb/image/upload/t_thumb/a.jpg", "width": 1920, "height": 1080}]},
                 {"id": 3001, "artworks": [{"url": "//images.igdb.com/igdb/image/upload/t_thumb/b.jpg", "width": 1920, "height": 1080}]}],
                [{"id": 3002, "artworks": [{"url": "//images.igdb.com/igdb/image/upload/t_thumb/c.jpg", "width": 1920, "height": 1080}]}],
            ]
            updated = await backfill_artwork_url(db, game_ids=[g.id for g in games])

        assert mock_query.call_count == 2
        assert updated == 3


@pytest.mark.asyncio
class TestBackfillPlatforms:
    """igdb_platforms didn't exist on any past enrichment/ingest call — no
    amount of prior matching populated it, so every already-matched row
    needs this targeted re-fetch, same shape as backfill_cover_url."""

    async def test_populates_platforms_for_a_matched_game(self, db):
        game = make_game(db, steam_appid=None, igdb_id=113345, name="Hollow Knight")
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = [{
                "id": 113345,
                "platforms": [{"id": 6, "name": "PC (Microsoft Windows)"}, {"id": 130, "name": "Nintendo Switch"}],
            }]
            updated = await backfill_platforms(db, game_ids=[game.id])

        assert updated == 1
        db.refresh(game)
        assert game.igdb_platforms == ["PC (Microsoft Windows)", "Nintendo Switch"]

    async def test_ignores_unenriched_unmatched_and_already_populated_games(self, db):
        unmatched = make_game(db, steam_appid=2, igdb_id=None, name="Not Yet Matched")
        unenriched = make_game(db, steam_appid=3, igdb_id=555, name="Not Enriched", igdb_enriched_at=None)
        already_has_one = make_game(
            db, steam_appid=4, igdb_id=556, name="Already Has Platforms",
            igdb_platforms=["PC (Microsoft Windows)"],
        )
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            updated = await backfill_platforms(
                db, game_ids=[unmatched.id, unenriched.id, already_has_one.id],
            )

        assert updated == 0
        mock_query.assert_not_called()

    async def test_a_game_igdb_has_no_platforms_for_gets_an_empty_list_not_left_null(self, db):
        game = make_game(db, steam_appid=None, igdb_id=999, name="No Platforms On IGDB")
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = [{"id": 999}]  # no "platforms" key at all
            updated = await backfill_platforms(db, game_ids=[game.id])

        assert updated == 1
        db.refresh(game)
        assert game.igdb_platforms == []

    async def test_batches_requests_past_the_igdb_page_size(self, db):
        games = [
            make_game(db, steam_appid=100 + i, igdb_id=4000 + i, name=f"Game {i}")
            for i in range(3)
        ]
        with patch("services.igdb_catalog.BATCH_SIZE", 2), \
             patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.side_effect = [
                [{"id": 4000, "platforms": [{"id": 6, "name": "PC (Microsoft Windows)"}]},
                 {"id": 4001, "platforms": [{"id": 167, "name": "PlayStation 5"}]}],
                [{"id": 4002, "platforms": [{"id": 169, "name": "Xbox Series X|S"}]}],
            ]
            updated = await backfill_platforms(db, game_ids=[g.id for g in games])

        assert mock_query.call_count == 2
        assert updated == 3


@pytest.mark.asyncio
class TestFetchCatalogBatch:
    async def test_calls_igdb_query_with_offset_limit(self):
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = [{"id": 1, "name": "A"}]
            result = await fetch_catalog_batch(100, 50)
            assert result == [{"id": 1, "name": "A"}]
            call_args = mock_query.call_args
            assert call_args[0][0] == "games"
            assert "cover" in call_args[0][1]
            assert "platforms.name" in call_args[0][1]
            assert "offset 100" in call_args[0][1]
            assert "limit 50" in call_args[0][1]

    async def test_returns_empty_list_on_non_list_response(self):
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = None
            result = await fetch_catalog_batch(0, 500)
            assert result == []

    async def test_query_applies_a_rating_count_floor(self):
        """Sorting by rating alone let a handful of high-rating/low-vote
        outliers (e.g. a 98/100 from 2 ratings) crowd out broadly-
        validated games in the discover pool — matching the same floor
        the existing (if unused) _fetch_master_batch already applies."""
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = []
            await fetch_catalog_batch(0, 50)
            query = mock_query.call_args[0][1]
            assert "rating_count >= 10" in query

    async def test_query_requests_dlcs_and_expansions(self):
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = []
            await fetch_catalog_batch(0, 50)
            query = mock_query.call_args[0][1]
            assert "dlcs" in query
            assert "expansions" in query


@pytest.mark.asyncio
class TestFetchNewReleasesBatch:
    async def test_calls_igdb_query_with_offset_limit(self):
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = [{"id": 1, "name": "A"}]
            result = await fetch_new_releases_batch(0, 50)
            assert result == [{"id": 1, "name": "A"}]
            call_args = mock_query.call_args
            assert call_args[0][0] == "games"
            assert "platforms.name" in call_args[0][1]
            assert "offset 0" in call_args[0][1]
            assert "limit 50" in call_args[0][1]

    async def test_returns_empty_list_on_non_list_response(self):
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = None
            result = await fetch_new_releases_batch(0, 400)
            assert result == []

    async def test_query_has_no_rating_count_floor(self):
        """The whole point of this path is to reach games that can't have
        cleared the normal catalog ingest's rating_count >= 10 floor yet.
        rating_count is still fetched as a field (useful data once
        available), just never gated on in the WHERE clause."""
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = []
            await fetch_new_releases_batch(0, 50)
            query = mock_query.call_args[0][1]
            assert "rating_count >=" not in query
            assert "rating != null" not in query

    async def test_query_bounds_the_release_date_both_ways(self):
        now = datetime(2026, 9, 1, tzinfo=timezone.utc)
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = []
            await fetch_new_releases_batch(0, 50, now=now)
            query = mock_query.call_args[0][1]
            expected_lower = int((now - timedelta(days=NEW_RELEASE_INGEST_WINDOW_DAYS)).timestamp())
            expected_upper = int(now.timestamp())
            assert f"first_release_date >= {expected_lower}" in query
            assert f"first_release_date <= {expected_upper}" in query

    async def test_query_filters_by_supported_platforms(self):
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = []
            await fetch_new_releases_batch(0, 50)
            query = mock_query.call_args[0][1]
            platform_ids = ",".join(str(p) for p in NEW_RELEASE_PLATFORM_IDS)
            assert f"platforms = ({platform_ids})" in query

    async def test_query_requires_genres_and_sorts_by_follows(self):
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = []
            await fetch_new_releases_batch(0, 50)
            query = mock_query.call_args[0][1]
            assert "genres != null" in query
            assert "sort follows desc" in query

    async def test_query_fetches_status(self):
        """The release-status cross-check needs the field fetched at all —
        without this, igdb_status stays permanently null for every row this
        path ingests."""
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = []
            await fetch_new_releases_batch(0, 50)
            query = mock_query.call_args[0][1]
            assert "status" in query.split("where")[0]


@pytest.mark.asyncio
class TestIngestNewReleases:
    async def test_ingest_processes_batch_and_returns_count(self, db):
        batch_response = [
            {
                "id": 501,
                "name": "Brand New Game",
                "genres": [{"name": "Action"}],
                "themes": [],
                "game_modes": [],
                "player_perspectives": [],
                "involved_companies": [],
                "rating": None,
                "rating_count": None,
                "aggregated_rating": None,
                "first_release_date": 1735689600,
                "external_games": [],
            },
        ]
        with patch("services.igdb_catalog.fetch_new_releases_batch", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.side_effect = [batch_response, []]
            count = await ingest_new_releases(db, limit=10)
            assert count == 1
            from models import Game
            game = db.query(Game).filter(Game.igdb_id == 501).first()
            assert game is not None
            assert game.first_release_date == datetime.fromtimestamp(1735689600, tz=timezone.utc).replace(tzinfo=None)

    async def test_ingest_stops_at_empty_batch(self, db):
        with patch("services.igdb_catalog.fetch_new_releases_batch", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.return_value = []
            count = await ingest_new_releases(db, limit=500)
            assert count == 0
            mock_fetch.assert_called_once()

    async def test_ingest_respects_the_hard_cap_default(self, db):
        with patch("services.igdb_catalog.NEW_RELEASE_INGEST_CAP", 10), \
             patch("services.igdb_catalog.BATCH_SIZE", 10), \
             patch("services.igdb_catalog.fetch_new_releases_batch", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.return_value = []
            await ingest_new_releases(db)
            call_args = mock_fetch.call_args
            assert call_args[0][1] == 10  # batch_limit capped to NEW_RELEASE_INGEST_CAP


class TestFetchUpcomingReleasesBatch:
    """The mirror image of TestFetchNewReleasesBatch, bounded forward
    instead of back."""

    async def test_calls_igdb_query_with_offset_limit(self):
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = [{"id": 1, "name": "A"}]
            result = await fetch_upcoming_releases_batch(0, 50)
            assert result == [{"id": 1, "name": "A"}]
            call_args = mock_query.call_args
            assert call_args[0][0] == "games"
            assert "platforms.name" in call_args[0][1]
            assert "offset 0" in call_args[0][1]
            assert "limit 50" in call_args[0][1]

    async def test_returns_empty_list_on_non_list_response(self):
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = None
            result = await fetch_upcoming_releases_batch(0, 400)
            assert result == []

    async def test_query_bounds_the_release_date_forward_only(self):
        """Lower bound is 'now' (must not already be out); upper bound is
        the ingest window forward — the opposite direction from
        fetch_new_releases_batch's own bounds."""
        now = datetime(2026, 9, 1, tzinfo=timezone.utc)
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = []
            await fetch_upcoming_releases_batch(0, 50, now=now)
            query = mock_query.call_args[0][1]
            expected_lower = int(now.timestamp())
            expected_upper = int((now + timedelta(days=UPCOMING_RELEASE_INGEST_WINDOW_DAYS)).timestamp())
            assert f"first_release_date > {expected_lower}" in query
            assert f"first_release_date <= {expected_upper}" in query

    async def test_query_filters_by_supported_platforms(self):
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = []
            await fetch_upcoming_releases_batch(0, 50)
            query = mock_query.call_args[0][1]
            platform_ids = ",".join(str(p) for p in NEW_RELEASE_PLATFORM_IDS)
            assert f"platforms = ({platform_ids})" in query

    async def test_query_requires_genres_and_sorts_by_follows(self):
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = []
            await fetch_upcoming_releases_batch(0, 50)
            query = mock_query.call_args[0][1]
            assert "genres != null" in query
            assert "sort follows desc" in query

    async def test_query_fetches_status(self):
        with patch("api.igdb.igdb_query", new_callable=AsyncMock) as mock_query:
            mock_query.return_value = []
            await fetch_upcoming_releases_batch(0, 50)
            query = mock_query.call_args[0][1]
            assert "status" in query.split("where")[0]


class TestIngestUpcomingReleases:
    async def test_ingest_processes_batch_and_returns_count(self, db):
        batch_response = [
            {
                "id": 601,
                "name": "Not Out Yet",
                "genres": [{"name": "Action"}],
                "themes": [],
                "game_modes": [],
                "player_perspectives": [],
                "involved_companies": [],
                "rating": None,
                "rating_count": None,
                "aggregated_rating": None,
                "first_release_date": 1798761600,
                "external_games": [],
            },
        ]
        with patch("services.igdb_catalog.fetch_upcoming_releases_batch", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.side_effect = [batch_response, []]
            count = await ingest_upcoming_releases(db, limit=10)
            assert count == 1
            from models import Game
            game = db.query(Game).filter(Game.igdb_id == 601).first()
            assert game is not None
            assert game.first_release_date == datetime.fromtimestamp(1798761600, tz=timezone.utc).replace(tzinfo=None)

    async def test_ingest_stops_at_empty_batch(self, db):
        with patch("services.igdb_catalog.fetch_upcoming_releases_batch", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.return_value = []
            count = await ingest_upcoming_releases(db, limit=500)
            assert count == 0
            mock_fetch.assert_called_once()


@pytest.mark.asyncio
class TestIngestCatalog:
    async def test_ingest_processes_batch_and_returns_count(self, db):
        batch_response = [
            {
                "id": 101,
                "name": "Game One",
                "genres": [{"name": "Action"}],
                "themes": [],
                "game_modes": [],
                "player_perspectives": [],
                "involved_companies": [],
                "rating": 90.0,
                "rating_count": 100,
                "aggregated_rating": 88.0,
                "first_release_date": 1609459200,
                "external_games": [],
            },
            {
                "id": 102,
                "name": "Game Two",
                "genres": [],
                "themes": [],
                "game_modes": [],
                "player_perspectives": [],
                "involved_companies": [],
                "rating": 85.0,
                "rating_count": None,
                "aggregated_rating": None,
                "first_release_date": None,
                "external_games": [],
            },
        ]
        with patch("services.igdb_catalog.fetch_catalog_batch", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.side_effect = [batch_response, []]  # first call returns 2 games, second returns empty
            count = await ingest_catalog(db, limit=10)
            assert count == 2
            from models import Game
            assert db.query(Game).filter(Game.igdb_id == 101).count() == 1
            assert db.query(Game).filter(Game.igdb_id == 102).count() == 1

    async def test_ingest_stops_at_empty_batch(self, db):
        with patch("services.igdb_catalog.fetch_catalog_batch", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.return_value = []
            count = await ingest_catalog(db, limit=5000)
            assert count == 0
            mock_fetch.assert_called_once()
