# --- FILE: frontend/api_proxy.inc ---
# Proxying to the API (HTTP and the game WebSocket): shared by the API locations of nginx_locations.inc, so the rate-limited
# account routes are proxied exactly like the rest of /api/.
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
# The game WebSocket lives long; the server itself drops dead connections by ping/pong.
proxy_read_timeout 1h;
proxy_send_timeout 1h;
