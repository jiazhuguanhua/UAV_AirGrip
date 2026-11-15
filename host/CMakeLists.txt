cmake_minimum_required(VERSION 3.0.2)
project(uav_airgrip_host)
find_package(catkin REQUIRED COMPONENTS rospy std_msgs std_srvs)
catkin_package()
catkin_install_python(PROGRAMS python/host_ros.py
  DESTINATION ${CATKIN_PACKAGE_BIN_DESTINATION})
install(DIRECTORY launch DESTINATION ${CATKIN_PACKAGE_SHARE_DESTINATION})
