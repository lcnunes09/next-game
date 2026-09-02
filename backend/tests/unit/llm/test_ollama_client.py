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
    _resolve_model,
    _strip_cross_attributed_sentences,
    _strip_taste_only_trait_claims,
    _check_numeric_claims,
    generate_explanation,
    generate_grounded_explanation,
    GroundedExplanation,
    generate_continue_playing_nudge,
    chat,
    mood_search,
    improve_review_text,
    FALLBACK_MODEL,
    SYSTEM_PROMPT,
)
from services.completion import CompletionSignal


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


class TestStripCrossAttributedSentences:
    """Deterministic backstop for the specific hallucination confirmed live
    on Stellar Blade: even with an explicit prompt rule against it, the
    model sometimes still wrote a sentence attributing a descriptor that
    only ever describes the recommended game (from its own reviews/tags)
    to a different game named in the player's profile — e.g. "the
    souls-like gameplay you enjoyed in NieR:Automata". Roughly half of a
    handful of live regenerations still had it in some form even after two
    rounds of prompt tightening, so this doesn't rely on the model
    complying — it drops any sentence caught making the claim."""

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
        # Phase 4's grounding score reads directly off these counts.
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
        """Confirmed live, recommending Divinity: Original Sin (Classic):
        "The co-op multiplayer mode in Divinity... allows you to team up
        with a friend... similar to how you enjoy playing Assassin's Creed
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
        """Confirmed live: the stored name is "Assassin’s Creed Shadows"
        (curly U+2019 apostrophe), but the model's own generated text used
        a plain ASCII apostrophe — the mismatch silently broke the name
        match, letting the exact co-op misattribution above straight
        through undetected in production."""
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
        """Confirmed live: the stored name is "Vampire Crawlers: The Turbo
        Wildcard from Vampire Survivors", but the model referred to it as
        just "Vampire Survivors" (the base game) — the mismatch silently
        broke the name match, letting a fabricated "Souls-like" claim
        through undetected in production."""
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
        """Confirmed live, recommending Grim Dawn with two "most similar"
        games named together: "action, fantasy, and horror themes just
        like Stardew Valley" — Horror and Action are real shared themes
        with Terraria (the other named game), not with Stardew Valley
        (whose only real overlap is Fantasy). Generalizes the fixed-term
        guard using the actual per-game overlap facts instead of a
        hand-maintained word list."""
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
        """Confirmed live with Qwen2.5: "both of which ... open-world
        exploration" attributed Open world (real for Terraria, NOT for
        Stardew Valley) to the wrong game — the stated fact is "Open
        world" (a space), the model wrote "open-world" (a hyphen), and the
        mismatch silently broke the match."""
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
    """Phase 4 Tier B: a rating- or hours-shaped number the model states
    that doesn't match a real figure actually given in this explanation's
    own prompt is dropped — the class of claim that was previously
    entirely unguarded."""

    def test_matching_hours_claim_is_kept(self) -> None:
        text = "You've put 45 hours into this kind of game before."
        result, stats = _check_numeric_claims(text, known_percentages=set(), known_hours={45})
        assert result == text
        assert stats == {"sentences_total": 1, "sentences_dropped": 0, "drop_reasons": []}

    def test_bare_hour_shorthand_is_recognized(self) -> None:
        """Confirmed live: the pattern required a literal "r" after "h"
        ("hr"/"hrs"/"hour"/"hours") and missed bare "200h" entirely — the
        exact shorthand this file's own prompts use to state hours (e.g.
        generate_continue_playing_nudge's "They've played {hours}h
        total"), and therefore the shape a model most often echoes back.
        A claim in this shape must still be checked, not silently ignored."""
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
        """Confirmed live: the model can and does state a specific length
        ("around 40 hours") for a game with no length fact given anywhere
        in the prompt — previously entirely unguarded. Text falls back to
        the original (same never-returns-empty rule as Tier A) since it's
        the only sentence, but the drop still shows up in stats — that's
        what the grounding score actually reads."""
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
        """Confirmed live: grounding a real "Continue Playing" nudge for
        Indiana Jones and the Great Circle with the real facts (81%, 10
        remaining), the model still wrote "just 14 achievements away" —
        neither the rating nor hours pattern ever checked a bare integer
        next to the word "achievement(s)"."""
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
    implementation — it also grades how grounded the result is (Phase 4)."""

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
        """Confirmed live: taste_description is written by the settings UI
        and read by nothing else in the entire backend before this — the
        one thing the player actually told the app about their own taste,
        in their own words."""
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
        """Confirmed live: recommending Hero's Adventure: Road to Passion
        (real genres: RPG, Simulator, Turn-based strategy, Adventure,
        Indie) on the basis of its similarity to a game named only
        "Vampire Survivors" in the prompt, the model called that game
        "role-playing genre" to justify the comparison — its real genres
        were Strategy/Turn-based strategy/Adventure/Indie/Card & Board
        Game, no RPG at all. Nothing in the prompt had ever stated the
        seed game's actual genres, so the model guessed from its own
        training. Stating the real, computed overlap removes the need to
        guess — and gives a specific, real reason instead of a vague one."""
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
        to draw from for a game with no reviews yet — real gap behind a
        real complaint: an explanation reading as generic tag-matching
        ("shares similar genres...") rather than about what the game is."""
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
        """Regression test for a real, confirmed hallucination: recommending
        "Stellar Blade" (developed by SHIFT UP) grounded against the
        player's own "God of War" (developed by Santa Monica Studio) — the
        model claimed a shared developer that does not exist, apparently
        from its own pretrained knowledge of God of War rather than
        anything in the prompt (which never gave it God of War's developer
        to compare against at all). The fact must be computed here, not
        left for the model to infer, and must never fire when it isn't true."""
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
        """Confirmed live, recommending Stellar Blade: the model correctly
        pulled "souls-like" from Stellar Blade's own Steam reviews, then
        rewrote it as "the 'Souls-like' gameplay they experienced in God of
        War" (a profile game named only via its playtime, with no genre/tag/
        review data of its own in the prompt) — and separately invented
        "their reviews of God of War and NieR:Automata" outright, though no
        such reviews exist anywhere in this pipeline. Both fabrications drew
        on the SAME review_block, so both must be explicitly forbidden."""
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


