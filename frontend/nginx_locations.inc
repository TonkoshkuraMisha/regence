# --- FILE: frontend/nginx_locations.inc ---
# Site routes (API, WebSocket, static files): shared by the server on 80 (nginx.conf) and on 443 (nginx-tls.conf), so that
# they do not diverge. Included inside server.

# --- API and WebSocket ------------------------------------------------------------------
location /api/ {
    include /etc/nginx/conf.d/api_proxy.inc;
}

# Login, registration, account restore, password change and reset (task 35.13, standard section 10): limited per address
# here, in front of every API process, so password guessing stays limited even while Redis (the API's own limiter) is
# down. The zone and its rate are in nginx.conf.
location ~ ^/api/v1/(auth/(login|register|restore|change-password|oauth/google/signup)|account/password-reset(/confirm)?)$ {
    limit_req zone=account_guard burst=20 nodelay;
    include /etc/nginx/conf.d/api_proxy.inc;
}

# /health (old name of readiness), /health/live and /health/ready (task 35.10) - for an external uptime check.
location ~ ^/health(/live|/ready)?$ {
    proxy_pass http://regence_api;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    access_log off;
}

# --- Static files ---------------------------------------------------------------------------
# Vite build files with a hash in the name do not change, so we cache them for a long time.
location /assets/ {
    include /etc/nginx/conf.d/security_headers.inc;
    add_header Cache-Control "public, max-age=31536000, immutable";
    try_files $uri @previous_release;
}

# A file of an earlier release (task 44.9): a page opened before a deploy still finds the lazily loaded parts it was
# built with, instead of reloading in the middle of a game. Kept by docker-entrypoint.d/40-keep-previous-assets.sh in the
# volume web_previous_assets.
location @previous_release {
    root /usr/share/nginx/previous;
    include /etc/nginx/conf.d/security_headers.inc;
    add_header Cache-Control "public, max-age=31536000, immutable";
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

# SPA: any client routes (/game/123, /profile/...) return index.html.
location / {
    include /etc/nginx/conf.d/security_headers.inc;
    add_header Cache-Control "no-cache";
    try_files $uri $uri/ /index.html;
}
