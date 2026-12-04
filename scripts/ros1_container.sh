#!/bin/bash
# Starts/stops the ROS 1 container (Noetic) on the VIM3.
#   ./ros1_container.sh start   – start the container in the background (aborts if scanner-ros2 is running)
#   ./ros1_container.sh stop    – stop and remove the container
#   ./ros1_container.sh shell   – shell in the running container (ROS already sourced)
# Details (user 1000:1000, only one container): see container_common.sh
set -e
source "$(dirname "$0")/container_common.sh"
container_main scanner-ros1 scanner-ros1:noetic \
  "source /opt/ros/noetic/setup.bash && source /ws/install/setup.bash" "$1"
