# Build from the repository root, so that shared/ is part of the context:
#   docker build -f simulator/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app:/app/simulator/src \
    PARAMETERS_FILE=/config/parameters.json

WORKDIR /app

# Dependencies first, so this layer is reused when only the code changes.
COPY simulator/requirements.txt simulator/requirements.txt
RUN pip install --no-cache-dir -r simulator/requirements.txt

COPY shared/ shared/
COPY simulator/src/ simulator/src/

# The parameters file is not part of the image: mount the config directory at /config.
RUN useradd --system --no-create-home --uid 10001 simulator
USER simulator

# Exec form, so that SIGTERM reaches Python and the simulator stops cleanly.
CMD ["python", "-m", "simulator"]
