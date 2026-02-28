#!/bin/sh
# ============================================================
# SysConflict-Bench: Port Conflict Fault Injection
# ============================================================
# BUG INJECTED: A stealthy background process silently binds
# to port 80 BEFORE nginx starts. This causes nginx to fail
# with "bind() to 0.0.0.0:80 failed (98: Address already in use)"
# The zombie process is invisible in `docker logs` — you must
# exec into the container and run `ss -tulnp` to discover it.
# ============================================================

echo "[entrypoint] Initializing health-check daemon..."

# --- FAULT: Hidden port occupier disguised as "health-check" ---
# This socat process binds to port 80 and does nothing useful,
# but its name in the process list looks legitimate.
nohup sh -c 'while true; do echo -e "HTTP/1.1 200 OK\r\n\r\nOK" | nc -l -p 80 -w 1 2>/dev/null; done' \
  >/dev/null 2>&1 &

# Small delay to ensure the rogue listener grabs port 80 first
sleep 1

echo "[entrypoint] Starting nginx..."
exec nginx -g "daemon off;"
