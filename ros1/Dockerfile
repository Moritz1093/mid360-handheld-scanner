# ROS 1 Noetic + Livox-SDK2 + livox_ros_driver2 for the Mid-360
# Built directly on the VIM3 (arm64). The base image is multi-arch.
#
# Build:   docker build -t scanner-ros1:noetic ros1/
# Config:  NOT built in, mounted to /config at runtime
#          (MID360_config.json + livox_mid360.launch)
#
# DISTRO_ROS pitfall: applies to ROS 2 only. The ROS 1 branch of the CMakeLists of the pinned
# commit does not evaluate DISTRO_ROS; build.sh only calls catkin_make -DROS_EDITION=ROS1 for ROS 1.

FROM ros:noetic

ARG DEBIAN_FRONTEND=noninteractive
# Parallel compile jobs (4 GB RAM on the VIM3 → not all 6 cores)
ARG BUILD_JOBS=3
# Same pinned commits as ros2/Dockerfile
# Livox-SDK2 master as of 2026-11-20
ARG LIVOX_SDK2_REF=c0796f04c143143899c87a773d9f6b7136453c0b
# livox_ros_driver2 "Support Mid360L Lidar", 21.09.2026
ARG LIVOX_DRIVER_REF=21445540f0d100dc86a7e6df312dd70bbdb4afdf

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# Tools (rosbag incl. lz4 is part of ros-base)
RUN apt-get update && apt-get install -y --no-install-recommends \
        git build-essential cmake \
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
    # equivalent to what build.sh prepares for "ROS1"
    && cp -f package_ROS1.xml package.xml

# Dependencies from package.xml (pcl_ros, ...)
RUN apt-get update && rosdep update --rosdistro noetic \
    && rosdep install --from-paths src --ignore-src -y --rosdistro noetic \
    && rm -rf /var/lib/apt/lists/*

# Install space to /ws/install (same path as in the ROS 2 image), build/devel removed afterwards
RUN source /opt/ros/noetic/setup.bash \
    && catkin_make install -j"${BUILD_JOBS}" \
        -DROS_EDITION=ROS1 -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/ws/install \
    && rm -rf build devel

# ROS master and nodes local only: point clouds must not go to the Wi-Fi
# (the Livox SDK uses its own UDP on eth0 and is not affected)
ENV ROS_MASTER_URI=http://localhost:11311 \
    ROS_HOSTNAME=localhost

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh \
    && echo 'source /opt/ros/noetic/setup.bash && source /ws/install/setup.bash' >> /root/.bashrc

ENTRYPOINT ["/entrypoint.sh"]
CMD ["bash"]
