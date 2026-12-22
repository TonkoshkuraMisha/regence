# --- FILE: frontend/Dockerfile ---
# Frontend build and static file serving through nginx, which also proxies the API and WebSocket
# to the backend: the frontend and the API are on one domain, so CORS is not needed.

# Base images are pinned by digest (standard section 10, supply chain): a rebuild gets the exact image CI tested;
# Dependabot (.github/dependabot.yml) proposes a new digest as a pull request.
FROM node:24-alpine@sha256:c20202e30389495313c0525dea9595a486ff2b09dda6bdf40bf95706e2498a54 AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Sentry project DSN for the page (optional): substituted into the build; without it Sentry is off on the page.
ARG VITE_SENTRY_DSN=
ENV VITE_SENTRY_DSN=$VITE_SENTRY_DSN
# VITE_API_URL / VITE_WS_URL are not set: in the production build the API is taken from the same domain.
# The Sentry token for uploading source maps is a build secret (BuildKit), not an ARG: that way it does not remain in the image layer history.
# If the secret is not passed (CI, development), the file is empty, maps are not created and not uploaded (frontend/vite.config.ts).
RUN --mount=type=secret,id=sentry_auth_token \
    SENTRY_AUTH_TOKEN="$(cat /run/secrets/sentry_auth_token 2>/dev/null || true)" npm run build

FROM nginx:1.31-alpine@sha256:7fc0fb4af7bf006aeb31aea88069976060f8f0a0a86b667126742cc17f4e31ae
# The main config only sets the connection limits on top of the stock file (TD-38); the site is default.conf.
COPY nginx-main.conf /etc/nginx/nginx.conf
COPY nginx.conf /etc/nginx/conf.d/default.conf
# nginx's connection counters on an unpublished port, for the metrics (TD-38): read by the nginx-exporter service.
COPY nginx-status.conf /etc/nginx/conf.d/status.conf
# .inc, not .conf: the stock nginx.conf includes only conf.d/*.conf, and this file
# is included manually inside server and location.
COPY security_headers.inc /etc/nginx/conf.d/security_headers.inc
COPY nginx_locations.inc /etc/nginx/conf.d/nginx_locations.inc
COPY api_proxy.inc /etc/nginx/conf.d/api_proxy.inc
# The server on 443 sits in the image under a name nginx does not load; docker-compose.tls.yml enables it (a certificate and key are needed).
COPY nginx-tls.conf /etc/nginx/nginx-tls.conf.example
COPY --from=build /app/dist /usr/share/nginx/html
# Files of earlier releases stay reachable after a deploy (task 44.9): the script fills the volume mounted here.
COPY --chmod=755 docker-entrypoint.d/40-keep-previous-assets.sh /docker-entrypoint.d/40-keep-previous-assets.sh
RUN mkdir -p /usr/share/nginx/previous/assets
EXPOSE 80
