cmake_minimum_required(VERSION 3.8)
project(logitle_sim_world)
find_package(ament_cmake REQUIRED)
install(DIRECTORY launch worlds maps routes config rviz source_maps docs
  DESTINATION share/${PROJECT_NAME})
install(PROGRAMS scripts/generate_world.py scripts/validate_assets.py
  DESTINATION lib/${PROJECT_NAME})
install(FILES README.md DESTINATION share/${PROJECT_NAME})
ament_package()
