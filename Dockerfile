# travelbot — dashboard + scanner image.
# Includes Node 20 + Playwright Chromium so the free PointsYeah award bridge works.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    TRAVELBOT_DATA_DIR=/app/data

# System deps + Node 20
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl ca-certificates gnupg tini \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# PointsYeah bridge + headless Chromium (with OS deps)
RUN npm install -g pointsyeah-mcp-server \
    && npx --yes playwright@1.58.2 install --with-deps chromium \
    && rm -rf /root/.npm

WORKDIR /app
COPY pyproject.toml requirements.txt README.md ./
COPY travelbot ./travelbot
COPY config.yaml ./
RUN pip install .

RUN mkdir -p /app/data
VOLUME ["/app/data"]
EXPOSE 8787

ENTRYPOINT ["/usr/bin/tini", "--"]
# default: dashboard. compose overrides this for the scanner service.
CMD ["travelbot", "serve", "--host", "0.0.0.0", "--port", "8787"]
