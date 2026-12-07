# Changelog

One line per version. Versions are MAJOR.MINOR.patch; the patch number is added by the build (VERSION holds MAJOR.MINOR).

- 1.5.24: Settings > AI model: change the model server address, model name and API key in the app (presets for Ollama, LM Studio and Hermes, model list from the server, Test connection). Saved values override Dockge's .env defaults and apply to the next mix.
- 1.5.25: Settings > AI model: after Test connection, a dropdown lists the models installed on that server; picking one fills in the model name.
- 1.5.26: Model activity panel on the Daily Mix and AI playlist pages: live tokens, tokens per second and phase while the model works, plus the last run (time, prompt and output tokens, picks, the model's reply).
- 1.5.27: Settings > Updates now shows the version number (for example 1.5.27) instead of the build time.
- 1.5.28: Settings > AI model: new Get models button (same as Tasker). Lists the models on the server typed in the address box, with no valid model name needed, so it works when the saved name is wrong (for example an LM Studio id). Fills the dropdown.
- 1.5.29: AI playlist now works in small steps: it picks artists, then albums, then songs, each cut into chunks of a few dozen lines, with more room for the model to answer (the old single big question could run out of tokens while a thinking model was still thinking and fail with too few valid songs). If the model gives one chunk no usable answer, the best-liked songs fill in and the result says so; it only fails if every answer is unusable or the model can't be reached. Nemotron is now told to skip thinking like Qwen3. The progress bar moves part by part.
- 1.5.30: AI playlist: say "no Nas", "without Nas or Eminem" or "but not Nas" and those artists are left out completely (their songs, combined artist tags like "Logic, Nas", and "feat. Nas" guest songs), not treated as a named favourite. The result shows who was left out.
