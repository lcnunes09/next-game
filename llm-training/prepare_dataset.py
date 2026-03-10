"""
Prepare a gaming instruction-tuning dataset from multiple sources.
Outputs: dataset/gaming_instructions.jsonl

Sources:
  1. IGDB API — game summaries → QA pairs
  2. Steam store descriptions — game knowledge
  3. Handcrafted seed examples — recommendation style

Usage:
  python prepare_dataset.py --igdb-client-id <id> --igdb-secret <secret> --output dataset/gaming_instructions.jsonl
"""
import argparse
import json
import asyncio
import httpx
from pathlib import Path
from tqdm import tqdm

IGDB_TOKEN_URL = "https://id.twitch.tv/oauth2/token"
IGDB_API_BASE = "https://api.igdb.com/v4"

SEED_EXAMPLES = [
    {
        "instruction": "What makes a Soulslike game?",
        "response": "Soulslike games (inspired by Dark Souls by FromSoftware) are defined by: high difficulty requiring patience and skill, loss of progress on death with a risk/reward system for recovery, methodical combat demanding precise timing for attacks, dodges and blocks, a cryptic lore delivered through item descriptions and environmental storytelling rather than cutscenes, intricate level design with interconnected shortcuts, and brutal but fair boss encounters that teach through repeated failure. Examples include Elden Ring, Sekiro, Bloodborne, and Hollow Knight.",
    },
    {
        "instruction": "I loved Hades. What should I play next?",
        "response": "If you loved Hades, here are tailored picks:\n\n1. **Dead Cells** — Fast roguelike with tight combat and great progression. Shorter runs but equally addictive.\n2. **Hollow Knight** — Slower paced but equally deep. Stunning world, challenging bosses, and an incredible atmosphere.\n3. **Returnal** — If you have a PS5, this third-person shooter roguelike has Hades' addictive loop with more intense combat.\n4. **Curse of the Dead Gods** — A darker dungeon crawler with a curse mechanic that makes every run feel different.\n5. **Transistor** — Another Supergiant game with Hades' incredible art and soundtrack, more story-focused.",
    },
    {
        "instruction": "Recommend a game for someone who likes storytelling and doesn't have much time",
        "response": "For short, story-rich games:\n\n1. **What Remains of Edith Finch** (2 hours) — One of the best narrative experiences in gaming. Each room tells a family member's story in a unique gameplay style.\n2. **Gone Home** (2-3 hours) — Atmospheric exploration game with a touching coming-of-age story.\n3. **Firewatch** (4-5 hours) — Beautiful hiking game with excellent voice acting and a compelling mystery.\n4. **Disco Elysium** (20-30 hours) — If you have slightly more time, the most literary RPG ever made.\n5. **A Short Hike** (1-2 hours) — Gentle, wholesome exploration with charming characters.",
    },
    {
        "instruction": "What is the difference between action RPG and JRPG?",
        "response": "Action RPGs (ARPGs) and JRPGs differ fundamentally in combat and pacing:\n\n**Action RPGs** (Elden Ring, Diablo, Path of Exile): Real-time combat where player skill, positioning, and reaction time matter. Stats still influence power but direct player control is paramount. Western-developed ARPGs often have more customisation freedom.\n\n**JRPGs** (Final Fantasy, Persona, Dragon Quest): Traditional turn-based or semi-active time battle (ATB) combat. Victory comes from strategic planning — party composition, skill selection, status effects — rather than reaction time. Usually have fixed characters with preset personalities and a strong story emphasis. Anime art styles and tropes are common.\n\nThe line is blurring — modern JRPGs like Final Fantasy XVI and Tales of Arise use real-time action combat while keeping JRPG narrative traditions.",
    },
    {
        "instruction": "I have 200 games in my Steam backlog. How do I choose what to play?",
        "response": "Great strategies for tackling a Steam backlog:\n\n1. **Sort by playtime** — Start with games you've already invested time in. Finishing something started is satisfying.\n2. **Filter by completion time** — Use HowLongToBeat. Pick short games (under 5 hours) when you want quick wins.\n3. **Mood matching** — Don't force yourself into a 100-hour RPG when you only want something relaxing. Match game to mood.\n4. **Genre rotation** — After an intense game, play something lighter. After a shooter, try a puzzle game.\n5. **The 2-hour rule** — Give every game at least 2 hours before deciding to drop it.\n6. **Stop buying** — The backlog grows faster than you can play. Take a purchasing break.\n\nRemember: the goal is enjoyment, not completion.",
    },
]


async def get_igdb_token(client_id: str, client_secret: str) -> str:
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            IGDB_TOKEN_URL,
            params={
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "client_credentials",
            },
        )
        return resp.json()["access_token"]


async def fetch_igdb_games(client_id: str, token: str, offset: int = 0) -> list[dict]:
    headers = {
        "Client-ID": client_id,
        "Authorization": f"Bearer {token}",
        "Content-Type": "text/plain",
    }
    query = f"""
    fields name, summary, genres.name, themes.name, game_modes.name,
           involved_companies.company.name, involved_companies.developer,
           rating, first_release_date;
    where rating > 70 & summary != null & version_parent = null;
    sort total_rating_count desc;
    limit 500;
    offset {offset};
    """
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(f"{IGDB_API_BASE}/games", headers=headers, content=query)
        return resp.json() if resp.status_code == 200 else []


def game_to_instruction(game: dict) -> list[dict]:
    """Convert IGDB game data to instruction pairs."""
    pairs = []
    name = game.get("name", "")
    summary = game.get("summary", "")
    genres = [g["name"] for g in game.get("genres") or []]
    themes = [t["name"] for t in game.get("themes") or []]
    modes = [m["name"] for m in game.get("game_modes") or []]

    dev = next(
        (c["company"]["name"] for c in game.get("involved_companies") or [] if c.get("developer")),
        None,
    )

    if not summary:
        return pairs

    # What is X about?
    pairs.append({
        "instruction": f"What is {name} about?",
        "response": summary,
    })

    # Genre / style question
    if genres:
        genre_str = ", ".join(genres[:3])
        mode_str = " and ".join(modes[:2]) if modes else ""
        desc = f"{name} is a {genre_str} game"
        if mode_str:
            desc += f" with {mode_str} gameplay"
        if dev:
            desc += f", developed by {dev}"
        desc += f". {summary}"
        pairs.append({
            "instruction": f"Describe the genre and style of {name}",
            "response": desc,
        })

    return pairs


async def main(args):
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    all_pairs = list(SEED_EXAMPLES)

    if args.igdb_client_id and args.igdb_secret:
        print("Fetching IGDB game data…")
        token = await get_igdb_token(args.igdb_client_id, args.igdb_secret)
        for offset in tqdm(range(0, 2000, 500), desc="IGDB pages"):
            games = await fetch_igdb_games(args.igdb_client_id, token, offset)
            for game in games:
                all_pairs.extend(game_to_instruction(game))

    print(f"Writing {len(all_pairs)} instruction pairs to {output_path}…")
    with open(output_path, "w") as f:
        for pair in all_pairs:
            f.write(json.dumps(pair) + "\n")

    print("Done!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--igdb-client-id", default="")
    parser.add_argument("--igdb-secret", default="")
    parser.add_argument("--output", default="dataset/gaming_instructions.jsonl")
    asyncio.run(main(parser.parse_args()))
