# Built with the repository root as build context (spec §10.2):
#   docker build -f addon/wijv-frost/Dockerfile --build-arg BUILD_VERSION=X.Y.Z .
ARG BUILD_FROM=ghcr.io/home-assistant/base-python:3.14-alpine3.24-2026.11.1

# ---- Stage 1: frontend build (Node.js is not part of the final image) -------
FROM node:24.18.1-alpine AS frontend
WORKDIR /build
COPY src/frontend/package.json src/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY src/frontend/ ./
RUN npm run build

# ---- Stage 2: Home Assistant base image with the backend --------------------
FROM ${BUILD_FROM}
ARG BUILD_VERSION=0.0.0
ARG BUILD_ARCH=amd64

COPY pyproject.toml /tmp/build/
COPY src/backend /tmp/build/src/backend
RUN pip install --no-cache-dir /tmp/build \
    && rm -rf /tmp/build

COPY --from=frontend /build/dist /opt/wijv-frost/frontend
COPY addon/wijv-frost/rootfs /
RUN chmod a+x /etc/s6-overlay/s6-rc.d/wijv-frost/run /etc/s6-overlay/s6-rc.d/wijv-frost/finish

ENV WIJV_FRONTEND_DIR=/opt/wijv-frost/frontend

LABEL \
    io.hass.version="${BUILD_VERSION}" \
    io.hass.type="app" \
    io.hass.arch="${BUILD_ARCH}" \
    org.opencontainers.image.title="WIJV FROST" \
    org.opencontainers.image.source="https://github.com/hoppertje/wijv-frost"
