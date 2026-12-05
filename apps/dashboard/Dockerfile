# syntax=docker/dockerfile:1.7
# NexusAI dashboard: static SPA served by unprivileged NGINX. Build context: apps/dashboard.

ARG NODE_IMAGE=node:26.14.0-alpine
ARG NGINX_IMAGE=nginxinc/nginx-unprivileged:1.31.7-alpine

FROM ${NODE_IMAGE} AS build
# Node.js 25+ no longer bundles Corepack, so the pinned pnpm release is installed directly.
RUN npm install --global pnpm@10.34.6
WORKDIR /app
COPY package.json pnpm-lock.yaml ./
RUN --mount=type=cache,id=nexus-pnpm-store,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

FROM ${NGINX_IMAGE} AS runtime
LABEL org.opencontainers.image.title="nexus-dashboard" \
      org.opencontainers.image.description="NexusAI dashboard (static SPA on unprivileged NGINX)" \
      org.opencontainers.image.licenses="MIT"
USER root
# Apply Alpine security updates published after the base image was built.
RUN apk upgrade --no-cache && rm -f /etc/nginx/conf.d/default.conf
COPY nginx/nginx.conf /etc/nginx/nginx.conf
COPY nginx/security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY --from=build /app/dist /usr/share/nginx/html
# The base image's nginx user (uid 101); runs with a read-only root filesystem and a tmpfs at /tmp.
USER 101
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -q -O /dev/null http://127.0.0.1:8080/healthz || exit 1
