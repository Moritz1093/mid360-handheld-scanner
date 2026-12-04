# ROS 2 Humble + Livox-SDK2 + livox_ros_driver2 for the Mid-360
# Built directly on the VIM3 (arm64). The base image is multi-arch.
#
# Build:   docker build -t scanner-ros2:humble ros2/
# Config:  NOT built in, mounted to /config at runtime
#          (MID360_config.json + livox_mid360_launch.py)

FROM ros:humble

ARG DEBIAN_FRONTEND=noninteractive
# Parallel compile jobs (4 GB RAM on the VIM3 → not all 6 cores)
ARG BUILD_JOBS=3
# Pinned commits (master changes, e.g. HUMBLE_ROS → DISTRO_ROS in Sept. 2026)
# Livox-SDK2 master as of 2026-11-20
ARG LIVOX_SDK2_REF=c0796f04c143143899c87a773d9f6b7136453c0b
# livox_ros_driver2 "Support Mid360L Lidar", 21.09.2026
ARG LIVOX_DRIVER_REF=21445540f0d100dc86a7e6df312dd70bbdb4afdf

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# Tools + rosbag2 (zstd compression, mcap as an alternative to sqlite3)
RUN apt-get update && apt-get install -y --no-install-recommends \
        git build-essential cmake \
        python3-colcon-common-extensions \
        ros-humble-rosbag2 \
        ros-humble-rosbag2-compression-zstd \
        ros-humble-rosbag2-storage-mcap \
    && rm -rf /var/lib/apt/lists/*

# ---- Livox-SDK2 ------------------------------------------------------------
RUN git clone https://github.com/Livox-SDK/Livox-SDK2.git /opt/src/Livox-SDK2 \
    && rm -f /opt/versions.txt \
    && cd /opt/src/Livox-SDK2 && git checkout "${LIVOX_SDK2_REF}" \
    && echo "Livox-SDK2 $(git rev-parse HEAD)" >> /opt/versions.txt \
    && mkdir build && cd build \
    && cmake .. -DCMAKE_BUILD_TYPE=Release \
    && make -j"${BUILD_JOBS}" && make install && ldconfig \
    && rm -rf /opt/src/Livox-SDK2/build

# ---- livox_ros_driver2 -----------------------------------------------------
WORKDIR /ws
RUN git clone https://github.com/Livox-SDK/livox_ros_driver2.git src/livox_ros_driver2 \
    && cd src/livox_ros_driver2 && git checkout "${LIVOX_DRIVER_REF}" \
    && echo "livox_ros_driver2 $(git rev-parse HEAD)" >> /opt/versions.txt \
    # equivalent to what build.sh prepares for "humble"
    && cp -f package_ROS2.xml package.xml \
    && cp -rf launch_ROS2/ launch/

# Dependencies from package.xml (PCL, pcl_conversions, ...)
RUN apt-get update && rosdep update --rosdistro humble \
    && rosdep install --from-paths src --ignore-src -y --rosdistro humble \
    && rm -rf /var/lib/apt/lists/*

RUN source /opt/ros/humble/setup.bash \
    && MAKEFLAGS="-j${BUILD_JOBS}" colcon build \
        --executor sequential \
        --cmake-args -DROS_EDITION=ROS2 -DDISTRO_ROS=humble -DCMAKE_BUILD_TYPE=Release \
    && rm -rf build log

# DDS local only: point clouds must not go to the Wi-Fi
# (the Livox SDK uses its own UDP on eth0 and is not affected)
ENV ROS_LOCALHOST_ONLY=1

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh \
    && echo 'source /opt/ros/humble/setup.bash && source /ws/install/setup.bash' >> /root/.bashrc

ENTRYPOINT ["/entrypoint.sh"]
CMD ["bash"]
