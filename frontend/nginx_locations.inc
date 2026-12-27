# --- FILE: frontend/nginx_locations.inc ---
# Site routes (API, WebSocket, static files): shared by the server on 80 (nginx.conf) and on 443 (nginx-tls.conf), so that
# they do not diverge. Included inside server.

# Text files are compressed (task 45.20, cold review 08.12): the build's scripts and styles, the SVG pieces and boards, the
# translations; images already compressed (webp, png) and API answers (api_proxy.inc) are not. Level 5 of 9: nearly the
# size of 9 at a fraction of the CPU. text/html is always on the list.
gzip on;
gzip_vary on;
gzip_comp_level 5;
gzip_min_length 1024;
gzip_types text/css text/plain application/javascript application/json application/manifest+json image/svg+xml;

# --- API and WebSocket ------------------------------------------------------------------
# An HTTP request gets nginx's default 60 s to answer (task 45.20): a stuck request is cut, not held for an hour.
location /api/ {
    include /etc/nginx/conf.d/api_proxy.inc;
}

# The game WebSocket (/api/v1/ws/matchmaking) lives long; the server itself drops dead connections by ping/pong, so the
# hour is only an upper bound for a silent connection.
location /api/v1/ws/ {
    include /etc/nginx/conf.d/api_proxy.inc;
    proxy_read_timeout 1h;
    proxy_send_timeout 1h;
}

# Login, registration, account restore, password change and reset (task 35.13, standard section 10): limited per address
# here, in front of every API process, so password guessing stays limited even while Redis (the API's own limiter) is
# down. The zone and its rate are in nginx.conf. Every other route that checks a password or a code is here too (task
# 51.10): account deletion, binding or removing the e-mail, kid mode (the password or the guardian code), the
# two-step sign-in setup, enable and disable (the password and the app's code), the provider sign-ups and linking Lichess
# (the password or the guardian code, task 55.2). The budget is per address, so players
# behind one shared address (a school's NAT, CGNAT) share it - see the zone's comment in nginx.conf.
location ~ ^/api/v1/(auth/(login|register|restore|change-password|oauth/(google/signup|lichess/(signup|link))|2fa/(setup|enable|disable))|account/(password-reset(/confirm)?|delete|email(/remove)?|kid-mode))$ {
    limit_req zone=account_guard burst=20 nodelay;
    include /etc/nginx/conf.d/api_proxy.inc;
}

# The sitemap of search engines (task 48.25): built by the API (src/api/sitemap.py) at the site root, so this one address
# goes there; the API limits it per address.
location = /sitemap.xml {
    include /etc/nginx/conf.d/api_proxy.inc;
}

# /health (old name of readiness), /health/live and /health/ready (task 35.10) - for an external uptime check.
location ~ ^/health(/live|/ready)?$ {
    limit_req zone=health burst=10 nodelay;
    proxy_pass http://regence_api;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    # The client's address as nginx saw it, as api_proxy.inc sets it (task 39.213): without these lines a forged
    # X-Forwarded-For of the request went through to the API unchanged.
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $remote_addr;
    access_log off;
}

# --- Static files ---------------------------------------------------------------------------
# Vite build files: a hash in the name, and Vite writes them straight into /assets/ (no subfolder), so a file at an
# address never changes - cached for a year. Only files directly in /assets/ match (task 39.102): the subfolders are below.
location ~ "^/assets/[^/]+$" {
    include /etc/nginx/conf.d/security_headers.inc;
    add_header Cache-Control "public, max-age=31536000, immutable";
    try_files $uri @previous_release;
}

# The subfolders of /assets/ are frontend/public/assets/ (pieces, textures, patterns, champions): Vite copies them as they
# are, without a hash, at fixed addresses (`/assets/pieces/lewis/wK.svg`), and they are replaced in place when a set is
# redrawn. A year of `immutable` kept the old file in browsers and at Cloudflare next to new ones - a mixed piece set
# (cold audit 20.12, task 39.102). An hour, then the browser asks again (ETag: 304 when nothing changed).
location /assets/ {
    include /etc/nginx/conf.d/security_headers.inc;
    add_header Cache-Control "public, max-age=3600";
    try_files $uri @previous_release_unhashed;
}

# A file of an earlier release (task 44.9): a page opened before a deploy still finds the lazily loaded parts it was
# built with, instead of reloading in the middle of a game. Kept by docker-entrypoint.d/40-keep-previous-assets.sh in the
# volume web_previous_assets. Each kind keeps its own cache time.
location @previous_release {
    root /usr/share/nginx/previous;
    include /etc/nginx/conf.d/security_headers.inc;
    add_header Cache-Control "public, max-age=31536000, immutable";
    try_files $uri =404;
}

location @previous_release_unhashed {
    root /usr/share/nginx/previous;
    include /etc/nginx/conf.d/security_headers.inc;
    add_header Cache-Control "public, max-age=3600";
    try_files $uri =404;
}

# The app on a phone (task 24.2). The browser rechecks the service worker itself, but without a cache a new version
# arrives at once; the manifest gets its type (it may be missing from the nginx image's mime.types).
location = /sw.js {
    include /etc/nginx/conf.d/security_headers.inc;
    add_header Cache-Control "no-cache";
    try_files $uri =404;
}

location = /manifest.webmanifest {
    include /etc/nginx/conf.d/security_headers.inc;
    add_header Cache-Control "no-cache";
    default_type application/manifest+json;
    types { }
    try_files $uri =404;
}

# SPA (task 48.25): an address the build has a file for gets the file; any other goes to @app. Headers "always": the
# app's page also leaves here with 404.
location / {
    include /etc/nginx/conf.d/security_headers.inc;
    add_header Cache-Control "no-cache" always;
    try_files $uri $uri/ @app;
}

# A route of the client (map $spa_route in nginx.conf: /game/123, /profile/...) gets index.html with 200; any other
# address the same index.html with 404, so a visitor still sees the app's "not found" page and a search engine drops
# the address instead of indexing a copy of the home page (the "soft 404" found on the live site 19.12).
location @app {
    error_page 404 /index.html;
    if ($spa_route = 0) {
        return 404;
    }
    rewrite ^ /index.html last;
}
