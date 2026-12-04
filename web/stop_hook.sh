#!/bin/bash
# ExecStop of scanner-web.service: when the system shuts down, a running recording is stopped cleanly first
# (SIGINT via the API). Otherwise Docker would kill the recorder hard during shutdown.
# On a normal restart of the service (deploy) nothing happens – the recording keeps running.
LOG=/home/khadas/logs/scanner-web.log
state=$(systemctl is-system-running 2>/dev/null)
if [ "$state" = stopping ]; then
  echo "$(date '+%F %T') stop_hook: system shutting down → stopping recording" >> "$LOG"
  curl -s -m 80 -X POST "http://127.0.0.1:8080/api/record/stop?source=shutdown" >> "$LOG" 2>&1
  echo >> "$LOG"
fi
exit 0
