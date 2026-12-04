#!/bin/bash
# Starts/stops the ROS 2 container (Humble) on the VIM3.
#   ./ros2_container.sh start   – start the container in the background (aborts if scanner-ros1 is running)
#   ./ros2_container.sh stop    – stop and remove the container
#   ./ros2_container.sh shell   – shell in the running container (ROS already sourced)
# Details (user 1000:1000, only one container): see container_common.sh
set -e
source "$(dirname "$0")/container_common.sh"
container_main scanner-ros2 scanner-ros2:humble \
  "source /opt/ros/humble/setup.bash && source /ws/install/setup.bash" "$1"
