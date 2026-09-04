"""
The hourly artwork-validation batch.

Confirmed live: IGDB's own artworks field can hold a genuine, valid-JPEG,
200-OK image ("Chaos Warrior") that is nonetheless entirely solid black,
or real content crammed into a small corner of an otherwise-blank frame
("Hitherto: School of Swordcery and Shieldjuration") — no existing signal
(HTTP status, content-type, width/height) catches either, only a
pixel-level check does (services/image_validation.py).
"""
import pytest

import services.image_validation
from tasks.sync_tasks import validate_pending_artwork
from tests.conftest import make_game


@pytest.fixture
def validator(monkeypatch):
    """Stand in for the real fetch-and-decode call; records what it was
    asked to check."""
    seen = []

    def install(blank_urls):
        async def fake(url, **kwargs):
            seen.append(url)
            return url in blank_urls

        monkeypatch.setattr(services.image_validation, "is_likely_unusable_artwork", fake)
        return seen

    return install


class TestValidatePendingArtwork:
    async def test_nulls_out_a_blank_image(self, db, validator):
        game = make_game(
            db, steam_appid=1, name="Chaos Warrior",
            igdb_artwork_url="https://images.igdb.com/blank.jpg",
        )
        validator({"https://images.igdb.com/blank.jpg"})

        stats = await validate_pending_artwork(db)

        db.refresh(game)
        assert game.igdb_artwork_url is None
        assert game.igdb_artwork_validated_at is not None
        assert stats == {"processed": 1, "blanked": 1}

    async def test_leaves_a_real_image_untouched(self, db, validator):
        game = make_game(
            db, steam_appid=1, name="Real Game",
            igdb_artwork_url="https://images.igdb.com/real.jpg",
        )
        validator(set())  # nothing is flagged blank

        stats = await validate_pending_artwork(db)

        db.refresh(game)
        assert game.igdb_artwork_url == "https://images.igdb.com/real.jpg"
        assert game.igdb_artwork_validated_at is not None
        assert stats == {"processed": 1, "blanked": 0}

    async def test_skips_already_validated_games(self, db, validator):
        from datetime import datetime, timezone

        already_checked = make_game(
            db, steam_appid=1, name="Already Checked",
            igdb_artwork_url="https://images.igdb.com/checked.jpg",
        )
        already_checked.igdb_artwork_validated_at = datetime.now(timezone.utc)
        db.commit()
        seen = validator({"https://images.igdb.com/checked.jpg"})

        stats = await validate_pending_artwork(db)

        assert seen == []
        assert stats == {"processed": 0, "blanked": 0}
        db.refresh(already_checked)
        assert already_checked.igdb_artwork_url == "https://images.igdb.com/checked.jpg"

    async def test_skips_games_with_no_artwork_url(self, db, validator):
        make_game(db, steam_appid=1, name="No Artwork", igdb_artwork_url=None)
        seen = validator(set())

        stats = await validate_pending_artwork(db)

        assert seen == []
        assert stats == {"processed": 0, "blanked": 0}

    async def test_empty_when_nothing_to_validate(self, db, validator):
        validator(set())
        assert await validate_pending_artwork(db) == {"processed": 0, "blanked": 0}

    async def test_respects_batch_size(self, db, validator):
        for i in range(5):
            make_game(
                db, steam_appid=i, igdb_id=i, name=f"Game {i}",
                igdb_artwork_url=f"https://images.igdb.com/{i}.jpg",
            )
        seen = validator(set())

        stats = await validate_pending_artwork(db, batch_size=2)

        assert stats["processed"] == 2
        assert len(seen) == 2

    async def test_checks_multiple_games_concurrently_within_one_batch(self, db, validator):
        """Not a strict ordering test — just confirms every game in the
        batch actually gets checked, not just the first."""
        a = make_game(
            db, steam_appid=1, igdb_id=1, name="A",
            igdb_artwork_url="https://images.igdb.com/a.jpg",
        )
        b = make_game(
            db, steam_appid=2, igdb_id=2, name="B",
            igdb_artwork_url="https://images.igdb.com/b.jpg",
        )
        validator({"https://images.igdb.com/a.jpg"})

        await validate_pending_artwork(db)

        db.refresh(a)
        db.refresh(b)
        assert a.igdb_artwork_url is None
        assert b.igdb_artwork_url == "https://images.igdb.com/b.jpg"
