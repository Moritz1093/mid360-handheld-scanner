#!/bin/bash
# Test recordings for all four combinations (format × compression).
# Runs on the VIM3 (host); the matching container must be running.
#   ROS=2 DUR=180 STORAGE=sqlite3 ./bagtest.sh   → ROS 2, results in ~/logs/bagtest_<storage>/,
#                                                  bags in ~/scanner/bags/test_<storage>/
#                                                  STORAGE: sqlite3 (Humble default) or mcap
#   ROS=1 DUR=180 ./bagtest.sh                   → ROS 1 (.bag, lz4), results in ~/logs/bagtest_ros1/,
#                                                  bags in ~/scanner/bags/test_ros1/
# Evaluation: bag_analyze.py (see there)
set -u
DUR=${DUR:-180}
ROS=${ROS:-2}

if [ "$ROS" = 1 ]; then
  C=scanner-ros1
  TAG=ros1
  SRC="source /opt/ros/noetic/setup.bash && source /ws/install/setup.bash"
  LAUNCH="roslaunch /config/livox_mid360.launch"
  COMBOS=("pc2 0 none" "pc2 0 lz4" "custom 1 none" "custom 1 lz4")
else
  C=scanner-ros2
  STORAGE=${STORAGE:-sqlite3}
  TAG=$STORAGE
  SRC="source /opt/ros/humble/setup.bash && source /ws/install/setup.bash"
  LAUNCH="ros2 launch /config/livox_mid360_launch.py"
  COMBOS=("pc2 0 none" "pc2 0 zstd" "custom 1 none" "custom 1 zstd")
fi
BAGS=/bags/test_$TAG                 # path inside the container
RES=$HOME/logs/bagtest_$TAG
mkdir -p "$HOME/scanner/bags/test_$TAG" "$RES"

stop_driver() {
  docker exec $C pkill -INT -f "$LAUNCH" 2>/dev/null
  sleep 3
  docker exec $C pkill -9 -f livox_ros_driver2_node 2>/dev/null
  true
}

for combo in "${COMBOS[@]}"; do
  set -- $combo
  name="${1}_${3}"; fmt=$2; comp=$3
  echo "=== $(date +%T) $name (ROS $ROS, xfer_format=$fmt, compression=$comp, storage=$TAG)"

  stop_driver
  docker exec -d $C bash -c "$SRC && $LAUNCH xfer_format:=$fmt > $BAGS/driver_$name.log 2>&1"
  sleep 12

  if [ "$ROS" = 1 ]; then
    # ROS 1: split files of 1024 MB, lz4 per chunk; buffer -b = default 256 MB
    mkdir -p "$HOME/scanner/bags/test_$TAG/$name"
    args=""; [ "$comp" = lz4 ] && args="--lz4"
    rec="rosbag record --split --size=1024 $args -O $BAGS/$name/$name.bag /livox/lidar /livox/imu"
  else
    # sqlite3: rosbag2 compression per message
    # mcap:    cannot do "message" under Humble → its own chunk compression (zstd_fast), without a second copy
    args=""
    if [ "$comp" = zstd ]; then
      if [ "$STORAGE" = mcap ]; then args="--storage-preset-profile zstd_fast"
      else args="--compression-mode message --compression-format zstd"; fi
    fi
    rec="ros2 bag record -s $STORAGE -o $BAGS/$name --max-bag-size 1000000000 $args /livox/lidar /livox/imu"
  fi

  # measurement in parallel to the recording: total CPU, CPU per process, temperature
  mpstat 5 > "$RES/$name.mpstat" & MP=$!
  pidstat -u -h -l 5 > "$RES/$name.pidstat" & PP=$!
  ( while true; do
      echo "$(date +%s) $(cat /sys/class/thermal/thermal_zone0/temp) $(cat /sys/class/thermal/thermal_zone1/temp)"
      sleep 5
    done ) > "$RES/$name.temp" & TP=$!

  docker exec $C bash -c "$SRC && timeout -s INT $DUR $rec" > "$RES/$name.record.log" 2>&1

  kill $MP $PP $TP 2>/dev/null
  wait $MP $PP $TP 2>/dev/null
  sleep 3
done
stop_driver
echo "=== $(date +%T) done"
