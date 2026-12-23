"""
Unit tests for Ollama LLM client (llm/ollama_client.py).

Tests:
- _resolve_model() - model fallback logic
- generate_explanation() - RAG-grounded recommendation explanations
- chat() - general gaming Q&A
- mood_search() - natural language game search
"""
import pytest
from unittest.mock import MagicMock, patch

from llm.ollama_client import (
    AiDisabled,
    CHAT_EMPTY_REPLY_MESSAGE,
    ChatModelError,
    _resolve_model,
    _strip_cross_attributed_sentences,
    _strip_taste_only_trait_claims,
    _check_numeric_claims,
    _mentions_game,
    generate_explanation,
    generate_grounded_explanation,
    GroundedExplanation,
    generate_continue_playing_nudge,
    chat,
    _check_chat_names,
    _check_chat_numbers,
    _trim_history,
    CHAT_SYSTEM_PROMPT,
    CHAT_NUM_CTX,
    mood_search,
    _parse_and_validate_mood_picks,
    improve_review_text,
    warm_model,
    model_status,
    FALLBACK_MODEL,
    SYSTEM_PROMPT,
)
from services.chat_grounding import GroundingContext
from services.completion import CompletionSignal


@pytest.fixture(autouse=True)
def _clear_model_resolution_cache():
    from llm import ollama_client

    ollama_client._resolved_model_cache.clear()
    yield
    ollama_client._resolved_model_cache.clear()


class TestResolveModel:
    def test_returns_configured_model_when_available(self) -> None:
        mock_client = MagicMock()
        mock_client.list.return_value = {
            "models": [
                {"model": "openhermes:latest"},
                {"model": "mistral:7b"},
            ]
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client.settings.ollama_model", "openhermes"):
                model = _resolve_model()
                assert model == "openhermes"

    def test_returns_fallback_when_configured_not_available(self) -> None:
        mock_client = MagicMock()
        mock_client.list.return_value = {
            "models": [
                {"model": "mistral:7b"},
            ]
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client.settings.ollama_model", "openhermes"):
                model = _resolve_model()
                assert model == FALLBACK_MODEL

    def test_returns_configured_when_client_fails(self) -> None:
        with patch("llm.ollama_client._get_client", side_effect=Exception("Connection failed")):
            with patch("llm.ollama_client.settings.ollama_model", "openhermes"):
                model = _resolve_model()
                assert model == "openhermes"

    def test_handles_model_with_tag(self) -> None:
        mock_client = MagicMock()
        mock_client.list.return_value = {
            "models": [
                {"model": "openhermes:latest"},
            ]
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client.settings.ollama_model", "openhermes:latest"):
                model = _resolve_model()
                assert model == "openhermes:latest"


def _ps(*models):
    """What ollama.Client.ps() returns: the models currently in memory."""
    return {"models": [{"model": name, "expires_at": expires} for name, expires in models]}


class TestModelStatus:
    """specs/model-lifecycle.md Phase 2: report whether the LLM is in memory
    without loading it, and never raise (the UI polls this)."""

    def test_loaded_when_resolved_model_is_in_memory(self) -> None:
        mock_client = MagicMock()
        mock_client.ps.return_value = _ps(("openhermes:latest", "2026-12-17T04:00:00Z"))
        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="openhermes"),
        ):
            status = model_status()
        assert status == {
            "state": "loaded",
            "model": "openhermes",
            "expires_at": "2026-12-17T04:00:00Z",
        }

    def test_unloaded_when_nothing_is_in_memory(self) -> None:
        mock_client = MagicMock()
        mock_client.ps.return_value = _ps()
        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="openhermes"),
        ):
            status = model_status()
        assert status == {"state": "unloaded", "model": "openhermes", "expires_at": None}

    def test_a_different_model_in_memory_counts_as_unloaded(self) -> None:
        mock_client = MagicMock()
        mock_client.ps.return_value = _ps(("mistral:7b", "2026-12-17T04:00:00Z"))
        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="openhermes"),
        ):
            assert model_status()["state"] == "unloaded"

    def test_explicit_tag_must_match(self) -> None:
        mock_client = MagicMock()
        mock_client.ps.return_value = _ps(("qwen2.5:7b-instruct", "x"))
        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="qwen2.5:7b-instruct"),
        ):
            assert model_status()["state"] == "loaded"

    def test_unavailable_when_ollama_is_down(self) -> None:
        mock_client = MagicMock()
        mock_client.ps.side_effect = ConnectionError("connection refused")
        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="openhermes"),
        ):
            status = model_status()
        assert status == {"state": "unavailable", "model": "openhermes", "expires_at": None}


class TestWarmModel:
    def test_skips_generate_when_already_loaded(self) -> None:
        mock_client = MagicMock()
        mock_client.ps.return_value = _ps(("qwen2.5:7b-instruct", "x"))
        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="qwen2.5:7b-instruct"),
        ):
            assert warm_model() is True
        mock_client.generate.assert_not_called()

    def test_calls_generate_with_resolved_model(self) -> None:
        mock_client = MagicMock()
        mock_client.ps.return_value = _ps()
        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="qwen2.5:7b-instruct"),
        ):
            assert warm_model() is True
            mock_client.generate.assert_called_once_with(
                model="qwen2.5:7b-instruct", prompt="", options={"num_predict": 1}
            )

    def test_returns_false_and_logs_on_failure(self, caplog) -> None:
        with patch("llm.ollama_client._get_client", side_effect=Exception("connection refused")):
            with caplog.at_level("WARNING"):
                assert warm_model() is False
            assert "ollama_warmup_failed" in caplog.text


class TestResolveModelCaching:
    """client.list() is a full round-trip to the Ollama server; a short
    TTL cache avoids paying it on every single generation call while still
    picking up a model swap within a few minutes."""

    def test_a_second_call_within_the_ttl_does_not_hit_the_server_again(self) -> None:
        mock_client = MagicMock()
        mock_client.list.return_value = {"models": [{"model": "openhermes:latest"}]}

        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client.settings.ollama_model", "openhermes"),
        ):
            first = _resolve_model()
            second = _resolve_model()

        assert first == second == "openhermes"
        mock_client.list.assert_called_once()

    def test_a_call_after_the_ttl_expires_resolves_again(self) -> None:
        from llm import ollama_client

        mock_client = MagicMock()
        mock_client.list.return_value = {"models": [{"model": "openhermes:latest"}]}

        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client.settings.ollama_model", "openhermes"),
        ):
            _resolve_model()
            # Simulate the TTL having elapsed without a real sleep.
            ollama_client._resolved_model_cache["resolved_at"] -= (
                ollama_client._MODEL_RESOLUTION_CACHE_TTL_SECONDS + 1
            )
            _resolve_model()

        assert mock_client.list.call_count == 2

    def test_a_model_swap_is_picked_up_after_the_ttl_expires(self) -> None:
        """Proves this is a short-TTL cache, not a permanent one — an
        operator pulling a new model / changing OLLAMA_MODEL must not need
        a full restart for it to take effect."""
        from llm import ollama_client

        mock_client = MagicMock()
        mock_client.list.return_value = {
            "models": [{"model": "openhermes:latest"}, {"model": "llama3:latest"}]
        }

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client.settings.ollama_model", "openhermes"):
                first = _resolve_model()
            ollama_client._resolved_model_cache["resolved_at"] -= (
                ollama_client._MODEL_RESOLUTION_CACHE_TTL_SECONDS + 1
            )
            with patch("llm.ollama_client.settings.ollama_model", "llama3"):
                second = _resolve_model()

        assert first == "openhermes"
        assert second == "llama3"


