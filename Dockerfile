# One image definition for the API and the worker (built twice on GHCR: api and worker).
# EXTRAS=ml for the worker (local models, CPU torch); empty for the API, which loads no model (D7).

# --- build stage: uv + build backend, installs everything into /opt/venv -------------------------------
FROM python:3.11-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 VIRTUAL_ENV=/opt/venv PATH=/opt/venv/bin:$PATH
RUN uv venv /opt/venv
WORKDIR /src
ARG EXTRAS=""
# Dependencies first (cached until pyproject.toml changes). CPU-only torch from the PyTorch index.
COPY pyproject.toml ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --index-strategy unsafe-best-match \
      --extra-index-url https://download.pytorch.org/whl/cpu \
      -r pyproject.toml ${EXTRAS:+--extra $EXTRAS}
# Then the package itself
COPY src/kg ./src/kg
RUN --mount=type=cache,target=/root/.cache/uv uv pip install --no-deps .

# --- runtime stage --------------------------------------------------------------------------------------
FROM python:3.11-slim AS runtime
# poppler-utils: pdftoppm renders scanned PDF pages for OCR (kg.semantic.ocr_anthropic)
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app \
    && mkdir -p /models && chown app:app /models
ENV VIRTUAL_ENV=/opt/venv PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1 HF_HOME=/models
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
# Migrations ship in the image; the compose `migrate` service runs `alembic upgrade head`
COPY alembic.ini ./
COPY alembic ./alembic
USER app
EXPOSE 8000
CMD ["uvicorn", "--factory", "kg.api.app:create_app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
