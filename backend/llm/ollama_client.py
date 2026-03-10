"""
Ollama LLM client for gaming assistant features.
- generate_explanation: Why a game is recommended based on taste
- chat: General gaming Q&A with context injection
- mood_search: Natural language game search ("something like Dark Souls but chill")
"""
import ollama
from typing import Optional
from config import get_settings

settings = get_settings()

SYSTEM_PROMPT = """You are NextGame AI — a world-class gaming expert and recommendation engine.
You deeply understand video games across all genres, studios, and eras.
You give concise, enthusiastic, and insightful answers about games.
When recommending games, you explain the *specific* reasons why someone would enjoy them based on their taste.
Keep responses focused and under 3 paragraphs unless asked for more detail.
Do NOT include disclaimers or generic introductions."""


def _get_client():
    return ollama.Client(host=settings.ollama_base_url)


def generate_explanation(
    recommended_game,
    top_played_games: list,
) -> str:
    """Generate a personalized 'why you'd like this' explanation."""
    top_names = [g.name for g in top_played_games if g] if top_played_games else []

    game_info = []
    if recommended_game:
        if recommended_game.genres:
            game_info.append(f"Genres: {', '.join(recommended_game.genres[:5])}")
        if recommended_game.themes:
            game_info.append(f"Themes: {', '.join(recommended_game.themes[:4])}")
        if recommended_game.game_modes:
            game_info.append(f"Game modes: {', '.join(recommended_game.game_modes[:3])}")
        if recommended_game.developer:
            game_info.append(f"Developer: {recommended_game.developer}")

    game_name = recommended_game.name if recommended_game else "this game"

    prompt = f"""Based on a player who loves these games: {', '.join(top_names) if top_names else 'various games'}

Recommended game: {game_name}
{chr(10).join(game_info)}

Write a compelling 2-3 sentence explanation of why this player would enjoy {game_name}. 
Be specific about the connection to their taste. Start with the game name."""

    try:
        client = _get_client()
        response = client.chat(
            model=settings.ollama_model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            options={"temperature": 0.7, "num_predict": 200},
        )
        return response["message"]["content"].strip()
    except Exception as e:
        return f"You might enjoy {game_name} based on your gaming taste."


def chat(message: str, context_games: Optional[list] = None) -> str:
    """General gaming Q&A with optional game context."""
    context_str = ""
    if context_games:
        game_names = [g.name for g in context_games if g]
        context_str = f"\nPlayer's top games for context: {', '.join(game_names[:10])}"

    try:
        client = _get_client()
        response = client.chat(
            model=settings.ollama_model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT + context_str},
                {"role": "user", "content": message},
            ],
            options={"temperature": 0.8, "num_predict": 500},
        )
        return response["message"]["content"].strip()
    except Exception as e:
        return f"Sorry, I couldn't process that request. Is Ollama running at {settings.ollama_base_url}?"


def mood_search(query: str, library_games: Optional[list] = None) -> str:
    """Parse a natural language query and suggest games."""
    library_context = ""
    if library_games:
        names = [g.name for g in library_games[:20] if g]
        library_context = f"\nThe player owns these games (don't re-suggest them): {', '.join(names)}"

    prompt = f"""Gaming request: "{query}"{library_context}

Suggest 3-5 specific games that match this request. For each game, give:
- Game name
- One sentence on why it fits the request

Format as a simple numbered list."""

    try:
        client = _get_client()
        response = client.chat(
            model=settings.ollama_model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            options={"temperature": 0.9, "num_predict": 400},
        )
        return response["message"]["content"].strip()
    except Exception as e:
        return "Sorry, I couldn't process that request."
