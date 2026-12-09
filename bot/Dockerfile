FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN uv sync --frozen --no-dev
# Бот и ассистент пишут в папку обмена от одного uid — 1000 (docs/inbox.md).
RUN useradd --uid 1000 --create-home bot
USER bot
CMD ["/app/.venv/bin/python", "-m", "jericho_bot"]