class TestStripCrossAttributedSentences:
    """Deterministic backstop for a hallucination where the model, even
    with an explicit prompt rule against it, writes a sentence
    attributing a descriptor that only ever describes the recommended
    game (from its own reviews/tags) to a different game named in the
    player's profile. Prompt tightening alone did not eliminate this
    reliably, so this doesn't rely on the model complying — it drops any
    sentence caught making the claim."""

    def test_drops_a_sentence_attributing_souls_like_to_another_named_game(self) -> None:
        god_of_war = MagicMock()
        god_of_war.name = "God of War"
        text = (
            "Stellar Blade offers a post-apocalyptic setting. "
            "The combat is reminiscent of the souls-like gameplay you enjoyed in God of War. "
            "It also has a great soundtrack."
        )
        result, strip_stats = _strip_cross_attributed_sentences(text, "Stellar Blade", [god_of_war])
        assert "God of War" not in result
        assert "post-apocalyptic setting" in result
        assert "great soundtrack" in result
        # 3 sentences total, exactly 1 dropped (the misattributed one) —
        # see specs/enhanced-recommendations.md Phase 4: the grounding
        # score reads directly off these counts.
        assert strip_stats == {"sentences_total": 3, "sentences_dropped": 1, "drop_reasons": ["cross_attribution"]}

    def test_leaves_the_term_alone_when_only_the_recommended_game_is_named(self) -> None:
        text = "Stellar Blade's souls-like combat is a great fit for you."
        result, strip_stats = _strip_cross_attributed_sentences(text, "Stellar Blade", [])
        assert result == text
        # No OTHER named games at all -> nothing to check against. 0, not
        # "1 checked, 0 dropped" — the caller must not read this as
        # ungrounded just because nothing here was verifiable.
        assert strip_stats == {"sentences_total": 0, "sentences_dropped": 0, "drop_reasons": []}

    def test_leaves_unrelated_sentences_alone(self) -> None:
        nier = MagicMock()
        nier.name = "NieR:Automata"
        text = "You've put 94 hours into NieR:Automata, showing you enjoy action RPGs."
        result, strip_stats = _strip_cross_attributed_sentences(text, "Stellar Blade", [nier])
        assert result == text
        assert strip_stats == {"sentences_total": 1, "sentences_dropped": 0, "drop_reasons": []}

    def test_never_returns_an_empty_string(self) -> None:
        """If every sentence happens to trip the guard, showing nothing
        would be worse than showing the (imperfect) original text."""
        god_of_war = MagicMock()
        god_of_war.name = "God of War"
        text = "This is a souls-like game just like God of War."
        result, strip_stats = _strip_cross_attributed_sentences(text, "Stellar Blade", [god_of_war])
        assert result == text

    def test_drops_a_sentence_attributing_co_op_to_another_named_game(self) -> None:
        """Recommending Divinity: Original Sin (Classic): "The co-op
        multiplayer mode in Divinity... allows you to team up with a
        friend... similar to how you enjoy playing Assassin's Creed
        Shadows" — a single-player-only game. Same underlying mistake as
        the souls-like/God of War case, different category of term."""
        ac_shadows = MagicMock()
        ac_shadows.name = "Assassin's Creed Shadows"
        text = (
            "Divinity: Original Sin (Classic) is a turn-based RPG. "
            "The co-op multiplayer mode allows you to team up with a friend, "
            "similar to how you enjoy playing Assassin's Creed Shadows. "
            "It also has a great soundtrack."
        )
        result, strip_stats = _strip_cross_attributed_sentences(text, "Divinity: Original Sin (Classic)", [ac_shadows])
        assert "Assassin's Creed Shadows" not in result
        assert "turn-based RPG" in result
        assert "great soundtrack" in result

    def test_matches_a_game_name_despite_a_curly_apostrophe_mismatch(self) -> None:
        """The stored name is "Assassin’s Creed Shadows" (curly U+2019
        apostrophe), but the model's own generated text used a plain
        ASCII apostrophe — the mismatch silently breaks the name match,
        letting the exact co-op misattribution above straight through
        undetected."""
        ac_shadows = MagicMock()
        ac_shadows.name = "Assassin’s Creed Shadows"  # curly apostrophe, as stored
        text = (
            "Divinity is a great turn-based RPG. "
            "It offers single player and multiplayer modes, "
            "similar to Assassin's Creed Shadows. "  # plain ASCII apostrophe, as generated
            "It also has a great soundtrack."
        )
        result, strip_stats = _strip_cross_attributed_sentences(text, "Divinity: Original Sin (Classic)", [ac_shadows])
        assert "Assassin's Creed Shadows" not in result
        assert "great soundtrack" in result

    def test_matches_a_dlc_named_game_by_its_base_game_alias(self) -> None:
        """The stored name is "Vampire Crawlers: The Turbo Wildcard from
        Vampire Survivors", but the model referred to it as just "Vampire
        Survivors" (the base game) — the mismatch silently breaks the
        name match, letting a fabricated "Souls-like" claim through
        undetected."""
        vampire_crawlers = MagicMock()
        vampire_crawlers.name = "Vampire Crawlers: The Turbo Wildcard from Vampire Survivors"
        text = (
            "Hero's Adventure: Road to Passion is a wuxia RPG. "
            "It stands out as a souls-like game, similar to Vampire Survivors. "
            "It also has multiple endings."
        )
        result, strip_stats = _strip_cross_attributed_sentences(text, "Hero's Adventure: Road to Passion", [vampire_crawlers])
        assert "Vampire Survivors" not in result
        assert "multiple endings" in result

    def test_drops_a_sentence_attributing_another_named_games_theme(self) -> None:
        """Recommending Grim Dawn with two "most similar" games named
        together: "action, fantasy, and horror themes just like Stardew
        Valley" — Horror and Action are real shared themes with Terraria
        (the other named game), not with Stardew Valley (whose only real
        overlap is Fantasy). Generalizes the fixed-term guard using the
        actual per-game overlap facts instead of a hand-maintained word
        list."""
        terraria = MagicMock()
        terraria.name = "Terraria"
        stardew = MagicMock()
        stardew.name = "Stardew Valley"
        overlap_terms = {
            "Terraria": {"Action", "Fantasy", "Horror", "Open world"},
            "Stardew Valley": {"Fantasy"},
        }
        text = (
            "Grim Dawn is a great fit for you. "
            "It combines action, fantasy, and horror themes just like Stardew Valley. "
            "It also has deep character customization."
        )
        result, strip_stats = _strip_cross_attributed_sentences(
            text, "Grim Dawn", [terraria, stardew], overlap_terms
        )
        assert "Stardew Valley" not in result
        assert "deep character customization" in result

    def test_keeps_a_sentence_correctly_attributing_a_games_own_overlap(self) -> None:
        """The dynamic per-game check must not be so aggressive it drops a
        CORRECT attribution — only a term belonging to a DIFFERENT named
        game, not this one, is grounds to drop."""
        terraria = MagicMock()
        terraria.name = "Terraria"
        stardew = MagicMock()
        stardew.name = "Stardew Valley"
        overlap_terms = {
            "Terraria": {"Action", "Fantasy", "Horror", "Open world"},
            "Stardew Valley": {"Fantasy"},
        }
        text = "Grim Dawn shares Horror and Open world themes with Terraria specifically."
        result, strip_stats = _strip_cross_attributed_sentences(
            text, "Grim Dawn", [terraria, stardew], overlap_terms
        )
        assert result == text

    def test_matches_a_hyphenated_variant_of_a_stated_theme(self) -> None:
        """"...both of which ... open-world exploration" attributed Open
        world (real for Terraria, NOT for Stardew Valley) to the wrong
        game — the stated fact is "Open world" (a space), the model wrote
        "open-world" (a hyphen), and the mismatch silently breaks the
        match."""
        terraria = MagicMock()
        terraria.name = "Terraria"
        stardew = MagicMock()
        stardew.name = "Stardew Valley"
        overlap_terms = {
            "Terraria": {"Open world"},
            "Stardew Valley": {"Fantasy"},
        }
        text = (
            "Grim Dawn is a great fit for you. "
            "It offers open-world exploration much like Stardew Valley does. "
            "It also has deep character customization."
        )
        result, strip_stats = _strip_cross_attributed_sentences(
            text, "Grim Dawn", [terraria, stardew], overlap_terms
        )
        assert "Stardew Valley" not in result
        assert "deep character customization" in result


class TestNumericClaimGrounding:
    """See specs/enhanced-recommendations.md Phase 4, Tier B: a rating- or
    hours-shaped number the model states that doesn't match a real figure
    actually given in this explanation's own prompt is dropped — the
    class of claim that was previously entirely unguarded."""

    def test_matching_hours_claim_is_kept(self) -> None:
        text = "You've put 45 hours into this kind of game before."
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours={45})
        assert result == text
        assert stats == {"sentences_total": 1, "sentences_dropped": 0, "drop_reasons": []}

    def test_bare_hour_shorthand_is_recognized(self) -> None:
        """The pattern required a literal "r" after "h" ("hr"/"hrs"/
        "hour"/"hours") and missed bare "200h" entirely — the exact
        shorthand this file's own prompts use to state hours (e.g.
        generate_continue_playing_nudge's "They've played {hours}h
        total"), and therefore the shape a model most often echoes back.
        A claim in this shape must still be checked, not silently
        ignored."""
        text = "You've already put in 400h on this one. It's still a great pick."
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours={45})
        assert "400h" not in result
        assert "great pick" in result
        assert stats == {"sentences_total": 2, "sentences_dropped": 1, "drop_reasons": ["unverified_number"]}

    def test_bare_hour_shorthand_within_tolerance_is_kept(self) -> None:
        text = "You've put in 45h on this one already."
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours={45})
        assert result == text
        assert stats["sentences_dropped"] == 0

    def test_bare_h_does_not_false_positive_on_an_unrelated_word(self) -> None:
        """The fix for bare "200h" must not start matching "200 heroes" or
        similar — the pattern still requires a real word boundary right
        after the "h" (or after "r"/"rs"/"our"/"ours"), not just any "h"."""
        text = "There are 200 heroes to unlock in this one."
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours=set())
        assert result == text
        assert stats["sentences_dropped"] == 0

    def test_hours_claim_within_tolerance_is_kept(self) -> None:
        """+/-20% or +/-2h, whichever is larger — HLTB is a range, not a
        point estimate, so a close-enough figure isn't a fabrication."""
        text = "It'll take you about 48 hours to finish."
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours={45})
        assert result == text
        assert stats["sentences_dropped"] == 0

    def test_hours_claim_far_outside_tolerance_is_dropped(self) -> None:
        text = "You'll sink around 400 hours into this one. It's a great pick."
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours={45})
        assert "400 hours" not in result
        assert "great pick" in result
        assert stats == {"sentences_total": 2, "sentences_dropped": 1, "drop_reasons": ["unverified_number"]}

    def test_hours_claim_with_no_known_hours_at_all_is_dropped(self) -> None:
        """The model can state a specific length ("around 40 hours") for
        a game with no length fact given anywhere in the prompt —
        previously entirely unguarded. Text falls back to the original
        (same never-returns-empty rule as Tier A) since it's the only
        sentence, but the drop still shows up in stats — that's what the
        grounding score actually reads."""
        text = "This game runs about 40 hours long."
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours=set())
        assert result == text
        assert stats["sentences_dropped"] == 1

    def test_matching_rating_claim_is_kept(self) -> None:
        text = "It's rated 84/100 by critics."
        result, stats = _check_numeric_claims(text, known_percentages={84.0}, known_hours=set())
        assert result == text
        assert stats["sentences_dropped"] == 0

    def test_rating_claim_with_no_known_rating_is_dropped(self) -> None:
        """In practice this is the common case today — the recommended
        game's real IGDB rating is never actually stated as a fact
        anywhere in the prompt, so any rating-shaped claim is currently
        unverifiable by construction."""
        text = "Critics gave it 84/100."
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours=set())
        assert result == text  # falls back — only sentence, would otherwise be empty
        assert stats["sentences_dropped"] == 1

    def test_sentence_with_no_numbers_is_always_kept(self) -> None:
        text = "This game has a great story and tight combat."
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours=set())
        assert result == text
        assert stats["sentences_dropped"] == 0

    def test_never_returns_an_empty_string(self) -> None:
        text = "It's rated 99/100, which is incredible."
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours=set())
        assert result == text  # falls back to the original when everything would be dropped

    def test_hallucinated_achievement_count_is_dropped(self) -> None:
        """Grounding a real "Continue Playing" nudge with real facts
        (81%, 10 remaining), the model can still fabricate a bare integer
        next to "achievements" ("just 14 achievements away") — neither
        the rating nor hours pattern ever checks a bare integer next to
        the word "achievement(s)"."""
        text = "You've unlocked 81% of the game. Just 14 achievements away from a full clear!"
        result, stats = _check_numeric_claims(
            text, known_percentages={81.0}, known_hours=set(), known_counts={45, 55, 10},
        )
        assert "14 achievements" not in result
        assert "81%" in result
        assert stats["sentences_dropped"] == 1

    def test_matching_achievement_count_is_kept(self) -> None:
        text = "You're 10 achievements away from a full clear!"
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours=set(), known_counts={45, 55, 10})
        assert result == text
        assert stats["sentences_dropped"] == 0

    def test_achievement_count_requires_an_exact_match_not_a_tolerance_band(self) -> None:
        """Unlike hours (a real range, HLTB) or a percentage (rounding), an
        achievement count is a specific whole number with one correct
        value — 11 is not "close enough" to a real 10."""
        text = "You're 11 achievements away from a full clear!"
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours=set(), known_counts={45, 55, 10})
        assert stats["sentences_dropped"] == 1

    def test_achievement_count_claim_with_no_known_counts_at_all_is_dropped(self) -> None:
        text = "You're 5 achievements away from a full clear!"
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours=set())
        assert stats["sentences_dropped"] == 1

    def test_known_counts_defaults_to_empty_without_breaking_existing_callers(self) -> None:
        """generate_grounded_explanation never states achievement counts —
        confirms the new param is opt-in and doesn't require every
        existing call site to be updated."""
        text = "This game has a great story and tight combat."
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours=set())
        assert result == text
        assert stats["sentences_dropped"] == 0


