"""Gazebo arena, simulation clock, lifecycle map server and RViz (no robot)."""

import os
import shlex

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def launch_setup(context):
    share = get_package_share_directory('logitle_sim_world')
    detailed = LaunchConfiguration('detailed').perform(context).lower() == 'true'
    name = 'logitle_detailed' if detailed else 'logitle'
    world = os.path.join(share, 'worlds', name + '.sdf')
    server_only = LaunchConfiguration('headless').perform(context).lower() == 'true'
    gz_args = ('-r -s ' if server_only else '-r ') + shlex.quote(world)
    return [
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(
                get_package_share_directory('ros_gz_sim'), 'launch', 'gz_sim.launch.py')),
            launch_arguments={'gz_args': gz_args, 'on_exit_shutdown': 'true'}.items()),
        Node(package='ros_gz_bridge', executable='parameter_bridge', name='world_clock_bridge',
             parameters=[{'config_file': os.path.join(share, 'config', 'clock_bridge.yaml')}]),
        Node(package='nav2_map_server', executable='map_server', name='map_server',
             condition=IfCondition(LaunchConfiguration('map_server')),
             parameters=[{'use_sim_time': True, 'yaml_filename': os.path.join(share, 'maps', name + '.yaml'),
                          'frame_id': 'map', 'topic_name': 'map'}], output='screen'),
        Node(package='nav2_lifecycle_manager', executable='lifecycle_manager', name='lifecycle_manager_map',
             condition=IfCondition(LaunchConfiguration('map_server')),
             parameters=[{'use_sim_time': True, 'autostart': True, 'node_names': ['map_server']}]),
        Node(package='rviz2', executable='rviz2', name='arena_rviz',
             condition=IfCondition(LaunchConfiguration('rviz')),
             arguments=['-d', os.path.join(share, 'rviz', 'arena.rviz')],
             parameters=[{'use_sim_time': True}], output='screen'),
    ]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('detailed', default_value='true', choices=['true', 'false'],
                              description='Include static pickup arms and workstation conveyors.'),
        DeclareLaunchArgument('headless', default_value='false', choices=['true', 'false']),
        DeclareLaunchArgument('rviz', default_value='true', choices=['true', 'false']),
        DeclareLaunchArgument('map_server', default_value='true', choices=['true', 'false'],
                              description='Disable when Nav2 bringup starts its own map server.'),
        OpaqueFunction(function=launch_setup),
    ])
