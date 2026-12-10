# --- FILE: frontend/api_proxy.inc ---
# Proxying to the API (HTTP and the game WebSocket): shared by the API locations of nginx_locations.inc, so the rate-limited
# account routes and the WebSocket are proxied exactly like the rest of /api/.
proxy_pass http://regence_api;
proxy_http_version 1.1;
proxy_set_header Host $host;
# Overwritten here from the request's own Host (with the port, unlike $host): the API's WebSocket Origin check
# compares the Origin's host and port with it.
proxy_set_header X-Forwarded-Host $http_host;
proxy_set_header X-Real-IP $remote_addr;
# We overwrite rather than append: the client cannot inject its own X-Forwarded-For
# and bypass the per-IP limits.
proxy_set_header X-Forwarded-For $remote_addr;
proxy_set_header X-Forwarded-Proto $scheme;
proxy_set_header Upgrade $http_upgrade;
proxy_set_header Connection $connection_upgrade;
# No compression of API answers: a JSON answer can carry a token next to text the request reflected, the case a
# compression side channel (BREACH) needs; the answers are small, and the static files are compressed instead
# (nginx_locations.inc). The read timeout is nginx's default 60 s here - a long one only for the WebSocket location.
gzip off;
