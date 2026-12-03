# Prex (a Plex music player)

Personal Android music player on top of a Plex library: Plexamp-style UI, Android Auto,
an Ollama Daily Mix, and automatic song/album/artist ranking shown as emoji.

- `backend/` Python (FastAPI + SQLite) service, runs as a Docker container on Unraid, Tailscale only
- `docs/BUILD_PLAN.md` build steps and status

## Backend tests

    cd backend && python3 -m unittest discover -s tests

## Run on Unraid with Dockge

1. In Dockge, create a stack named `plex-music-player` and paste in `docker-compose.yml`.
2. In the stack's `.env` box, copy the names from `.env.example` and fill in your real values.
3. Deploy.

The repo is public and holds no secrets. The Plex token, API key and addresses live only in
Dockge's `.env` on your server. Reach the backend over Tailscale only.
