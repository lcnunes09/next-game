"""
factory-boy factories for creating test data.

Usage:
    from tests.factories import UserFactory, GameFactory, UserGameFactory

    user = UserFactory()
    game = GameFactory(name="Portal 2", genres=["Puzzle"])
    ug   = UserGameFactory(user=user, game=game, playtime_minutes=120)
"""
import factory
from datetime import datetime, timezone


class UserFactory(factory.Factory):
    class Meta:
        model = dict  # We use plain dicts; ORM objects are created via conftest helpers

    steam_id = factory.Sequence(lambda n: f"7656119800000{n:04d}")
    display_name = factory.Faker("user_name")
    avatar_url = factory.Faker("image_url")
    profile_url = factory.LazyAttribute(lambda o: f"https://steamcommunity.com/id/{o.display_name}")


class GameFactory(factory.Factory):
    class Meta:
        model = dict

    steam_appid = factory.Sequence(lambda n: 10000 + n)
    name = factory.Faker("catch_phrase")
    genres = factory.LazyFunction(lambda: ["Action", "Adventure"])
    themes = factory.LazyFunction(lambda: ["Fantasy", "Sci-fi"])
    game_modes = factory.LazyFunction(lambda: ["Single player"])
    developer = factory.Faker("company")
    publisher = factory.Faker("company")
    release_year = factory.Faker("year")
    igdb_rating = factory.Faker("pyfloat", min_value=40.0, max_value=99.0, right_digits=1)
    header_image = factory.Faker("image_url")


class UserGameFactory(factory.Factory):
    class Meta:
        model = dict

    playtime_minutes = 0
    playtime_2weeks = 0
    achievement_count = 0
    achievement_unlocked = 0
    achievement_score = 0.0
    status = "backlog"
    status_locked = False
    hidden = False
    is_favorite = False
    personal_rating = None
    notes = None


class ChatSessionFactory(factory.Factory):
    class Meta:
        model = dict

    id = factory.Faker("uuid4")
    title = factory.Faker("sentence", nb_words=4)
    messages = factory.LazyFunction(lambda: [])


class RecommendationFactory(factory.Factory):
    class Meta:
        model = dict

    steam_appid = factory.Sequence(lambda n: 20000 + n)
    name = factory.Faker("catch_phrase")
    score = factory.Faker("pyfloat", min_value=0.5, max_value=1.0, right_digits=4)
    als_score = 0.0
    content_score = factory.LazyAttribute(lambda o: o.score)
    explanation_text = None
    header_image = factory.Faker("image_url")
