FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /bin/uv
WORKDIR /warehouse
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY . .
RUN useradd --system --create-home swarm && chown -R swarm /warehouse
USER swarm
ENV PATH="/warehouse/.venv/bin:$PATH" DBT_PROFILES_DIR=/warehouse DO_NOT_TRACK=1 DBT_USE_COLORS=false
CMD ["sh", "run.sh"]
