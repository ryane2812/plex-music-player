FROM python:3.12-slim
WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
# yt-dlp needs a JavaScript runtime to read YouTube pages; deno is a single file
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
# when this image was built, so the web app can tell if GitHub has something newer
ARG BUILT_AT=
ARG BUILD_NUMBER=
ARG GIT_SHA=
ARG APP_VERSION=
RUN if [ -n "$BUILT_AT" ]; then date -u -d "$BUILT_AT" +%s > /srv/built_at; else date -u +%s > /srv/built_at; fi
RUN echo "${APP_VERSION:-dev}|${GIT_SHA:-}|${BUILD_NUMBER:-}" > /srv/version
ENV DB_PATH=/data/player.db
VOLUME /data
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
