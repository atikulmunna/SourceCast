FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH=/app/.venv/bin:$PATH

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /usr/sbin/nologin sourcecast

# The exact versions in uv.lock. Copied before the code, so a code change does not
# reinstall them.
COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini worker.py start-web.sh start-worker.sh ./

RUN mkdir -p /app/tmp \
    && sed -i 's/\r$//' /app/start-web.sh /app/start-worker.sh \
    && chmod +x /app/start-web.sh /app/start-worker.sh \
    && chown sourcecast:sourcecast /app /app/tmp

USER sourcecast

EXPOSE 8000

CMD ["./start-web.sh"]
