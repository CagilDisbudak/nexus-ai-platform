# syntax=docker/dockerfile:1.7
# NexusAI edge: path-based routing for the dashboard and APIs. Build context: infrastructure/docker/edge.
# Mainline NGINX: the 1.30.6 stable image ships NGINX CVEs fixed in 1.30.7, for which no image exists yet.
ARG NGINX_IMAGE=nginxinc/nginx-unprivileged:1.31.7-alpine

FROM ${NGINX_IMAGE} AS runtime
LABEL org.opencontainers.image.title="nexus-edge" \
      org.opencontainers.image.description="NexusAI edge reverse proxy (unprivileged NGINX)" \
      org.opencontainers.image.licenses="MIT"
USER root
# Apply Alpine security updates published after the base image was built.
RUN apk upgrade --no-cache && rm -f /etc/nginx/conf.d/default.conf
COPY nginx.conf /etc/nginx/nginx.conf
USER 101
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=5 \
  CMD wget -q -O /dev/null http://127.0.0.1:8080/edge/health || exit 1