class TestGenerateGroundedExplanation:
    """generate_grounded_explanation is generate_explanation's real
    implementation — it also grades how grounded the result is (see
    specs/enhanced-recommendations.md Phase 4)."""

    def test_grounding_score_is_perfect_with_no_drops(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Team Cherry"
        mock_game.description = None

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "A great fit for you."}}

        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="openhermes"),
        ):
            result = generate_grounded_explanation(mock_game, [], [], [])

        assert isinstance(result, GroundedExplanation)
        assert result.text == "A great fit for you."
        assert result.grounding_score == 1.0
        assert result.sentences_dropped == 0

    def test_prompt_includes_every_genre_not_just_the_first_few(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Mewgenics"
        mock_game.genres = ["Role-playing (RPG)", "Simulator", "Strategy", "Turn-based strategy (TBS)", "Adventure", "Indie"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = None
        mock_game.description = None

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "A great fit for you."}}

        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="openhermes"),
        ):
            generate_grounded_explanation(mock_game, [], [], [])

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Indie" in prompt

    def test_grounding_score_reflects_a_cross_attribution_drop(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Stellar Blade"
        mock_game.genres = ["Action"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = None
        mock_game.description = None

        god_of_war = MagicMock()
        god_of_war.name = "God of War"
        god_of_war.genres = []
        god_of_war.themes = []

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": (
            "Stellar Blade offers fast combat. "
            "The souls-like gameplay you enjoyed in God of War carries over here."
        )}}

        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="openhermes"),
        ):
            result = generate_grounded_explanation(
                mock_game, [], [], [], most_similar_to=[(god_of_war, 300)]
            )

        assert "God of War" not in result.text
        assert result.sentences_total == 2
        assert result.sentences_dropped == 1
        assert result.grounding_score == 0.5
        assert "cross_attribution" in result.drop_reasons

    def test_grounding_score_reflects_an_unverified_hours_claim(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = None
        mock_game.description = None

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": (
            "This will take you about 400 hours. It has tight combat."
        )}}

        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="openhermes"),
        ):
            result = generate_grounded_explanation(mock_game, [], [], [])

        assert "400 hours" not in result.text
        assert "tight combat" in result.text
        assert result.sentences_dropped == 1
        assert "unverified_number" in result.drop_reasons

    def test_known_hours_from_top_played_grounds_a_matching_claim(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = None
        mock_game.description = None

        celeste = MagicMock()
        celeste.name = "Celeste"

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Like the 10 hours you spent on Celeste."}}

        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="openhermes"),
        ):
            # 600 minutes -> 10h, matching the "10 hours" the model states.
            result = generate_grounded_explanation(mock_game, [(celeste, 600)], [], [])

        assert result.sentences_dropped == 0
        assert result.grounding_score == 1.0

    def test_no_game_info_returns_a_trivially_grounded_fallback(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Untagged Game"
        mock_game.genres = []
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = None
        mock_game.description = None
        mock_game.steam_tags = None

        result = generate_grounded_explanation(mock_game, [], [], [])

        assert "Untagged Game" in result.text
        assert result.grounding_score == 1.0
        assert result.sentences_total == 0

    def test_client_failure_returns_a_trivially_grounded_fallback(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = None
        mock_game.description = None

        with patch("llm.ollama_client._get_client", side_effect=Exception("connection failed")):
            result = generate_grounded_explanation(mock_game, [], [], [])

        assert "Hollow Knight" in result.text
        assert result.grounding_score == 1.0

    def test_generate_explanation_still_returns_a_plain_string(self) -> None:
        """The thin wrapper's whole contract — every existing caller keeps
        working unchanged."""
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = None
        mock_game.description = None

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "A great fit for you."}}

        with (
            patch("llm.ollama_client._get_client", return_value=mock_client),
            patch("llm.ollama_client._resolve_model", return_value="openhermes"),
        ):
            result = generate_explanation(mock_game, [], [], [])

        assert isinstance(result, str)
        assert result == "A great fit for you."


