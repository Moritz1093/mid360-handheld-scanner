#!/bin/bash
# Shared logic of ros1_container.sh and ros2_container.sh (included via "source").
#
# Rule: only ONE scanner container runs at a time. "start" aborts if the other one is running;
# switching = first end the running one with "stop" (this also ends a running recording).
#
# Containers run as khadas (1000:1000) so the bags on the host belong to khadas.
# HOME=/tmp: UID 1000 has no home in the image; ROS writes logs to ~/.ros/log.
# Root inside the container: docker exec -it -u 0 <name> bash

SCANNER_CONTAINERS="scanner-ros1 scanner-ros2"
BASE="$HOME/scanner"
RUN_AS="${RUN_AS:-1000:1000}"
LOCK=/tmp/scanner-container.lock

is_running() { [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = true ]; }

# container_main NAME IMAGE SOURCE-COMMAND start|stop|shell
container_main() {
  local name=$1 image=$2 src=$3 cmd=$4 other
  case "$cmd" in
    start)
      # lock so two simultaneous calls (e.g. web interface + ssh) do not overtake each other
      exec 9>"$LOCK"
      flock -w 30 9 || { echo "ERROR: lock $LOCK not free" >&2; return 1; }
      for other in $SCANNER_CONTAINERS; do
        [ "$other" = "$name" ] && continue
        if is_running "$other"; then
          echo "ERROR: $other is still running – call its script with 'stop' first." >&2
          return 1
        fi
      done
      if is_running "$name"; then
        echo "$name is already running."; return 0
      fi
      docker rm "$name" >/dev/null 2>&1 || true   # remove a stopped leftover with the same name
      mkdir -p "$BASE/bags"
      docker run -d --name "$name" \
        --network host --ipc host \
        --user "$RUN_AS" -e HOME=/tmp -e USER=khadas \
        -v "$BASE/config:/config:ro" \
        -v "$BASE/bags:/bags" \
        "$image" sleep infinity
      ;;
    stop)
      docker rm -f "$name"
      ;;
    shell)
      docker exec -it "$name" bash -c "$src && exec bash"
      ;;
    *)
      echo "Usage: $0 {start|stop|shell}"; return 1 ;;
  esac
}
