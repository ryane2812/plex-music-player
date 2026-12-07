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

### Updates happen by themselves

GitHub builds a new server image on every change. The `watchtower` service in the stack checks every
5 minutes, pulls it and restarts the server. The web app's **Settings > Updates > Update now** button
makes it check immediately. One-time setup:

- Put a long random `WATCHTOWER_TOKEN` in the stack's `.env` box (see `.env.example`).
- After the first image is built (Actions tab), open the package on GitHub (your profile > Packages >
  `plex-music-player` > Package settings) and set visibility to **Public**, so the server can pull it without a login.
- Watchtower needs `/var/run/docker.sock`, which gives it control of Docker on the server. It is limited
  to containers labelled `com.centurylinklabs.watchtower.enable=true`, which is only Prex.

The repo holds no secrets. The Plex token, API key and addresses live in Dockge's `.env` on your server.
The model server address, model name and model key can also be changed in the app (Settings > AI model);
those are saved on the server's data volume (never in the repo) and override the `.env` defaults. Reach the backend over Tailscale only.
