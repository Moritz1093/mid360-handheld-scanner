"""Launch for the Mid-360 with selectable format.

Mounted to /config so changes need no image rebuild.

    ros2 launch /config/livox_mid360_launch.py xfer_format:=0   # PointCloud2
    ros2 launch /config/livox_mid360_launch.py xfer_format:=1   # Livox CustomMsg
"""
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    args = [
        DeclareLaunchArgument(
            'xfer_format', default_value='0',
            description='0 = PointCloud2 (PointXYZRTLT), 1 = livox_ros_driver2/CustomMsg'),
        DeclareLaunchArgument('publish_freq', default_value='10.0',
                              description='Punktwolken pro Sekunde (5.0 / 10.0 / 20.0 ...)'),
        DeclareLaunchArgument('frame_id', default_value='livox_frame'),
        DeclareLaunchArgument('user_config_path', default_value='/config/MID360_config.json'),
    ]

    params = [{
        'xfer_format': ParameterValue(LaunchConfiguration('xfer_format'), value_type=int),
        'multi_topic': 0,
        'data_src': 0,
        'publish_freq': ParameterValue(LaunchConfiguration('publish_freq'), value_type=float),
        'output_data_type': 0,
        'frame_id': LaunchConfiguration('frame_id'),
        'lvx_file_path': '/tmp/unused.lvx',
        'user_config_path': LaunchConfiguration('user_config_path'),
        'cmdline_input_bd_code': 'livox0000000001',
    }]

    driver = Node(
        package='livox_ros_driver2',
        executable='livox_ros_driver2_node',
        name='livox_lidar_publisher',
        output='screen',
        parameters=params,
    )
    return LaunchDescription(args + [driver])
