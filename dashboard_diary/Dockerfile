# Supervisor 2026.04+ no longer passes BUILD_FROM, so the base image is pinned here.
ARG BUILD_FROM=ghcr.io/home-assistant/base-python:3.14-alpine3.24
FROM ${BUILD_FROM}

RUN apk add --no-cache git openssh-client \
    && pip install --no-cache-dir websockets==16.1.1

COPY ha_export.py ws_export.py /app/

# Plain Python process under Docker's init (config.yaml init: true), not the S6 overlay,
# so SUPERVISOR_TOKEN and stdin reach it directly.
ENTRYPOINT []
CMD ["python3", "-u", "/app/ha_export.py"]
