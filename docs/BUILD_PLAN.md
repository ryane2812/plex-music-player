# Build plan

Spec: Project "Unraid docker apps", doc `claude/spec-plex-music-player.md`.
UI mockups: the "Plex Music Player - UI Options" canvas.

1. [x] Ranking and end-skip logic with tests (`backend/app/ranking.py`)
2. [x] Backend slice: play events, feedback, ranking, ranking emojis, SQLite
3. [x] Plex connection: read-only library endpoints (artists, albums, tracks, stream URL) - needs testing against the real server
4. [x] Android app skeleton (first version builds and plays; real UI still to do)
4b. [ ] Library cleanup (artists can be marked Keep so they are never flagged; kept artists can still get file name/folder fixes): find messy artists (detection endpoint done), review screen, write fixed tags to files (read-write music folder), rescan Plex
4b-2. [ ] Library cleanup order: (1) write tag fixes, (2) run checks and show results, (3) rename files and folders LAST, only after the checks pass and you confirm
4c. [ ] Android app: real UI from the mockups: Media3 player, Library (Artists, Albums, Songs), Home A, themes, Settings
5. [ ] Android Auto browse tree and custom actions (really like, never play, flag)
6. [ ] Event sync with offline queue, Flagged tracks screen
7. [ ] Daily Mix generation with Ollama (qwen3:8b), fallback to yesterday's mix
8. [ ] Hardening, then roadmap items
