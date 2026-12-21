cmake_minimum_required(VERSION 3.16)
project(as2_mapping LANGUAGES C CXX)
find_package(RTABMap 0.23 REQUIRED COMPONENTS core)
find_package(OpenCV REQUIRED COMPONENTS core)
add_executable(worker memory_worker.cpp)
target_compile_features(worker PRIVATE cxx_std_17)
target_link_libraries(worker PRIVATE rtabmap::core rtabmap::utilite opencv_core)

# Optional standalone OpenVINS build, kept outside ROS and the RTAB process.
set(OPENVINS_ROOT "$ENV{HOME}/as2_platform/open_vins" CACHE PATH "OpenVINS source tree")
if(EXISTS "${OPENVINS_ROOT}/ov_msckf/build/libov_msckf_lib.so")
    find_package(Eigen3 REQUIRED)
    find_package(Boost REQUIRED COMPONENTS filesystem thread date_time)
    find_package(Ceres REQUIRED)
    find_package(OpenCV REQUIRED COMPONENTS core imgproc features2d video calib3d imgcodecs)
    add_executable(camera_clock camera_clock.cpp)
    target_compile_features(camera_clock PRIVATE cxx_std_17)
    target_compile_definitions(camera_clock PRIVATE ROS_AVAILABLE=0 ENABLE_ARUCO_TAGS=0)
    target_include_directories(camera_clock PRIVATE
        "${OPENVINS_ROOT}/ov_core/src" "${OPENVINS_ROOT}/ov_init/src"
        "${OPENVINS_ROOT}/ov_msckf/src" ${OpenCV_INCLUDE_DIRS} ${CERES_INCLUDE_DIRS})
    target_link_libraries(camera_clock PRIVATE "${OPENVINS_ROOT}/ov_msckf/build/libov_msckf_lib.so"
        Eigen3::Eigen ${OpenCV_LIBRARIES} ${Boost_LIBRARIES} ${CERES_LIBRARIES})
endif()
