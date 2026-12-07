# Build from the repository root, so that shared/ is part of the context:
#   docker build -f api/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app:/app/api/src \
    PARAMETERS_FILE=/config/parameters.json

WORKDIR /app

# Dependencies first, so this layer is reused when only the code changes.
COPY api/requirements.txt api/requirements.txt
RUN pip install --no-cache-dir -r api/requirements.txt

COPY shared/ shared/
COPY api/src/ api/src/

# The parameters file is not part of the image: mount the config directory at /config.
RUN useradd --system --no-create-home --uid 10002 api
USER api

EXPOSE 8000

# Reflects the API process only: /api/health answers 200 even when MongoDB is down.
# Python's urllib is used because the slim image has no curl.
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2)"]

# Exec form, so that SIGTERM reaches uvicorn and the API stops cleanly. One worker.
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
