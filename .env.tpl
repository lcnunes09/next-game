# ═══════════════════════════════════════════════════════════════════════════════
# NextGame — secrets as 1Password references (optional)
#
# This file holds NO secret values, only references of the form
#   op://<vault>/<item>/<field>
# that the 1Password CLI (`op run`) swaps for the real value while a command
# runs. Turn it on with `next-game secrets on`; see docs/commands.md. If you do
# not use 1Password, ignore this file and keep the secrets in .env as before.
#
# One-time setup: make a vault called NextGame with an item called env, and give
# the item one field per name below (field name = variable name). Use other
# names if you like, and change the references here to match.
# Non-secret settings (URLs, ports, CATALOG_SIZE, ...) stay in .env.
# ═══════════════════════════════════════════════════════════════════════════════

# Steam Web API key: https://steamcommunity.com/dev/apikey
STEAM_API_KEY=op://NextGame/env/STEAM_API_KEY

# IGDB: register an app at https://dev.twitch.tv/console/apps
IGDB_CLIENT_ID=op://NextGame/env/IGDB_CLIENT_ID
IGDB_CLIENT_SECRET=op://NextGame/env/IGDB_CLIENT_SECRET

# Xbox (needed only to link an Xbox account; see docs/platforms.md). From a
# Microsoft app registration: copy the client secret's Value, not its Secret ID.
# The item fields can stay empty if you do not use Xbox.
XBOX_CLIENT_ID=op://NextGame/env/XBOX_CLIENT_ID
XBOX_CLIENT_SECRET=op://NextGame/env/XBOX_CLIENT_SECRET

# Random secrets: make each with `openssl rand -hex 32`. Rotating AUTH_SECRET
# signs everyone out. After rotating API_SECRET_KEY, run
# `next-game up` so both services use the new value (a plain restart keeps the old one).
AUTH_SECRET=op://NextGame/env/AUTH_SECRET
API_SECRET_KEY=op://NextGame/env/API_SECRET_KEY

# Optional: the key that encrypts stored Xbox, PlayStation and Switch sign-ins.
# Left commented out, the key lives in ~/.config/next-game/token-key as usual.
# To keep it in 1Password instead: add a TOKEN_ENCRYPTION_KEY field holding a
# Fernet key (one key, or several separated by commas, newest first), then
# remove the "# " below. It then wins over the key file and over .env, and
# `next-game key` no longer creates, shows or changes it. Move an existing key
# over by copying it into the field first, or those accounts need linking again.
# TOKEN_ENCRYPTION_KEY=op://NextGame/env/TOKEN_ENCRYPTION_KEY