class TestGenerateContinuePlayingNudge:
    def test_includes_playtime_and_staleness_in_prompt(self) -> None:
        mock_game = _game_mock("Clair Obscur: Expedition 33", genres=["RPG"], themes=["Fantasy"])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=120, days_since_played=90)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Clair Obscur: Expedition 33" in prompt
        assert "2.0h" in prompt
        assert "3 months" in prompt

    def test_includes_steam_tags_as_player_tags_in_prompt(self) -> None:
        mock_game = _game_mock("Elden Ring", genres=["RPG"], themes=["Fantasy"], steam_tags=["Souls-like", "Dark Fantasy", "Difficult"])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=120, days_since_played=90)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Player tags: Souls-like, Dark Fantasy, Difficult" in prompt

    def test_uses_days_phrasing_under_two_months(self) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=20)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "20 days" in prompt

    def test_includes_most_similar_to_when_present(self) -> None:
        """most_similar_to is now a plain list of Game objects, already
        gated to a "strong" comparison by the caller — no playtime
        attached, and the shared genres/themes are stated as a real fact."""
        mock_game = _game_mock("Some Game", genres=["RPG", "Action"], themes=["Fantasy"])

        similar_game = _game_mock("Elden Ring", genres=["RPG"], themes=["Fantasy", "Dark Fantasy"])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=60, days_since_played=60,
                    most_similar_to=[similar_game],
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Elden Ring" in prompt
        assert "shares genres RPG and themes Fantasy" in prompt

    def test_no_standout_match_names_no_other_game(self) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "No standout match found elsewhere in their library." in prompt

    def test_never_states_the_closest_match_games_hours(self) -> None:
        """The exact confirmed non-sequitur bug: another game's playtime
        must never reach this prompt at all, in any form."""
        mock_game = _game_mock("Indiana Jones and the Great Circle", genres=[], themes=[])

        similar_game = _game_mock("Assassin's Creed Shadows", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=60, days_since_played=60,
                    most_similar_to=[similar_game],
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        # No figure at all for the OTHER game — only the rules block's own
        # generic instruction about hours-in-another-title may mention it.
        assert "Assassin's Creed Shadows (" not in prompt

    def test_returns_fallback_on_ollama_error(self) -> None:
        mock_game = _game_mock("Portal 2", genres=[], themes=[])

        with patch("llm.ollama_client._get_client", side_effect=Exception("Ollama unreachable")):
            nudge = generate_continue_playing_nudge(mock_game, playtime_minutes=120, days_since_played=90)

        assert "Portal 2" in nudge
        assert "2.0h" in nudge

    def test_fallback_includes_the_completion_fact_when_available(self) -> None:
        """An Ollama outage should degrade to the real achievement figure,
        not back to the exact filler this feature exists to fix."""
        mock_game = _game_mock("Indiana Jones and the Great Circle", genres=[], themes=[])

        with patch("llm.ollama_client._get_client", side_effect=Exception("Ollama unreachable")):
            nudge = generate_continue_playing_nudge(
                mock_game, playtime_minutes=120, days_since_played=90,
                completion=_completion(unlocked=47, total=51, percent=92, remaining=4),
            )

        assert "47 of 51 achievements unlocked (92%)" in nudge

    def test_fallback_includes_hltb_fact_when_available(self) -> None:
        mock_game = _game_mock("Terraria", genres=[], themes=[])

        with patch("llm.ollama_client._get_client", side_effect=Exception("down")):
            nudge = generate_continue_playing_nudge(
                mock_game, playtime_minutes=120, days_since_played=90,
                completion=_completion(kind="hltb", tier="early", percent=None, unlocked=None, total=None,
                                        remaining=None, hours_played=2.0, hltb_main_hours=15.0, hltb_ratio=0.13),
            )

        assert "2.0h" in nudge
        assert "15.0h" in nudge

    # ── Real completion signal grounding ─────────────────────────────────

    def test_achievement_progress_line_states_exact_figures(self) -> None:
        mock_game = _game_mock("Indiana Jones and the Great Circle", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=600, days_since_played=510,
                    completion=_completion(unlocked=47, total=51, percent=92, remaining=4),
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "47 of 51 achievements unlocked (92%)" in prompt

    def test_achievement_progress_line_cites_a_locked_achievement_when_known(self) -> None:
        mock_game = _game_mock("Indiana Jones and the Great Circle", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=600, days_since_played=510,
                    completion=_completion(next_locked_achievement_name="Finish The Story"),
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert 'Still locked: "Finish The Story"' in prompt

    def test_hltb_progress_line_states_two_real_hour_figures_never_a_percent(self) -> None:
        mock_game = _game_mock("Terraria", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=30, days_since_played=839,
                    completion=_completion(kind="hltb", tier="early", percent=None, unlocked=None, total=None,
                                            remaining=None, hours_played=0.5, hltb_main_hours=15.0, hltb_ratio=0.03),
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "0.5h played" in prompt
        assert "about 15.0h" in prompt
        assert "no achievements to measure by" in prompt

    def test_unknown_completion_has_no_progress_line(self) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=60, days_since_played=60,
                    completion=_completion(kind="unknown", tier=None, percent=None, unlocked=None, total=None,
                                            remaining=None, hours_played=None, hltb_main_hours=None, hltb_ratio=None),
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Their own progress in Some Game:" not in prompt

    def test_none_completion_has_no_progress_line(self) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60, completion=None)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Their own progress in Some Game:" not in prompt

    # ── Tone lines per tier ───────────────────────────────────────────────

    @pytest.mark.parametrize("tier,expected_fragment", [
        ("early", "still waiting to be opened"),
        ("midway", "properly into it and stopped mid-run"),
        ("deep", "well past the halfway mark"),
        ("past_main_story", "more time than the typical main story takes"),
    ])
    def test_tone_line_matches_tier(self, tier, expected_fragment) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=60, days_since_played=60,
                    completion=_completion(kind="hltb", tier=tier, percent=None, unlocked=None, total=None,
                                            remaining=None, hours_played=5.0, hltb_main_hours=15.0, hltb_ratio=0.3),
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert expected_fragment in prompt

    def test_complete_tier_has_no_tone_line(self) -> None:
        """Never nudge someone about finishing a game they've finished."""
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=60, days_since_played=60,
                    completion=_completion(tier="complete", percent=100, unlocked=51, total=51, remaining=0),
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Tone:" not in prompt

    def test_edge_of_done_states_exact_remaining_count_and_forbids_speculation(self) -> None:
        mock_game = _game_mock("Indiana Jones and the Great Circle", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=600, days_since_played=510,
                    completion=_completion(unlocked=47, total=51, percent=92, remaining=4),
                    has_dlc=False,
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "4 achievement(s) short of a full clear" in prompt
        assert "Do NOT speculate about why the rest are locked" in prompt
        assert "DLC" not in prompt

    def test_edge_of_done_with_dlc_hedges_never_claims(self) -> None:
        mock_game = _game_mock("Indiana Jones and the Great Circle", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=600, days_since_played=510,
                    completion=_completion(unlocked=47, total=51, percent=92, remaining=4),
                    has_dlc=True,
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "DLC exists for this game" in prompt
        assert 'might be" or "could be' in prompt

    # ── Status line ───────────────────────────────────────────────────────

    def test_paused_status_says_it_was_deliberate(self) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60, status="paused")

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "conscious" in prompt.lower()
        assert "do not imply they forgot it" in prompt.lower()

    def test_playing_status_says_never_closed_out(self) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60, status="playing")

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "never closed it out" in prompt

    # ── Grounding guards applied to the model's own output ───────────────

    def test_a_reply_citing_another_games_hours_is_dropped(self) -> None:
        mock_game = _game_mock("Indiana Jones and the Great Circle", genres=[], themes=[])

        similar_game = _game_mock("Assassin's Creed Shadows", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": (
            "You've got over 200 hours in Assassin's Creed Shadows. "
            "Indiana Jones has been sitting idle, but it's still a great pick!"
        )}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                nudge = generate_continue_playing_nudge(
                    mock_game, playtime_minutes=600, days_since_played=510,
                    most_similar_to=[similar_game],
                )

        assert "200 hours" not in nudge
        assert "great pick" in nudge

    def test_a_reply_stating_the_real_achievement_percent_survives(self) -> None:
        """The regression this whole known_percentages threading exists to
        prevent — a real, verified figure must not be treated the same as
        an unverified one."""
        mock_game = _game_mock("Indiana Jones and the Great Circle", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "You're 92% of the way to a full clear — worth finishing!"}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                nudge = generate_continue_playing_nudge(
                    mock_game, playtime_minutes=600, days_since_played=510,
                    completion=_completion(unlocked=47, total=51, percent=92, remaining=4),
                )

        assert "92%" in nudge

    def test_a_reply_stating_an_unverified_percent_is_dropped(self) -> None:
        mock_game = _game_mock("Indiana Jones and the Great Circle", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "You're 50% of the way there. Worth a look!"}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                nudge = generate_continue_playing_nudge(
                    mock_game, playtime_minutes=600, days_since_played=510,
                    completion=_completion(unlocked=47, total=51, percent=92, remaining=4),
                )

        assert "50%" not in nudge
        assert "Worth a look" in nudge

    def test_a_hallucinated_achievement_count_is_dropped_end_to_end(self) -> None:
        """The exact confirmed live bug, reproduced end to end: grounded
        with the real remaining count (10), the model still invented a
        different one ("14 achievements away")."""
        mock_game = _game_mock("Indiana Jones and the Great Circle", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": (
            "You've unlocked 81% of Indiana Jones and the Great Circle. "
            "Just 14 achievements away from a full clear!"
        )}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                nudge = generate_continue_playing_nudge(
                    mock_game, playtime_minutes=3540, days_since_played=523,
                    completion=_completion(unlocked=45, total=55, percent=81, remaining=10, tier="deep"),
                )

        assert "14 achievements" not in nudge
        assert "81%" in nudge

    def test_a_hallucinated_remaining_count_not_adjacent_to_the_word_is_also_dropped(self) -> None:
        """Re-verifying live after the fix above, the model found a second
        way to state the same wrong number: "...achievements, leaving just
        14 more!" — "achievement(s)" appears in the sentence, just not
        immediately next to the fabricated "14" this time, so the original
        adjacent-word-only pattern missed it."""
        mock_game = _game_mock("Indiana Jones and the Great Circle", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": (
            "You've unlocked 81% of Indiana Jones and the Great Circle's achievements, leaving just 14 more! "
            "Dive back in and finish the job."
        )}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                nudge = generate_continue_playing_nudge(
                    mock_game, playtime_minutes=3540, days_since_played=523,
                    completion=_completion(unlocked=45, total=55, percent=81, remaining=10, tier="deep"),
                )

        assert "14 more" not in nudge
        assert "Dive back in and finish the job." in nudge

    def test_a_correct_remaining_count_not_adjacent_to_the_word_survives(self) -> None:
        mock_game = _game_mock("Indiana Jones and the Great Circle", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": (
            "You've unlocked 81% of Indiana Jones and the Great Circle's achievements, leaving just 10 more! "
            "Dive back in and finish the job."
        )}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                nudge = generate_continue_playing_nudge(
                    mock_game, playtime_minutes=3540, days_since_played=523,
                    completion=_completion(unlocked=45, total=55, percent=81, remaining=10, tier="deep"),
                )

        assert "leaving just 10 more!" in nudge

    # ── Quality/taste-fit/relevance material (the "why come back" fix) ────

    def test_quality_line_states_igdb_rating_when_rating_count_is_high_enough(self) -> None:
        mock_game = _game_mock("Hades", genres=[], themes=[], igdb_rating=93.4, igdb_rating_count=500)

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "IGDB rating: 93/100." in prompt

    def test_quality_line_omits_rating_below_the_rating_count_floor(self) -> None:
        """A handful of votes shouldn't read as a settled verdict."""
        mock_game = _game_mock("Obscure Game", genres=[], themes=[], igdb_rating=99.0, igdb_rating_count=3)

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "IGDB rating" not in prompt

    @pytest.mark.parametrize("sentiment,expected_fragment", [
        (0.7, "overwhelmingly positive"),
        (0.3, "lean positive"),
        (-0.4, "mixed-to-negative"),
    ])
    def test_quality_line_states_review_sentiment(self, sentiment, expected_fragment) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[], review_sentiment_score=sentiment)

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert expected_fragment in prompt

    def test_quality_line_omits_near_zero_sentiment(self) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[], review_sentiment_score=0.05)

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "This game's own track record: " not in prompt

    def test_quality_line_states_length_fit_when_close_to_typical_playtime(self) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[], hltb_main=14.0)

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=60, days_since_played=60, user_avg_playtime_hours=15.0,
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "~14h" in prompt
        assert "close to the length of games you typically finish" in prompt

    def test_quality_line_flags_a_much_longer_than_typical_game(self) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[], hltb_main=80.0)

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=60, days_since_played=60, user_avg_playtime_hours=15.0,
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "runs longer than what you usually play" in prompt

    def test_no_track_record_line_when_no_quality_data_at_all(self) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "This game's own track record: " not in prompt

    def test_includes_story_premise_when_present(self) -> None:
        mock_game = _game_mock(
            "Hades", genres=[], themes=[],
            description="Defy the god of the dead as you hack and slash out of the Underworld.",
        )

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Story/premise: Defy the god of the dead" in prompt

    def test_includes_taste_description_when_set(self) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=60, days_since_played=60,
                    taste_description="I love tough, atmospheric games with real consequences.",
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert 'In their own words, the player describes their taste as: "I love tough' in prompt

    def test_omits_taste_description_line_when_not_set(self) -> None:
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert 'describes their taste as: "' not in prompt

    def test_includes_game_reviews_when_provided(self) -> None:
        mock_game = _game_mock("Hades", genres=["Roguelike"], themes=[])
        mock_review = MagicMock()
        mock_review.review_text = "Amazing combat and story!"
        mock_review.voted_up = True

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                with patch("services.rag.format_reviews_for_prompt", return_value="Review: Amazing combat"):
                    generate_continue_playing_nudge(
                        mock_game, playtime_minutes=60, days_since_played=60, game_reviews=[mock_review],
                    )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "Review: Amazing combat" in prompt

    def test_omits_review_block_when_no_reviews_given(self) -> None:
        """An Xbox/PSN-only game (no Steam appid) never gets game_reviews
        populated by the caller — confirm the nudge degrades cleanly."""
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60, game_reviews=[])

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "(these quotes are about" not in prompt

    def test_closest_match_rule_frames_it_as_a_real_reason_not_just_an_anchor(self) -> None:
        """The upgraded rule text itself — the previous round's rule that
        forced the comparison to be 'only a taste anchor... never the
        reason to return' is exactly what this iteration relaxes, while
        the hours-comparison ban (the original bug's mechanism) stays."""
        mock_game = _game_mock("Some Game", genres=["RPG"], themes=["Fantasy"])
        similar_game = _game_mock("Elden Ring", genres=["RPG"], themes=["Fantasy"])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=60, days_since_played=60, most_similar_to=[similar_game],
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "it's a real reason to give this a chance, not just a decorative anchor" in prompt
        assert "naming any number for that game at all" in prompt

    def test_task_line_requires_a_later_sentence_beyond_the_progress_hook(self) -> None:
        """Confirmed live: even with real rating/reviews/taste-fit material
        in the prompt, the model sometimes spent the entire nudge on the
        progress figure alone (Terraria, 3 regenerations in a row). The
        earlier rules only ever said the model 'may' use this material —
        this makes doing so mandatory, not optional."""
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60)

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "At least one LATER sentence is mandatory" in prompt
        assert "does not complete the task" in prompt

    # ── Taste-only trait claims (self-attribution fabrication) ────────────

    def test_rule_forbids_crediting_the_game_with_an_unconfirmed_taste_trait(self) -> None:
        mock_game = _game_mock("Windbound", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Nudge text."}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                generate_continue_playing_nudge(
                    mock_game, playtime_minutes=60, days_since_played=60,
                    taste_description="I love Roguelike and open world games.",
                )

        prompt = mock_client.chat.call_args[1]["messages"][1]["content"]
        assert "NEVER credit Windbound itself with a genre/trait mentioned there" in prompt

    def test_a_reply_crediting_the_game_with_an_unconfirmed_taste_trait_is_dropped(self) -> None:
        """The exact confirmed live bug: nudging Windbound (real Genres/
        Themes/Player tags given: RPG, Adventure, Indie / Action, Survival
        — no Roguelike, no Open world anywhere in them), the model wrote
        "just like the Roguelike and open world games you love" — both
        terms borrowed straight from taste_description, never confirmed
        for this specific game."""
        mock_game = _game_mock(
            "Windbound", genres=["Role-playing (RPG)", "Adventure", "Indie"], themes=["Action", "Survival"],
        )

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": (
            "You've barely started Windbound. It's an immersive RPG adventure with survival elements, "
            "just like the Roguelike and open world games you love."
        )}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                nudge = generate_continue_playing_nudge(
                    mock_game, playtime_minutes=60, days_since_played=60,
                    taste_description="I love Roguelike and open world games.",
                )

        assert "Roguelike" not in nudge
        assert "open world" not in nudge.lower()
        assert "You've barely started Windbound" in nudge

    def test_a_taste_trait_confirmed_for_the_game_survives(self) -> None:
        """The same word, but this time it's real — actually listed in the
        game's own Themes — must not be dropped just because it also
        happens to appear in taste_description."""
        mock_game = _game_mock("Some Open World Game", genres=["Adventure"], themes=["Open world"])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": (
            "You've barely started this. It's a real open world adventure, just like you love."
        )}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                nudge = generate_continue_playing_nudge(
                    mock_game, playtime_minutes=60, days_since_played=60,
                    taste_description="I love open world games.",
                )

        assert "open world" in nudge.lower()

    def test_no_taste_only_check_without_a_taste_description(self) -> None:
        """_strip_taste_only_trait_claims must be a no-op, not a crash,
        when there's nothing to compare against."""
        mock_game = _game_mock("Some Game", genres=[], themes=[])

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "Roguelike vibes all around, give it a shot!"}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                nudge = generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60)

        assert "Roguelike vibes" in nudge

    def test_a_stated_igdb_rating_survives_tier_b_when_it_matches_the_real_figure(self) -> None:
        mock_game = _game_mock("Hades", genres=[], themes=[], igdb_rating=93.0, igdb_rating_count=500)

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "It's rated 93/100 — well worth another run!"}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                nudge = generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60)

        assert "93/100" in nudge

    def test_a_stated_igdb_rating_is_dropped_when_it_does_not_match_the_real_figure(self) -> None:
        mock_game = _game_mock("Hades", genres=[], themes=[], igdb_rating=93.0, igdb_rating_count=500)

        mock_client = MagicMock()
        mock_client.chat.return_value = {"message": {"content": "It's rated 60/100. Worth another run!"}}

        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                nudge = generate_continue_playing_nudge(mock_game, playtime_minutes=60, days_since_played=60)

        assert "60/100" not in nudge
        assert "Worth another run" in nudge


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


