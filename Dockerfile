FROM python:3.11-slim
# poppler-utils: pdftoppm renders scanned PDF pages for OCR (kg.semantic.ocr_anthropic)
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
# EXTRAS="[ml]" for the worker (local models, CPU torch); empty for the API, which loads no model (D7)
ARG EXTRAS=""
COPY pyproject.toml ./
COPY src ./src
RUN uv pip install --system --index-strategy unsafe-best-match \
      --extra-index-url https://download.pytorch.org/whl/cpu ".${EXTRAS}"
COPY alembic.ini ./
COPY alembic ./alembic
CMD ["sh", "-c", "alembic upgrade head && uvicorn --factory kg.api.app:create_app --host 0.0.0.0 --port 8000"]