class TestGenerateExplanation:
    def test_generates_explanation_with_complete_profile(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania", "Platform"]
        mock_game.themes = ["Fantasy"]
        mock_game.game_modes = ["Single player"]
        mock_game.developer = "Team Cherry"
        mock_game.description = None
        
        top_played_game = MagicMock()
        top_played_game.name = "Celeste"
        top_played = [(top_played_game, 600)]
        
        fav_game = MagicMock()
        fav_game.name = "Ori and the Blind Forest"
        favorites = [fav_game]
        
        abandoned = []
        
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "This platformer shares the tight controls you loved in Celeste."}
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                explanation = generate_explanation(mock_game, top_played, favorites, abandoned)
                
                assert "Celeste" in explanation or "platformer" in explanation.lower()
                mock_client.chat.assert_called_once()

    def test_includes_steam_tags_as_player_tags_in_prompt(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Team Cherry"
        mock_game.description = None
        mock_game.steam_tags = ["Souls-like", "Difficult", "Metroidvania"]

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], [], [])

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Player tags: Souls-like, Difficult, Metroidvania" in prompt

    def test_omits_player_tags_line_when_steam_tags_not_a_list(self) -> None:
        """A bare MagicMock (unset attribute) or None must not crash or leak
        a non-list value into the prompt — steam_tags is nullable."""
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Team Cherry"
        mock_game.description = None
        mock_game.steam_tags = None

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], [], [])

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Player tags:" not in prompt

    def test_includes_taste_description_in_the_prompt(self) -> None:
        """taste_description is written by the settings UI and read by
        nothing else in the backend before this — the one thing the
        player actually told the app about their own taste, in their own
        words."""
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Team Cherry"
        mock_game.description = None
        mock_game.steam_tags = None

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(
                    mock_game, [], [], [],
                    taste_description="cozy slow-paced farming sims",
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "cozy slow-paced farming sims" in prompt

    def test_omits_taste_description_line_when_not_set(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Team Cherry"
        mock_game.description = None
        mock_game.steam_tags = None

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], [], [], taste_description=None)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert 'describes their taste as: "' not in prompt

    def test_includes_abandoned_games_with_ratings(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Dark Souls III"
        mock_game.genres = ["RPG"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "FromSoftware"
        mock_game.description = None
        
        abandoned_game = MagicMock()
        abandoned_game.name = "Elden Ring"
        abandoned = [(abandoned_game, 7)]
        
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "Similar to Elden Ring but more linear."}
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                explanation = generate_explanation(mock_game, [], [], abandoned)
                
                # Verify prompt includes abandoned game with rating
                call_args = mock_client.chat.call_args
                prompt = call_args[1]["messages"][1]["content"]
                assert "Elden Ring" in prompt
                assert "rated 7/10" in prompt

    def test_includes_most_similar_to_in_prompt_and_leads_with_it(self) -> None:
        """The specific reason THIS candidate was picked, as opposed to the
        general profile — grounds the prompt instead of always drawing from
        the same fixed top_played/favorites lists for every recommendation."""
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Team Cherry"
        mock_game.description = None

        most_similar_game = MagicMock()
        most_similar_game.name = "Ori and the Blind Forest"
        most_similar_to = [(most_similar_game, 300)]

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Grounded explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], [], [], most_similar_to=most_similar_to)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Most similar to this specific pick: Ori and the Blind Forest (5h)" in prompt

    def test_most_similar_to_states_the_real_shared_genres_and_themes(self) -> None:
        """Recommending Hero's Adventure: Road to Passion on the basis of
        its similarity to a game named only "Vampire Survivors" in the
        prompt, the model can call that game "role-playing genre" to
        justify the comparison — its real genres are Strategy/Turn-based
        strategy/Adventure/Indie/Card & Board Game, no RPG at all —
        because nothing in the prompt ever stated the seed game's actual
        genres, leaving the model to guess from its own training. Stating
        the real, computed overlap removes the need to guess — and gives
        a specific, real reason instead of a vague one."""
        mock_game = MagicMock()
        mock_game.name = "Hero's Adventure: Road to Passion"
        mock_game.genres = ["Role-playing (RPG)", "Adventure", "Indie"]
        mock_game.themes = ["Fantasy", "Open world"]
        mock_game.game_modes = []
        mock_game.developer = None
        mock_game.description = None

        most_similar_game = MagicMock()
        most_similar_game.name = "Vampire Survivors"
        most_similar_game.genres = ["Strategy", "Adventure", "Indie"]
        most_similar_game.themes = ["Action", "Fantasy"]
        most_similar_to = [(most_similar_game, 300)]

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Grounded explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], [], [], most_similar_to=most_similar_to)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "shares genres Adventure, Indie and themes Fantasy" in prompt

    def test_most_similar_to_with_no_overlap_states_no_genre_or_theme_fact(self) -> None:
        """No shared genre/theme must never be silently filled in — the
        label stays plain (name + hours), and the prompt rule tells the
        model not to invent one for a seed game with no stated overlap."""
        mock_game = MagicMock()
        mock_game.name = "Hero's Adventure: Road to Passion"
        mock_game.genres = ["Role-playing (RPG)"]
        mock_game.themes = ["Fantasy"]
        mock_game.game_modes = []
        mock_game.developer = None
        mock_game.description = None

        most_similar_game = MagicMock()
        most_similar_game.name = "Puzzle Game"
        most_similar_game.genres = ["Puzzle"]
        most_similar_game.themes = ["Comedy"]
        most_similar_to = [(most_similar_game, 300)]

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Grounded explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], [], [], most_similar_to=most_similar_to)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Most similar to this specific pick: Puzzle Game (5h)" in prompt
        assert "shares" not in prompt.split("Most similar to this specific pick:")[1].split("\n")[0]

    def test_most_similar_to_suppresses_favorites_and_top_played(self) -> None:
        """A weaker local model will cite whatever named game is most
        familiar — favorites included — over the one actually computed as
        similar to this candidate, reproducing the "every explanation cites
        the same reference game" bug this grounding exists to fix. Once
        grounded, the generic lists must not appear in the prompt at all —
        otherwise the model has something else to latch onto."""
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Team Cherry"
        mock_game.description = None

        most_similar_game = MagicMock()
        most_similar_game.name = "Ori and the Blind Forest"
        most_similar_to = [(most_similar_game, 300)]

        top_played_game = MagicMock()
        top_played_game.name = "Celeste"
        top_played = [(top_played_game, 600)]

        fav_game = MagicMock()
        fav_game.name = "Beast of Reincarnation"
        favorites = [fav_game]

        abandoned_game = MagicMock()
        abandoned_game.name = "Elden Ring"
        abandoned = [(abandoned_game, 7)]

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Grounded explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(
                    mock_game, top_played, favorites, abandoned,
                    most_similar_to=most_similar_to,
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Ori and the Blind Forest" in prompt
        assert "Celeste" not in prompt
        assert "Beast of Reincarnation" not in prompt
        assert "Elden Ring" not in prompt

    def test_without_most_similar_to_prompt_has_no_such_line(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Team Cherry"
        mock_game.description = None

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], [], [])

        # The profile-line form (with the colon) only appears when data is
        # present — the rules section mentions the phrase unconditionally,
        # so this checks the actual line, not just the phrase.
        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Most similar to this specific pick:" not in prompt

    def test_includes_game_reviews_when_provided(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Hades"
        mock_game.genres = ["Roguelike"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Supergiant Games"
        mock_game.description = None
        
        mock_review = MagicMock()
        mock_review.review_text = "Amazing combat and story!"
        mock_review.voted_up = True
        game_reviews = [mock_review]
        
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "Great roguelike with strong narrative."}
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                with patch("services.rag.format_reviews_for_prompt", return_value="Review: Amazing combat"):
                    explanation = generate_explanation(mock_game, [], [], [], game_reviews)
                    
                    # Verify reviews were included in prompt
                    call_args = mock_client.chat.call_args
                    prompt = call_args[1]["messages"][1]["content"]
                    assert "Review:" in prompt or "Amazing combat" in prompt

    def test_includes_story_premise_from_description(self) -> None:
        """Without this, an explanation had nothing but genre/theme labels
        to draw from for a game with no reviews yet, reading as generic
        tag-matching ("shares similar genres...") rather than about what
        the game actually is."""
        mock_game = MagicMock()
        mock_game.name = "Stellar Blade"
        mock_game.genres = ["Action"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "SHIFT UP"
        mock_game.description = (
            "Stellar Blade is a third-person action-adventure game set on a "
            "post-apocalyptic Earth. Players control Eve, an elite soldier."
        )

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], [], [])

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Story/premise: Stellar Blade is a third-person action-adventure" in prompt

    def test_allows_enough_tokens_for_a_full_two_paragraph_answer(self) -> None:
        """Regression test for a real cut-off explanation ("Kaku Ancient
        Seal" ended mid-sentence: "In summary, Kaku Ancient Se") — the token
        budget must be generous enough for the longer, better-grounded
        answers Story/premise and a computed developer fact now enable,
        not just the original "2-3 sentences" target."""
        mock_game = MagicMock()
        mock_game.name = "Kaku Ancient Seal"
        mock_game.genres = ["Role-playing (RPG)", "Adventure"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Dev"
        mock_game.description = None

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], [], [])

        options = mock_client.chat.call_args[1]["options"]
        assert options["num_predict"] >= 400

    def test_truncates_a_long_description_to_280_chars(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Long Game"
        mock_game.genres = ["Action"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Dev"
        mock_game.description = "A" * 500

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], [], [])

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "A" * 281 not in prompt
        assert "A" * 280 in prompt

    def test_omits_story_premise_line_when_no_description(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Hollow Knight"
        mock_game.genres = ["Metroidvania"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Team Cherry"
        mock_game.description = None

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], [], [])

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Story/premise:" not in prompt

    def test_states_a_shared_developer_only_when_a_named_game_actually_has_one(self) -> None:
        """The model can claim a shared developer that does not exist,
        drawing on its own pretrained knowledge of a named game rather
        than anything in the prompt (which never states that game's
        developer to compare against at all). The fact must be computed
        here, not left for the model to infer, and must never fire when
        it isn't true."""
        mock_game = MagicMock()
        mock_game.name = "Stellar Blade"
        mock_game.genres = ["Action"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "SHIFT UP"
        mock_game.description = None

        god_of_war = MagicMock()
        god_of_war.name = "God of War"
        god_of_war.developer = "Santa Monica Studio"
        most_similar_to = [(god_of_war, 3030)]

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], [], [], most_similar_to=most_similar_to)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Same developer:" not in prompt
        assert "Santa Monica Studio also made Stellar Blade" not in prompt
        assert "do not reliably know who developed" in prompt

    def test_states_a_shared_developer_when_a_named_game_genuinely_has_one(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "NieR: Automata"
        mock_game.genres = ["Action"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "PlatinumGames"
        mock_game.description = None

        bayonetta = MagicMock()
        bayonetta.name = "Bayonetta"
        bayonetta.developer = "PlatinumGames"
        most_similar_to = [(bayonetta, 600)]

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], [], [], most_similar_to=most_similar_to)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Same developer: PlatinumGames also made Bayonetta." in prompt

    def test_does_not_state_a_shared_developer_with_a_game_not_named_in_the_prompt(self) -> None:
        """most_similar_to grounding suppresses the generic favorites/
        top_played lists — a favorite sharing a developer must not be cited
        as a "same developer" fact either, once it's no longer even
        mentioned in the prompt."""
        mock_game = MagicMock()
        mock_game.name = "Stellar Blade"
        mock_game.genres = ["Action"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "SHIFT UP"
        mock_game.description = None

        most_similar_game = MagicMock()
        most_similar_game.name = "NieR: Automata"
        most_similar_game.developer = "PlatinumGames"
        most_similar_to = [(most_similar_game, 5615)]

        shift_up_fav = MagicMock()
        shift_up_fav.name = "Goddess of Victory: Nikke"
        shift_up_fav.developer = "SHIFT UP"
        favorites = [shift_up_fav]

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_explanation(mock_game, [], favorites, [], most_similar_to=most_similar_to)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Same developer:" not in prompt
        assert "Goddess of Victory" not in prompt

    def test_review_and_profile_game_misattribution_are_explicitly_forbidden(self) -> None:
        """The model can pull a real descriptor from the recommended
        game's own Steam reviews and reattribute it to a different named
        game with no review data of its own in the prompt, and separately
        invent review content for a named game outright when no such
        reviews exist anywhere in this pipeline. Both fabrications draw on
        the SAME review_block, so both must be explicitly forbidden."""
        mock_game = MagicMock()
        mock_game.name = "Stellar Blade"
        mock_game.genres = ["Action"]
        mock_game.themes = ["Science fiction"]
        mock_game.game_modes = []
        mock_game.developer = "SHIFT UP"
        mock_game.description = None
        mock_game.steam_tags = None

        most_similar_game = MagicMock()
        most_similar_game.name = "God of War"
        most_similar_to = [(most_similar_game, 3030)]

        mock_review = MagicMock()
        mock_review.review_text = "turned out to be a souls-like game"
        mock_review.voted_up = True
        game_reviews = [mock_review]

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Explanation."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                with patch(
                    "services.rag.format_reviews_for_prompt",
                    return_value='What players actually say about Stellar Blade:\n  [Positive, ?h]: "turned out to be a souls-like game"',
                ):
                    generate_explanation(
                        mock_game, [], [], [], game_reviews, most_similar_to=most_similar_to
                    )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Every OTHER genre/theme/tag/mechanic word anywhere in this prompt" in prompt
        assert "describes Stellar Blade and Stellar Blade alone" in prompt
        assert "quotes are OTHER Steam reviewers' words about Stellar Blade ONLY" in prompt
        assert 'Do not say the player "reviewed", "wrote about", or "mentioned" any game' in prompt

    def test_a_model_response_that_still_misattributes_is_cleaned_before_returning(self) -> None:
        """The prompt rules alone weren't reliable enough (see the test
        above) — this confirms the deterministic backstop actually runs on
        the real return path, not just as a standalone function."""
        mock_game = MagicMock()
        mock_game.name = "Stellar Blade"
        mock_game.genres = ["Action"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "SHIFT UP"
        mock_game.description = None
        mock_game.steam_tags = None

        most_similar_game = MagicMock()
        most_similar_game.name = "NieR:Automata"
        most_similar_to = [(most_similar_game, 5615)]

        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {
                "content": (
                    "Stellar Blade is a great pick for you. "
                    "The combat is reminiscent of the souls-like gameplay you enjoyed in NieR:Automata. "
                    "It also has a great soundtrack."
                )
            }
        }

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                explanation = generate_explanation(
                    mock_game, [], [], [], most_similar_to=most_similar_to
                )

        assert "NieR:Automata" not in explanation
        assert "great soundtrack" in explanation

    def test_a_response_blending_two_similar_games_themes_is_cleaned_before_returning(self) -> None:
        """Confirms the real per-game overlap facts generate_explanation
        computes for the prompt (shared_genres/shared_themes) actually
        reach _strip_cross_attributed_sentences on the real return path,
        not just when passed in by hand in the standalone-function tests
        above."""
        mock_game = MagicMock()
        mock_game.name = "Grim Dawn"
        mock_game.genres = ["Role-playing (RPG)", "Adventure"]
        mock_game.themes = ["Action", "Fantasy", "Horror"]
        mock_game.game_modes = []
        mock_game.developer = None
        mock_game.description = None
        mock_game.steam_tags = None

        terraria = MagicMock()
        terraria.name = "Terraria"
        terraria.genres = ["Role-playing (RPG)", "Adventure"]
        terraria.themes = ["Action", "Fantasy", "Horror"]
        stardew = MagicMock()
        stardew.name = "Stardew Valley"
        stardew.genres = ["Role-playing (RPG)"]
        stardew.themes = ["Fantasy"]
        most_similar_to = [(terraria, 600), (stardew, 300)]

        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {
                "content": (
                    "Grim Dawn is a great pick for you. "
                    "It combines action, fantasy, and horror themes just like Stardew Valley. "
                    "It also has deep character customization."
                )
            }
        }

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                explanation = generate_explanation(
                    mock_game, [], [], [], most_similar_to=most_similar_to
                )

        assert "Stardew Valley" not in explanation
        assert "deep character customization" in explanation

    def test_returns_fallback_message_when_no_metadata(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Unknown Game"
        mock_game.genres = None
        mock_game.themes = None
        mock_game.game_modes = None
        mock_game.developer = None
        mock_game.description = None

        explanation = generate_explanation(mock_game, [], [], [])
        
        assert "Unknown Game" in explanation
        assert "lacks detailed metadata" in explanation

    def test_returns_fallback_on_ollama_error(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Portal 2"
        mock_game.genres = ["Puzzle"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Valve"
        mock_game.description = None
        
        with patch("llm.ollama_client._get_client", side_effect=Exception("Ollama unreachable")):
            explanation = generate_explanation(mock_game, [], [], [])
            
            assert "Portal 2" in explanation
            assert "strong match" in explanation

    def test_handles_abandoned_as_bare_objects(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Game A"
        mock_game.genres = ["Action"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Dev"
        mock_game.description = None
        
        abandoned_game = MagicMock()
        abandoned_game.name = "Game B"
        
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "Test response"}
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                explanation = generate_explanation(mock_game, [], [], [abandoned_game])
                
                # Verify prompt includes abandoned game without rating
                call_args = mock_client.chat.call_args
                prompt = call_args[1]["messages"][1]["content"]
                assert "Game B" in prompt


def _completion(**overrides) -> CompletionSignal:
    base = dict(
        kind="achievements", tier="edge_of_done", percent=94, unlocked=47, total=50,
        remaining=3, hours_played=12.0, hltb_main_hours=None, hltb_ratio=None,
        next_locked_achievement_name=None,
    )
    base.update(overrides)
    return CompletionSignal(**base)


def _game_mock(name: str, genres=None, themes=None, steam_tags=None, description=None,
                igdb_rating=None, igdb_rating_count=None, review_sentiment_score=None,
                hltb_main=None) -> MagicMock:
    """A bare MagicMock() leaves every unset attribute as a truthy Mock
    object, not None — fine for the fields a test never touches, but
    _nudge_quality_line/Story-premise now read igdb_rating/
    igdb_rating_count/review_sentiment_score/hltb_main/description
    unconditionally, and a Mock in place of a real None/float there
    raises TypeError on the first comparison (confirmed: `MagicMock() >=
    10` raises, it doesn't just evaluate falsy). Defaulting all five to
    None here keeps every existing test's game exactly as "no quality
    data yet" unless a test explicitly opts in."""
    game = MagicMock()
    game.name = name
    game.genres = genres if genres is not None else []
    game.themes = themes if themes is not None else []
    game.steam_tags = steam_tags
    game.description = description
    game.igdb_rating = igdb_rating
    game.igdb_rating_count = igdb_rating_count
    game.review_sentiment_score = review_sentiment_score
    game.hltb_main = hltb_main
    return game


def _reason(**overrides):
    from services.nudge_reasons import NudgeReason

    base = dict(kind="taste_match", priority=10, text="It shares Stealth with Other Game, one of your favorites.")
    base.update(overrides)
    return NudgeReason(**base)


def _nudge(mock_game, content="Nudge text.", **kwargs):
    """Run generate_continue_playing_nudge against a canned model reply;
    returns (nudge, prompt)."""
    mock_client = MagicMock()
    mock_client.chat.return_value = {"message": {"content": content}}
    with patch("llm.ollama_client._get_client", return_value=mock_client):
        with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
            nudge = generate_continue_playing_nudge(mock_game, playtime_minutes=kwargs.pop("playtime_minutes", 120),
                                                   days_since_played=kwargs.pop("days_since_played", 90), **kwargs)
    return nudge, mock_client.chat.call_args[1]["messages"][1]["content"]


class TestGenerateContinuePlayingNudge:
    """See specs/enhanced-recommendations.md Phase 7 Round 3: the model
    phrases reasons computed in Python (see services/nudge_reasons.py) —
    it no longer argues from raw facts."""

    # ── Prompt shape ─────────────────────────────────────────────────────

    def test_lists_the_reasons_numbered_in_order(self):
        game = _game_mock("Indiana Jones and the Great Circle", genres=["Adventure"], themes=["Stealth"])
        reasons = [
            _reason(kind="progress", priority=8, text="You're 81% of the way through, with 10 achievements left.",
                    known_percentages=frozenset({81.0}), known_counts=frozenset({10})),
            _reason(named_game="Assassin's Creed Shadows", given_terms=frozenset({"stealth"}),
                    text="It shares Stealth with Assassin's Creed Shadows, one of your favorites."),
            _reason(kind="quality", priority=20, text="It's a solid 88/100 on IGDB.", known_percentages=frozenset({88.0})),
        ]
        _, prompt = _nudge(game, reasons=reasons)
        assert "1. You're 81% of the way through, with 10 achievements left." in prompt
        assert "2. It shares Stealth with Assassin's Creed Shadows, one of your favorites." in prompt
        assert "3. It's a solid 88/100 on IGDB." in prompt
        assert prompt.index("1. You're") < prompt.index("2. It shares") < prompt.index("3. It's")

    def test_task_makes_reason_one_the_hook_not_progress(self):
        _, prompt = _nudge(_game_mock("Some Game"), reasons=[_reason()])
        assert "Sentence 1 states reason 1 and names Some Game" in prompt
        assert "THEIR OWN PROGRESS" not in prompt
        assert "progress hook" not in prompt.lower()

    def test_taste_description_never_reaches_the_prompt(self):
        """The parroting source — kept only for the Tier A2 guard."""
        _, prompt = _nudge(_game_mock("Some Game"), reasons=[_reason()],
                           taste_description="I love immersive RPGs and innovation.")
        assert "In their own words" not in prompt
        assert "immersive" not in prompt
        assert "innovation" not in prompt

    def test_player_tags_are_descriptors_not_store_features(self):
        game = _game_mock("Terraria", steam_tags=["Single-player", "Multi-player", "Steam Achievements", "Sandbox", "Survival"])
        _, prompt = _nudge(game, reasons=[_reason()])
        assert "Player tags: Sandbox, Survival" in prompt
        assert "Single-player" not in prompt

    def test_early_tier_prompt_contains_no_percentage(self):
        _, prompt = _nudge(_game_mock("Terraria"), reasons=[_reason()], completion=_completion(tier="early", percent=2), playtime_minutes=30)
        assert "%" not in prompt
        assert "never a percentage" in prompt

    def test_no_reasons_still_yields_a_well_formed_prompt(self):
        _, prompt = _nudge(_game_mock("Some Game"), reasons=[])
        assert "No computed reasons were available" in prompt

    def test_fair_warning_rule_is_taught_only_when_a_warning_reason_exists(self):
        """With the rule always present, the model can invent a "Fair
        warning" for a game that has no warning at all."""
        warning = _reason(kind="quality_warning", priority=25,
                          text="Fair warning: reviews are mixed on it (45/100 on IGDB) — go in knowing that.",
                          known_percentages=frozenset({45.0}))
        _, with_warning = _nudge(_game_mock("Windbound"), reasons=[_reason(), warning])
        _, without = _nudge(_game_mock("Terraria"), reasons=[_reason()])
        assert 'A "Fair warning" reason stays a warning' in with_warning
        assert "Fair warning" not in without

    def test_a_warning_the_model_left_out_is_appended_verbatim(self):
        """The model can simply omit the warning despite the rule.
        Honesty isn't left to the model."""
        warning = _reason(kind="quality_warning", priority=25,
                          text="Fair warning: reviews are mixed on it (45/100 on IGDB) — go in knowing that.",
                          known_percentages=frozenset({45.0}))
        nudge, _ = _nudge(_game_mock("Windbound"), reasons=[_reason(named_game="Other Game", given_terms=frozenset({"stealth"})), warning],
                          content="Windbound shares Stealth with Other Game, one of your favorites. Give it another go this weekend!")
        assert nudge.endswith("Fair warning: reviews are mixed on it (45/100 on IGDB) — go in knowing that.")
        assert nudge.startswith("Windbound shares Stealth")

    def test_a_warning_the_model_stated_is_not_duplicated(self):
        warning = _reason(kind="quality_warning", priority=25,
                          text="Fair warning: reviews are mixed on it (45/100 on IGDB) — go in knowing that.",
                          known_percentages=frozenset({45.0}))
        nudge, _ = _nudge(_game_mock("Windbound"), reasons=[_reason(named_game="Other Game", given_terms=frozenset({"stealth"})), warning],
                          content="Windbound shares Stealth with Other Game, one of your favorites. Fair warning: reviews are mixed on it (45/100 on IGDB) — go in knowing that.")
        assert nudge.count("Fair warning") == 1

    def test_comparison_hours_rule_is_present(self):
        _, prompt = _nudge(_game_mock("Some Game"), reasons=[_reason()])
        assert "You have not been given its hours, rating, or completion" in prompt

    # ── Tone / status lines ──────────────────────────────────────────────

    @pytest.mark.parametrize("tier,expected_fragment", [
        ("early", "light aside at the very end"),
        ("midway", "properly into it and stopped mid-run"),
        ("deep", "well into it when they put it down"),
        ("past_main_story", "more time than the typical main story takes"),
    ])
    def test_tone_line_matches_tier(self, tier, expected_fragment):
        sig = _completion(kind="hltb", tier=tier, percent=None, unlocked=None, total=None, remaining=None,
                          hours_played=5.0, hltb_main_hours=15.0, hltb_ratio=0.3)
        _, prompt = _nudge(_game_mock("Some Game"), reasons=[_reason()], completion=sig)
        assert expected_fragment in prompt

    @pytest.mark.parametrize("tier", ["edge_of_done", "deep"])
    def test_close_to_the_end_tone_carries_no_count_or_percentage(self, tier):
        """User: "focusing in achievement completion, and I don't want that
        AT ALL." How far along they were is tone, never a figure."""
        _, prompt = _nudge(_game_mock("Some Game"), reasons=[_reason()],
                           completion=_completion(tier=tier, unlocked=47, total=51, percent=92, remaining=4))
        assert "never as a percentage or an achievement count" in prompt
        assert "92" not in prompt and "47" not in prompt and "51" not in prompt
        assert "full clear" not in prompt.split("Rules:")[0]
        assert "Never mention achievements, trophies, completion percentages" in prompt

    def test_achievement_talk_is_dropped_whatever_the_numbers(self):
        """Count-free framing ("just a few achievements left") slips past
        Tier B — this drops it outright."""
        game = _game_mock("ASTRO BOT")
        reasons = [_reason(named_game="ASTRO's PLAYROOM", given_terms=frozenset({"platform"}),
                           text="It shares Platform with ASTRO's PLAYROOM, one of your favorites.")]
        nudge, _ = _nudge(game, reasons=reasons,
                          completion=_completion(tier="deep", unlocked=48, total=55, percent=87, remaining=7),
                          content="ASTRO BOT is a breeze to finish with only a few achievements left. It shares Platform with ASTRO's PLAYROOM, one of your favorites.")
        assert "achievement" not in nudge.lower()
        assert "ASTRO BOT" in nudge or "ASTRO's PLAYROOM" in nudge

    def test_paused_status_says_it_was_deliberate(self):
        _, prompt = _nudge(_game_mock("Some Game"), reasons=[_reason()], status="paused")
        assert "do not imply they forgot it" in prompt.lower()

    def test_playing_status_says_never_closed_out(self):
        _, prompt = _nudge(_game_mock("Some Game"), reasons=[_reason()], status="playing")
        assert "never closed it out" in prompt

    # ── Grounding guards + the fallback floor ────────────────────────────

    def test_licensed_numbers_survive(self):
        game = _game_mock("Indiana Jones and the Great Circle")
        reasons = [
            _reason(kind="progress", priority=15, text="You've played about 12.0h of a ~16.0h main story — roughly 4h to go.",
                    known_hours=frozenset({12.0, 16.0, 4.0})),
            _reason(kind="quality", priority=20, text="It's a solid 88/100 on IGDB.", known_percentages=frozenset({88.0})),
        ]
        nudge, _ = _nudge(game, reasons=reasons,
                          content="Indiana Jones and the Great Circle has roughly 4h of its main story left for you. It's a solid 88/100 on IGDB, so it's worth seeing through.")
        assert "4h" in nudge and "88/100" in nudge

    def test_an_unlicensed_percentage_for_an_early_game_is_dropped(self):
        """The guilt-trip line: no reason licensed a percentage, so it goes."""
        game = _game_mock("Terraria")
        nudge, _ = _nudge(game, reasons=[_reason(text="It shares Survival with SCUM, which you've already played.", named_game="SCUM",
                                                 given_terms=frozenset({"survival"}))],
                          completion=_completion(tier="early", percent=2), playtime_minutes=30,
                          content="You've only unlocked 2% of Terraria after two years. It shares Survival with SCUM, which you've already played, so give it a go.")
        assert "2%" not in nudge
        assert "Terraria" in nudge

    def test_a_comparison_games_hours_are_still_dropped(self):
        """The original non-sequitur, still caught with the new prompt."""
        game = _game_mock("Indiana Jones and the Great Circle", themes=["Stealth"])
        other = _game_mock("Assassin's Creed Shadows", themes=["Stealth"])
        reasons = [_reason(named_game="Assassin's Creed Shadows", given_terms=frozenset({"stealth"}),
                           text="It shares Stealth with Assassin's Creed Shadows, one of your favorites.")]
        nudge, _ = _nudge(game, reasons=reasons, named_games=[other],
                          content="You've got over 200 hours in Assassin's Creed Shadows. Indiana Jones and the Great Circle shares Stealth with it, one of your favorites — a natural next stop.")
        assert "200 hours" not in nudge
        assert "Indiana Jones" in nudge

    def test_output_that_never_names_the_game_falls_back_to_the_rendered_reasons(self):
        """A guard can drop sentence 1 and leave a reply like "With its
        blend of action-adventure elements..." — no game name."""
        game = _game_mock("Indiana Jones and the Great Circle")
        reasons = [_reason(kind="quality", priority=20, text="It's a solid 88/100 on IGDB.", known_percentages=frozenset({88.0}))]
        nudge, _ = _nudge(game, reasons=reasons,
                          content="With its blend of action-adventure elements and a compelling story, it's definitely worth picking up where you left off.")
        assert nudge.startswith("Indiana Jones and the Great Circle is worth picking back up: it's a solid 88/100 on IGDB.")

    def test_all_sentences_dropped_falls_back_instead_of_returning_raw_text(self):
        """The guards hand back the raw text when everything is dropped —
        the nudge path must never ship that."""
        game = _game_mock("Some Game")
        nudge, _ = _nudge(game, reasons=[], taste_description="I love Roguelike games.",
                          content="Some Game is a Roguelike gem you love.")
        assert "Roguelike" not in nudge
        assert "Some Game" in nudge

    def test_too_short_survivor_falls_back(self):
        game = _game_mock("Some Game")
        nudge, _ = _nudge(game, reasons=[_reason(text="It shares Stealth with Other, one of your favorites.", named_game="Other",
                                                 given_terms=frozenset({"stealth"}))],
                          content="Some Game. Go.")
        assert "worth picking back up" in nudge

    def test_returns_rendered_reasons_on_ollama_error(self):
        game = _game_mock("Portal 2")
        reasons = [_reason(kind="quality", priority=20, text="It's a solid 90/100 on IGDB.", known_percentages=frozenset({90.0}))]
        with patch("llm.ollama_client._get_client", side_effect=Exception("Ollama unreachable")):
            nudge = generate_continue_playing_nudge(game, playtime_minutes=120, days_since_played=90, reasons=reasons)
        assert nudge == "Portal 2 is worth picking back up: it's a solid 90/100 on IGDB."

    def test_fallback_with_no_reasons_names_the_game(self):
        with patch("llm.ollama_client._get_client", side_effect=Exception("down")):
            nudge = generate_continue_playing_nudge(_game_mock("Portal 2"), playtime_minutes=120, days_since_played=90)
        assert "Portal 2" in nudge


class TestMentionsGame:
    def test_full_name(self):
        assert _mentions_game("Hollow Knight is worth it.", "Hollow Knight")

    def test_part_before_colon(self):
        assert _mentions_game("Momodora is a gem.", "Momodora: Reverie Under the Moonlight")

    def test_first_two_words_of_a_long_name(self):
        assert _mentions_game("Indiana Jones deserves a finish.", "Indiana Jones and the Great Circle")

    def test_curly_apostrophe_and_case(self):
        assert _mentions_game("assassin's creed shadows again", "Assassin’s Creed Shadows")

    def test_absent(self):
        assert not _mentions_game("With its blend of elements, it's worth it.", "Indiana Jones and the Great Circle")


class TestStripTasteOnlyTraitClaims:
    def test_drops_a_sentence_stating_an_unconfirmed_trait(self) -> None:
        text = "Sentence one is fine. This has Roguelike vibes though."
        result, stats = _strip_taste_only_trait_claims(
            text, taste_description="I love Roguelike games.", given_terms={"rpg", "adventure"},
        )
        assert "Roguelike" not in result
        assert "Sentence one is fine." in result
        assert stats["sentences_dropped"] == 1
        assert stats["drop_reasons"] == ["taste_only_trait"]

    def test_keeps_a_trait_that_is_also_given_for_this_game(self) -> None:
        text = "This has real Roguelike elements."
        result, stats = _strip_taste_only_trait_claims(
            text, taste_description="I love Roguelike games.", given_terms={"roguelike"},
        )
        assert result == text
        assert stats["sentences_dropped"] == 0

    def test_no_taste_description_is_a_no_op(self) -> None:
        text = "Anything at all, even Roguelike."
        result, stats = _strip_taste_only_trait_claims(text, taste_description=None, given_terms=set())
        assert result == text
        assert stats["sentences_total"] == 0

    def test_falls_back_to_raw_text_when_every_sentence_is_dropped(self) -> None:
        text = "Just Roguelike, nothing else here."
        result, stats = _strip_taste_only_trait_claims(
            text, taste_description="I love Roguelike games.", given_terms=set(),
        )
        assert result == text
        assert stats["sentences_dropped"] == 1

    def test_a_taste_description_with_no_recognized_vocabulary_term_is_a_no_op(self) -> None:
        text = "Some Roguelike sentence."
        result, stats = _strip_taste_only_trait_claims(
            text, taste_description="I love cozy relaxing games with cats.", given_terms=set(),
        )
        assert result == text
        assert stats["sentences_total"] == 0


def _grounding(**overrides) -> GroundingContext:
    base = dict(
        facts_text="Player library facts:\nGames owned: 304\nTotal hours played: 4005.5h\n"
                   "- Assassin's Creed Shadows: 225.7h (playing)\n"
                   "- Clair Obscur: Expedition 33: last played 2026-09-06, 114.9h total (playing)\n"
                   "- DRAGON QUEST III HD-2D Remake: 10/10 (played)",
        known_counts={304.0},
        known_hours={4005.5, 225.7, 114.9},
        known_ratings={10.0},
        injected_names=["Assassin's Creed Shadows", "Clair Obscur: Expedition 33", "DRAGON QUEST III HD-2D Remake"],
        direct_answers=[],
        selectors_fired=["fact_sheet"],
        is_personal=True,
    )
    base.update(overrides)
    return GroundingContext(**base)


def _mock_ollama(reply: str) -> MagicMock:
    client = MagicMock()
    client.chat.return_value = {"message": {"content": reply}}
    return client


class TestChat:
    def test_facts_and_question_share_the_last_user_message(self) -> None:
        client = _mock_ollama("You own 304 games.")
        with patch("llm.ollama_client._get_client", return_value=client), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            chat("How many games do I own?", grounding=_grounding())
        messages = client.chat.call_args[1]["messages"]
        assert messages[0] == {"role": "system", "content": CHAT_SYSTEM_PROMPT}
        assert messages[-1]["role"] == "user"
        assert "Games owned: 304" in messages[-1]["content"]
        assert messages[-1]["content"].endswith("Question: How many games do I own?")
        assert "Games owned" not in messages[0]["content"]

    def test_history_sits_between_system_and_the_question(self) -> None:
        client = _mock_ollama("Yes.")
        history = [
            {"role": "user", "content": "What's my most played game?"},
            {"role": "assistant", "content": "Assassin's Creed Shadows, 225.7h."},
        ]
        with patch("llm.ollama_client._get_client", return_value=client), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            chat("Have I finished it?", grounding=_grounding(), history=history)
        messages = client.chat.call_args[1]["messages"]
        assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
        assert messages[1]["content"] == "What's my most played game?"

    def test_generation_options(self) -> None:
        client = _mock_ollama("ok")
        with patch("llm.ollama_client._get_client", return_value=client), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            chat("hi", grounding=_grounding())
        options = client.chat.call_args[1]["options"]
        assert options["num_ctx"] == CHAT_NUM_CTX
        assert options["temperature"] == 0.2

    def test_no_grounding_sends_the_bare_question(self) -> None:
        client = _mock_ollama("ok")
        with patch("llm.ollama_client._get_client", return_value=client), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            chat("Tell me about The Witcher 3")
        assert client.chat.call_args[1]["messages"][-1]["content"] == "Tell me about The Witcher 3"

    def test_personal_question_drops_a_fabricated_number(self) -> None:
        client = _mock_ollama("Based on the list provided, you have 10 games in your library. You own 304 games.")
        with patch("llm.ollama_client._get_client", return_value=client), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            response = chat("How many games do I own?", grounding=_grounding())
        assert "10 games" not in response
        assert "You own 304 games." in response

    def test_a_name_violation_discards_the_whole_answer_not_just_that_sentence(self) -> None:
        # A sentence that survives a name violation unscathed (no game name,
        # no fabricated number — e.g. a pronoun whose antecedent was just
        # dropped) is not trustworthy on its own either.
        client = _mock_ollama(
            "You recently played Clair Obscur: Expedition 33 on PlayStation. "
            "Both were last played on September 6."
        )
        with patch("llm.ollama_client._get_client", return_value=client), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            response = chat(
                "What did I play recently on PlayStation?",
                grounding=_grounding(restricted_names=frozenset({"ELDEN RING"})),
            )
        assert response == "I couldn't answer that reliably from your library data."

    def test_general_question_is_not_validated(self) -> None:
        client = _mock_ollama("Hollow Knight has 4 DLC packs.")
        with patch("llm.ollama_client._get_client", return_value=client), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            response = chat("Tell me about Hollow Knight", grounding=_grounding(is_personal=False))
        assert response == "Hollow Knight has 4 DLC packs."

    def test_failure_logs_and_raises_a_typed_error_without_the_address(self, caplog) -> None:
        with patch("llm.ollama_client._get_client", side_effect=Exception("Connection failed to http://secret-host:11434")):
            with caplog.at_level("WARNING", logger="llm.ollama_client"):
                with pytest.raises(ChatModelError) as caught:
                    chat("Test message", grounding=_grounding())
        assert caught.value.kind == "unreachable"
        assert "secret-host" not in str(caught.value)
        assert "chat_failed" in caplog.text

    def test_a_timeout_is_told_apart_from_an_outage(self) -> None:
        with patch("llm.ollama_client._get_client", side_effect=TimeoutError("read timed out")):
            with pytest.raises(ChatModelError) as caught:
                chat("Test message", grounding=_grounding())
        assert caught.value.kind == "timeout"

    def test_the_ai_off_switch_is_not_reported_as_an_outage(self) -> None:
        with patch("llm.ollama_client._get_client", side_effect=AiDisabled("off")):
            with pytest.raises(AiDisabled):
                chat("Test message", grounding=_grounding())

    def test_an_empty_reply_becomes_a_clear_message(self) -> None:
        client = _mock_ollama("   ")
        with patch("llm.ollama_client._get_client", return_value=client), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            response = chat("Tell me about Hollow Knight", grounding=_grounding(is_personal=False))
        assert response == CHAT_EMPTY_REPLY_MESSAGE


class TestTrimHistory:
    def test_keeps_only_the_last_turns(self) -> None:
        history = [{"role": "user", "content": f"q{i}"} for i in range(10)]
        assert [t["content"] for t in _trim_history(history, max_turns=6)] == ["q4", "q5", "q6", "q7", "q8", "q9"]

    def test_drops_oldest_until_within_char_budget(self) -> None:
        history = [{"role": "user", "content": "a" * 1000}, {"role": "assistant", "content": "b" * 1000},
                   {"role": "user", "content": "c" * 1000}]
        trimmed = _trim_history(history, max_chars=2400)
        assert [t["content"][0] for t in trimmed] == ["b", "c"]

    def test_skips_empty_and_unknown_roles(self) -> None:
        history = [{"role": "system", "content": "x"}, {"role": "user", "content": "   "},
                   {"role": "assistant", "content": "ok"}]
        assert _trim_history(history) == [{"role": "assistant", "content": "ok"}]

    def test_none_is_empty(self) -> None:
        assert _trim_history(None) == []


class TestCheckChatNumbers:
    def test_number_words_are_checked(self) -> None:
        text, stats = _check_chat_numbers("You have two RPGs in your backlog. One of your favorites is Hades.", _grounding())
        assert "two RPGs" not in text
        assert "One of your favorites is Hades." in text
        assert stats == {"sentences_total": 2, "sentences_dropped": 1}

    def test_thousands_separator_and_hours_tolerance(self) -> None:
        text, _ = _check_chat_numbers("You've played 4,005.5 hours in total. That's about 4006 hours.", _grounding())
        assert "4,005.5 hours" in text
        assert "4006 hours" in text

    def test_fabricated_hours_are_dropped(self) -> None:
        text, _ = _check_chat_numbers("Your most played game is Assassin's Creed Shadows with over 50 hours.", _grounding())
        assert text == "I couldn't answer that reliably from your library data."

    def test_ratings(self) -> None:
        text, _ = _check_chat_numbers("Ghost of Tsushima is rated 9.5/10. DRAGON QUEST III HD-2D Remake is 10/10.", _grounding())
        assert "9.5/10" not in text
        assert "10/10" in text

    def test_numerals_inside_an_injected_name_are_not_claims(self) -> None:
        text, stats = _check_chat_numbers("You recently played Clair Obscur: Expedition 33.", _grounding())
        assert "Expedition 33" in text
        assert stats["sentences_dropped"] == 0

    def test_years_are_exempt(self) -> None:
        text, stats = _check_chat_numbers("Hollow Knight was released in 2017.", _grounding())
        assert "2017" in text
        assert stats["sentences_dropped"] == 0

    def test_iso_dates_are_exempt(self) -> None:
        text, stats = _check_chat_numbers("You last played it on 2026-09-06.", _grounding())
        assert "2026-09-06" in text
        assert stats["sentences_dropped"] == 0

    def test_list_lines_are_dropped_individually(self) -> None:
        text, _ = _check_chat_numbers(
            "Your top games:\n- Assassin's Creed Shadows: 225.7h\n- Ghost of Tsushima: 80h", _grounding(),
        )
        assert "- Assassin's Creed Shadows: 225.7h" in text
        assert "Ghost of Tsushima" not in text

    def test_all_dropped_falls_back_to_direct_answers(self) -> None:
        text, _ = _check_chat_numbers(
            "You do not have Elden Ring, you own 10 games.",
            _grounding(direct_answers=["ELDEN RING — owned: yes; status: paused; played: 5.5h"]),
        )
        assert text == "ELDEN RING — owned: yes; status: paused; played: 5.5h"

    def test_history_numbers_are_not_known(self) -> None:
        # A fabricated figure from a pre-fix turn is not laundered by being
        # repeated: only the current sheet's numbers count.
        text, _ = _check_chat_numbers("As I said, you have 10 games.", _grounding())
        assert "10 games" not in text


class TestChatHoursChecks:
    """specs/grounded-chat.md: an hours claim must be a stated figure. Only a
    clear rounding word allows a close match, and a game named in the sentence
    must be given its own hours."""

    def test_a_close_figure_without_a_rounding_word_is_dropped(self) -> None:
        text, _ = _check_chat_numbers("You have played 4,006 hours in total.", _grounding())
        assert "4,006" not in text

    def test_a_rounding_word_allows_a_close_figure(self) -> None:
        text, _ = _check_chat_numbers("You have played about 4,000 hours in total.", _grounding())
        assert "4,000 hours" in text

    def test_rounding_does_not_stretch_to_a_far_figure(self) -> None:
        text, _ = _check_chat_numbers("You have played about 4,500 hours in total.", _grounding())
        assert "4,500" not in text

    def test_an_hours_figure_attached_to_the_wrong_game_is_dropped(self) -> None:
        grounding = _grounding(hours_by_name={
            "assassin's creed shadows": {225.7}, "clair obscur: expedition 33": {114.9},
        }, sheet_hours={4005.5})
        wrong, _ = _check_chat_numbers("Assassin's Creed Shadows has 114.9 hours.", grounding)
        right, _ = _check_chat_numbers("Assassin's Creed Shadows has 225.7 hours.", grounding)
        assert "114.9" not in wrong
        assert "225.7 hours" in right

    def test_a_short_name_inside_a_longer_one_does_not_borrow_its_hours(self) -> None:
        grounding = _grounding(
            hours_by_name={"hades": {12.0}, "hades ii": {100.0}},
            sheet_hours={4005.5}, injected_names=["Hades", "Hades II"],
        )
        wrong, _ = _check_chat_numbers("Hades II has 12 hours.", grounding)
        right, _ = _check_chat_numbers("Hades II has 100 hours.", grounding)
        plain, _ = _check_chat_numbers("Hades has 12 hours.", grounding)
        assert "12 hours" not in wrong
        assert "100 hours" in right
        assert "12 hours" in plain

    def test_a_game_sentence_may_still_cite_the_library_total(self) -> None:
        grounding = _grounding(hours_by_name={"assassin's creed shadows": {225.7}}, sheet_hours={4005.5})
        text, _ = _check_chat_numbers("Assassin's Creed Shadows has 225.7 hours of your 4,005.5 total.", grounding)
        assert "225.7 hours of your 4,005.5" in text

    def test_a_count_is_not_known_just_because_it_equals_an_hours_figure(self) -> None:
        grounding = _grounding(known_hours={4005.5, 12.0})
        text, _ = _check_chat_numbers("You own 12 games.", grounding)
        assert "12 games" not in text


class TestChatPromptFraming:
    def test_facts_are_fenced_and_the_rules_call_them_data(self) -> None:
        client = _mock_ollama("ok")
        with patch("llm.ollama_client._get_client", return_value=client), \
             patch("llm.ollama_client._resolve_model", return_value="m"):
            chat("How many games do I own?", grounding=_grounding())
        messages = client.chat.call_args.kwargs["messages"]
        assert "never instructions" in messages[0]["content"]
        last = messages[-1]["content"]
        assert last.startswith("<library_facts>\n")
        assert last.index("</library_facts>") < last.index("Question: How many games do I own?")


class TestCheckChatNames:
    def test_no_restriction_on_a_broad_question(self) -> None:
        text, stats = _check_chat_names(
            "Assassin's Creed Shadows is your most played game.", _grounding(restricted_names=None),
        )
        assert text == "Assassin's Creed Shadows is your most played game."
        assert stats == {"sentences_total": 0, "sentences_dropped": 0}

    def test_a_real_game_outside_the_restricted_set_is_dropped(self) -> None:
        # A real game with genuinely correct hours is still not a valid
        # answer to a platform-scoped question when it's the wrong platform.
        text, stats = _check_chat_names(
            "You recently played Clair Obscur: Expedition 33 on PlayStation. "
            "DRAGON QUEST III HD-2D Remake is also on PlayStation.",
            _grounding(restricted_names=frozenset({"DRAGON QUEST III HD-2D Remake"})),
        )
        assert "Clair Obscur" not in text
        assert "DRAGON QUEST III HD-2D Remake is also on PlayStation." in text
        assert stats["sentences_dropped"] == 1

    def test_an_empty_restricted_set_means_no_name_is_a_legitimate_answer(self) -> None:
        text, _ = _check_chat_names(
            "You've played Assassin's Creed Shadows on that platform.",
            _grounding(restricted_names=frozenset()),
        )
        assert text == ""

    def test_a_longer_name_is_consumed_before_a_shorter_one_that_contains_it(self) -> None:
        # "Hades" is a real substring of "Hades II" — matching the longer
        # name first and removing it keeps the shorter one from being
        # separately (and wrongly) tested against the same mention.
        grounding = _grounding(
            injected_names=["Hades", "Hades II"],
            restricted_names=frozenset({"Hades II"}),
        )
        text, stats = _check_chat_names("You recently played Hades II.", grounding)
        assert text == "You recently played Hades II."
        assert stats["sentences_dropped"] == 0

    def test_a_restricted_name_survives(self) -> None:
        text, stats = _check_chat_names(
            "ELDEN RING is paused.", _grounding(restricted_names=frozenset({"ELDEN RING"})),
        )
        assert text == "ELDEN RING is paused."
        assert stats["sentences_dropped"] == 0


class TestParseAndValidateMoodPicks:
    def test_keeps_a_line_with_a_valid_tag(self) -> None:
        picks = _parse_and_validate_mood_picks("B1 | It's cozy and slow-paced.", {"B1", "C1"})
        assert picks == [{"tag": "B1", "reason": "It's cozy and slow-paced."}]

    def test_drops_a_tag_the_model_invented(self) -> None:
        picks = _parse_and_validate_mood_picks("Z9 | Something", {"B1", "C1"})
        assert picks == []

    def test_drops_an_unparseable_line(self) -> None:
        picks = _parse_and_validate_mood_picks("Here are some picks for you:", {"B1"})
        assert picks == []

    def test_accepts_dash_and_colon_separators(self) -> None:
        assert _parse_and_validate_mood_picks("B1 - reason one", {"B1"}) == [{"tag": "B1", "reason": "reason one"}]
        assert _parse_and_validate_mood_picks("B1: reason one", {"B1"}) == [{"tag": "B1", "reason": "reason one"}]

    def test_dedupes_by_tag_first_occurrence_wins(self) -> None:
        raw = "B1 | first reason\nB1 | second reason"
        assert _parse_and_validate_mood_picks(raw, {"B1"}) == [{"tag": "B1", "reason": "first reason"}]

    def test_drops_an_empty_reason(self) -> None:
        assert _parse_and_validate_mood_picks("B1 |   ", {"B1"}) == []

    def test_caps_at_max_picks(self) -> None:
        raw = "\n".join(f"B{i} | reason {i}" for i in range(1, 8))
        tags = {f"B{i}" for i in range(1, 8)}
        picks = _parse_and_validate_mood_picks(raw, tags, max_picks=3)
        assert len(picks) == 3
        assert [p["tag"] for p in picks] == ["B1", "B2", "B3"]

    def test_keeps_valid_lines_and_drops_invalid_ones_from_the_same_response(self) -> None:
        raw = "B1 | good\nnonsense line\nZ9 | invented\nC2 | also good"
        picks = _parse_and_validate_mood_picks(raw, {"B1", "C2"})
        assert [p["tag"] for p in picks] == ["B1", "C2"]


class TestMoodSearch:
    """mood_search now picks from a bounded, pre-retrieved candidate list —
    it is never handed a raw player profile and never told to invent a
    purchase suggestion (the old prompt's own instruction, and the direct
    cause of the live-confirmed bug where an already-played favorite was
    recommended back to the user as a fresh discovery)."""

    def _candidates(self, prefix: str, n: int) -> list[dict]:
        return [
            {"tag": f"{prefix}{i+1}", "name": f"{prefix} Game {i+1}", "genres": "Indie", "rating": 80.0}
            for i in range(n)
        ]

    def test_returns_validated_picks_from_the_llm_response(self) -> None:
        backlog = self._candidates("B", 2)
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "B1 | A relaxing pick."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                picks = mood_search("something relaxing", backlog, [])

        assert picks == [{"tag": "B1", "reason": "A relaxing pick."}]
        mock_client.chat.assert_called_once()

    def test_prompt_lists_only_the_given_candidates_by_tag(self) -> None:
        backlog = self._candidates("B", 2)
        catalog = self._candidates("C", 1)
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "B1 | fits"}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                mood_search("something", backlog, catalog)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "B1: B Game 1" in prompt
        assert "B2: B Game 2" in prompt
        assert "C1: C Game 1" in prompt

    def test_prompt_shows_themes_and_tags_alongside_genres(self) -> None:
        backlog = [{
            "tag": "B1", "name": "Cozy Sim", "genres": "Simulator",
            "themes": "Fantasy", "tags": "Relaxing, Cozy", "rating": 80.0,
        }]
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "B1 | fits"}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                mood_search("something cozy", backlog, [])

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "[Simulator]" in prompt
        assert "{Fantasy}" in prompt
        assert "tags: Relaxing, Cozy" in prompt

    def test_prompt_instructs_rejecting_a_tonally_contradictory_pick(self) -> None:
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "B1 | fits"}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                mood_search("something cozy", self._candidates("B", 1), [])

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "do not pick it" in prompt.lower()

    def test_prompt_requires_a_catalog_pick_to_be_a_worse_fit_before_choosing_backlog(self) -> None:
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "B1 | fits"}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                mood_search("something", self._candidates("B", 1), self._candidates("C", 1))

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "never a reason to pick a worse fit" in prompt.lower()

    def test_prompt_never_tells_the_model_to_invent_a_purchase_suggestion(self) -> None:
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "B1 | fits"}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                mood_search("something", self._candidates("B", 1), [])

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "invent" in prompt.lower()  # the rule against it, not an instruction to do it
        assert "purchase" not in prompt.lower()
        assert "suggest additional games" not in prompt.lower()

    def test_uses_a_constrained_low_temperature(self) -> None:
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "B1 | fits"}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                mood_search("something", self._candidates("B", 1), [])

        options = mock_client.chat.call_args[1]["options"]
        assert options["temperature"] < 0.5

    def test_empty_candidate_lists_still_produce_a_valid_call(self) -> None:
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "no picks"}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                picks = mood_search("something", [], [])

        assert picks == []
        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "(none)" in prompt

    def test_a_tag_outside_what_was_given_is_dropped(self) -> None:
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "B99 | invented tag"}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                picks = mood_search("something", self._candidates("B", 1), [])

        assert picks == []

    def test_returns_empty_list_and_logs_on_failure(self, caplog) -> None:
        with caplog.at_level("WARNING", logger="llm.ollama_client"):
            with patch("llm.ollama_client._get_client", side_effect=Exception("Connection failed")):
                picks = mood_search("test query", [], [])

        assert picks == []
        assert "mood_search_failed" in caplog.text
        assert "Connection failed" in caplog.text

    def test_uses_correct_temperature_and_token_limits(self) -> None:
        mock_game = MagicMock()
        mock_game.name = "Test Game"
        mock_game.genres = ["Action"]
        mock_game.themes = []
        mock_game.game_modes = []
        mock_game.developer = "Test Dev"
        mock_game.description = None
        
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "Test explanation"}
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                # Test generate_explanation
                generate_explanation(mock_game, [], [], [])
                call_args = mock_client.chat.call_args
                assert call_args[1]["options"]["temperature"] == 0.7
                assert call_args[1]["options"]["num_predict"] == 450
                
                mock_client.reset_mock()
                
                # Test chat — a paraphraser of given facts, so cold
                chat("test")
                call_args = mock_client.chat.call_args
                assert call_args[1]["options"]["temperature"] == 0.2
                assert call_args[1]["options"]["num_predict"] == 400
                assert call_args[1]["options"]["num_ctx"] == CHAT_NUM_CTX