class TestChat:
    def test_sends_message_to_ollama(self) -> None:
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "The Witcher 3 is an open-world RPG."}
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                response = chat("Tell me about The Witcher 3")
                
                assert "Witcher 3" in response or "RPG" in response
                mock_client.chat.assert_called_once()

    def test_includes_context_games_in_system_prompt(self) -> None:
        mock_game1 = MagicMock()
        mock_game1.name = "Portal 2"
        mock_game2 = MagicMock()
        mock_game2.name = "Half-Life 2"
        context_games = [mock_game1, mock_game2]
        
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "Both are Valve classics."}
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                response = chat("What do these games have in common?", context_games)
                
                # Verify context was included
                call_args = mock_client.chat.call_args
                system_message = call_args[1]["messages"][0]["content"]
                assert "Portal 2" in system_message
                assert "Half-Life 2" in system_message

    def test_returns_error_message_on_failure(self) -> None:
        with patch("llm.ollama_client._get_client", side_effect=Exception("Connection failed")):
            response = chat("Test message")
            
            assert "couldn't process" in response
            assert "Ollama" in response

    def test_limits_context_games_to_10(self) -> None:
        context_games = [type("Game", (), {"name": f"Game {i}"})() for i in range(20)]
        
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "Test response"}
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                chat("Test", context_games)
                
                call_args = mock_client.chat.call_args
                system_message = call_args[1]["messages"][0]["content"]
                # Should only include first 10
                assert "Game 0" in system_message
                assert "Game 9" in system_message
                assert "Game 10" not in system_message


