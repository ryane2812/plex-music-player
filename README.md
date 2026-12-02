# Plex Music Player

Personal Android music player on top of a Plex library: Plexamp-style UI, Android Auto,
an Ollama Daily Mix, and automatic song/album/artist ranking shown as emoji.

- `backend/` Python (FastAPI + SQLite) service, runs as a Docker container on Unraid, Tailscale only
- `docs/BUILD_PLAN.md` build steps and status

## Backend tests

    cd backend && python3 -m unittest discover -s tests

## Run

    cp .env.example .env   # set API_KEY
    docker compose up --build