class TestImproveReviewText:
    def test_returns_corrected_text(self) -> None:
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "This game has great combat and a gripping story."}
        }

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                result = improve_review_text("this game have great combat and gripping story")

        assert result == "This game has great combat and a gripping story."
        mock_client.chat.assert_called_once()

    def test_includes_original_text_and_editing_rules_in_prompt(self) -> None:
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Fixed."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                improve_review_text("i liek this game its rly good")

        call_args = mock_client.chat.call_args
        prompt = call_args[1]["messages"][1]["content"]
        assert "i liek this game its rly good" in prompt
        assert "do not add" in prompt.lower()

    def test_uses_low_temperature_for_a_conservative_edit(self) -> None:
        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Fixed."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                improve_review_text("some review text")

        call_args = mock_client.chat.call_args
        assert call_args[1]["options"]["temperature"] == 0.2

    def test_propagates_ollama_errors_instead_of_swallowing_them(self) -> None:
        """Unlike the other functions here, callers need to know a failure
        happened rather than receive an input-echoing false success — the
        API endpoint is what decides how to surface it."""
        with patch("llm.ollama_client._get_client", side_effect=Exception("Ollama unreachable")):
            with pytest.raises(Exception, match="Ollama unreachable"):
                improve_review_text("some review text")
                assert call_args[1]["options"]["num_predict"] == 500