class TestMoodSearch:
    def test_prioritizes_backlog_games(self) -> None:
        player_profile = {
            "backlog": [
                ("Hollow Knight", "Metroidvania, Platform"),
                ("Celeste", "Platform, Indie"),
            ],
            "played": [("Portal 2", 20)],
            "favorites": ["The Witcher 3"],
        }
        
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "1. **Hollow Knight** (in your backlog ✓) — Challenging platformer"}
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                response = mood_search("something challenging", player_profile)
                
                assert "Hollow Knight" in response
                mock_client.chat.assert_called_once()

    def test_includes_played_games_in_prompt(self) -> None:
        player_profile = {
            "backlog": [],
            "played": [("Dark Souls", 100), ("Bloodborne", 80)],
            "favorites": [],
        }
        
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "Try Sekiro or Elden Ring"}
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                mood_search("more souls-like games", player_profile)
                
                call_args = mock_client.chat.call_args
                prompt = call_args[1]["messages"][1]["content"]
                assert "Dark Souls" in prompt
                assert "100h" in prompt
                assert "Bloodborne" in prompt

    def test_limits_backlog_to_30_games(self) -> None:
        player_profile = {
            "backlog": [(f"Game {i}", "Genre") for i in range(50)],
            "played": [],
            "favorites": [],
        }
        
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "Try Game 0"}
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                mood_search("anything", player_profile)
                
                call_args = mock_client.chat.call_args
                prompt = call_args[1]["messages"][1]["content"]
                # Should only include first 30
                assert "Game 0" in prompt
                assert "Game 29" in prompt
                assert "Game 30" not in prompt

    def test_handles_missing_profile_gracefully(self) -> None:
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "Try The Witcher 3"}
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                response = mood_search("something epic", None)
                
                assert "Witcher" in response or "epic" in response.lower()

    def test_returns_error_message_on_failure(self) -> None:
        with patch("llm.ollama_client._get_client", side_effect=Exception("Connection failed")):
            response = mood_search("test query", None)
            
            assert "taking a break" in response

    def test_formats_backlog_with_genres(self) -> None:
        player_profile = {
            "backlog": [
                ("Hades", "Roguelike, Action"),
                ("Slay the Spire", ""),  # No genres
            ],
            "played": [],
            "favorites": [],
        }
        
        mock_client = MagicMock()
        mock_client.chat.return_value = {
            "message": {"content": "Test"}
        }
        
        with patch("llm.ollama_client._get_client", return_value=mock_client):
            with patch("llm.ollama_client._resolve_model", return_value="openhermes"):
                mood_search("roguelike", player_profile)
                
                call_args = mock_client.chat.call_args
                prompt = call_args[1]["messages"][1]["content"]
                # Game with genres should show genres in brackets
                assert "Hades [Roguelike, Action]" in prompt
                # Game without genres should show just name
                assert "Slay the Spire" in prompt
                assert "[" not in prompt.split("Slay the Spire")[0][-5:]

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
                
                # Test chat
                chat("test", None)
                call_args = mock_client.chat.call_args
                assert call_args[1]["options"]["temperature"] == 0.8
                assert call_args[1]["options"]["num_predict"] == 500
                
                mock_client.reset_mock()
                
                # Test mood_search
                mood_search("test", None)
                call_args = mock_client.chat.call_args
                assert call_args[1]["options"]["temperature"] == 0.85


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
