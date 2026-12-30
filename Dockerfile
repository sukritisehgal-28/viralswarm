FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY web ./
RUN NEXT_TELEMETRY_DISABLED=1 npm run build

FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable
RUN .venv/bin/python -c "from viralswarm import fit; fit.save('/app/model')"
COPY --from=web /web/out ./web/out
RUN useradd --system swarm
USER swarm
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 WEB_DIR=/app/web/out EMBED_MODEL=/app/model
CMD ["swarm", "listen"]