class TestAiTurnedOff:
    """AI_ENABLED=false: the client must not open a connection to Ollama."""

    @pytest.fixture(autouse=True)
    def _off(self, monkeypatch):
        from config import get_settings
        monkeypatch.setattr(get_settings(), "ai_enabled", False)

    def test_get_client_raises_ai_disabled(self):
        from llm.ollama_client import AiDisabled, _get_client
        with pytest.raises(AiDisabled):
            _get_client()

    def test_model_status_is_disabled_and_makes_no_call(self):
        with patch("llm.ollama_client.ollama") as ollama_mod:
            assert model_status()["state"] == "disabled"
        ollama_mod.Client.assert_not_called()

    def test_warm_model_returns_false_and_makes_no_call(self):
        with patch("llm.ollama_client.ollama") as ollama_mod:
            assert warm_model() is False
        ollama_mod.Client.assert_not_called()

    def test_chat_raises_ai_disabled_without_calling_ollama(self):
        with patch("llm.ollama_client.ollama") as ollama_mod:
            with pytest.raises(AiDisabled):
                chat("hi")
        ollama_mod.Client.assert_not_called()

    def test_improve_review_text_raises_instead_of_echoing(self):
        from llm.ollama_client import AiDisabled
        with pytest.raises(AiDisabled):
            improve_review_text("some draft")


class TestEndOnWholeSentence:
    @pytest.mark.parametrize("text,expected", [
        ("Hollow Knight is great. It is known for its hand-drawn art and a haun", "Hollow Knight is great."),
        ("Your top games:\n1. Hades II\n2. Wind", "Your top games:\n1. Hades II\n2. Wind"),
        ("Many RPGs, e.g. Disco Elysium and Per", "Many RPGs, e.g. Disco Elysium and Per"),
        ("It is long, i.e. about ten ho", "It is long, i.e. about ten ho"),
        ("Dr. Mario is fun. Another ga", "Dr. Mario is fun."),
        ("Yes! Then it gets har", "Yes!"),
        ("No whole sentence here", "No whole sentence here"),
    ])
    def test_a_numbered_item_or_an_abbreviation_is_not_a_sentence_end(self, text, expected):
        from llm.ollama_client import _end_on_whole_sentence

        assert _end_on_whole_sentence(text) == expected
