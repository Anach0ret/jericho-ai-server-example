# Образ ассистента jericho-server: каркас приходит из git по тегу, расписание исполняет supercronic.
FROM python:3.14-slim

# openssh-client — вход на хост к обёртке jericho-host (навык server); procps — ps, free, uptime для пробы без хоста
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates git openssh-client procps \
 && rm -rf /var/lib/apt/lists/*

# supercronic — cron для контейнеров: пишет в stdout, запуски видны в `docker compose logs`
ENV SUPERCRONIC_URL=https://github.com/aptible/supercronic/releases/download/v0.2.49/supercronic-linux-amd64 \
    SUPERCRONIC_SHA1SUM=e63c11a9726b775a6a11801e81af4f3fb926aa68 \
    SUPERCRONIC=supercronic-linux-amd64
RUN curl -fsSLO "$SUPERCRONIC_URL" \
 && echo "${SUPERCRONIC_SHA1SUM}  ${SUPERCRONIC}" | sha1sum -c - \
 && chmod +x "$SUPERCRONIC" && mv "$SUPERCRONIC" "/usr/local/bin/${SUPERCRONIC}" \
 && ln -s "/usr/local/bin/${SUPERCRONIC}" /usr/local/bin/supercronic

COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /bin/uv

WORKDIR /app
COPY . ./
# Каркас из приватного репозитория — токен GitHub только на время этой команды, в слои образа он не попадает;
# из публичного токен не нужен: пусто — git идёт без него.
RUN --mount=type=secret,id=github_token,required=false \
    token="$(cat /run/secrets/github_token 2>/dev/null || true)"; \
    if [ -n "$token" ]; then \
      export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0="url.https://x-access-token:${token}@github.com/.insteadOf" GIT_CONFIG_VALUE_0="https://github.com/"; \
    fi; \
    uv sync --frozen --no-dev

# Не от root: uid 1000 — тот же, что у владельца ./data на сервере, файлы отчётов остаются его.
RUN useradd --uid 1000 --create-home --home-dir /home/jericho jericho
USER jericho

ENV PATH=/app/.venv/bin:$PATH \
    HOME=/data \
    XDG_STATE_HOME=/data/state \
    JERICHO_CONFIG_DIR=/config \
    TZ=Europe/Berlin
# Служба cron по умолчанию; служба inbox в compose запускает `jericho_server inbox`.
CMD ["sh", "-c", "jericho_server timers crontab > /tmp/crontab && exec supercronic /tmp/crontab"]
