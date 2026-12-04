#!/bin/bash
# Crash test: start a recording, kill the container with "docker kill" (SIGKILL) after DUR seconds.
# Runs on the VIM3 (host); the matching container must be running. Default: CustomMsg + compression,
# small split files (SPLIT_MB) so there are finished parts AND an interrupted one.
#   ROS=1 DUR=60 ./crashtest.sh   → ~/scanner/bags/crash_ros1/  (rosbag --lz4, .bag.active is left over)
#   ROS=2 DUR=60 ./crashtest.sh   → ~/scanner/bags/crash_ros2/  (mcap + zstd_fast)
# The kill time (Unix seconds, host clock) is written to <folder>/kill_time.txt → expected number of messages.
#
# Note: docker kill simulates a crash of recorder/container, NOT a power loss
# (the kernel page cache is kept and still written).
set -u
DUR=${DUR:-60}
ROS=${ROS:-1}
SPLIT_MB=${SPLIT_MB:-100}

if [ "$ROS" = 1 ]; then
  C=scanner-ros1; D=crash_ros1
  SRC="source /opt/ros/noetic/setup.bash && source /ws/install/setup.bash"
  LAUNCH="roslaunch /config/livox_mid360.launch xfer_format:=1"
  REC="rosbag record --split --size=$SPLIT_MB --lz4 -O /bags/$D/crash.bag /livox/lidar /livox/imu"
else
  C=scanner-ros2; D=crash_ros2
  SRC="source /opt/ros/humble/setup.bash && source /ws/install/setup.bash"
  LAUNCH="ros2 launch /config/livox_mid360_launch.py xfer_format:=1"
  REC="ros2 bag record -s mcap --storage-preset-profile zstd_fast --max-bag-size $((SPLIT_MB * 1000000)) \
       -o /bags/$D/crash /livox/lidar /livox/imu"
fi
OUT=$HOME/scanner/bags/$D
[ -e "$OUT" ] && { echo "ERROR: $OUT already exists" >&2; exit 1; }
mkdir -p "$OUT"

docker exec -d $C bash -c "$SRC && $LAUNCH > /bags/$D/driver.log 2>&1"
sleep 12
docker exec -d $C bash -c "$SRC && $REC > /bags/$D/record.log 2>&1"
echo "$(date +%T) recording, kill in $DUR s"
sleep "$DUR"
date +%s.%N > "$OUT/kill_time.txt"
docker kill "$C" >/dev/null
echo "$(date +%T) $C killed (status: $(docker inspect -f '{{.State.Status}}' $C))"
ls -la "$OUT"
