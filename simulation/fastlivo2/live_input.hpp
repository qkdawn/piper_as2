#pragma once

// Private little-endian stdin from the AS2 recorder. No ROS 1/ROS 2 graph bridge.
// C = N packed JT128 returns, I = acceleration and angular rate, J = JPEG.
// Every event includes a nanosecond timestamp on the recorder's clock.
#include <boost/make_shared.hpp>
#include <cv_bridge/cv_bridge.h>
#include <opencv2/calib3d.hpp>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>
#include <ros/ros.h>
#include <sensor_msgs/Imu.h>
#include <sensor_msgs/PointCloud2.h>
#include <lz4.h>
#include <zlib.h>
#include <Eigen/Core>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>

namespace as2 {
inline void read(void *data, size_t bytes) {
  if (!std::cin.read(static_cast<char *>(data), bytes))
    throw std::runtime_error("Interrupted AS2 sensor stream");
}

template<class T> T take() {
  T value;
  read(&value, sizeof(value));
  return value;
}

inline sensor_msgs::PointCloud2Ptr scan(uint64_t ns) {
  auto msg = boost::make_shared<sensor_msgs::PointCloud2>();
  msg->header.stamp.fromNSec(ns);
  msg->header.frame_id = "utlidar_lidar";
  msg->height = 1;
  msg->width = take<uint32_t>();
  if (!msg->width || msg->width > 1000000) throw std::runtime_error("Bad JT128 count");
  using Field = sensor_msgs::PointField;
  auto field = [&](const char *name, uint8_t type, uint32_t offset) {
    Field f;
    f.name = name; f.count = 1; f.offset = offset; f.datatype = type;
    msg->fields.push_back(f);
  };
  field("x", Field::FLOAT32, 0);
  field("y", Field::FLOAT32, 4);
  field("z", Field::FLOAT32, 8);
  field("intensity", Field::FLOAT32, 12);
  field("ring", Field::UINT16, 16);
  field("timestamp", Field::FLOAT64, 18);
  msg->is_dense = true;
  msg->point_step = 26;
  msg->row_step = msg->width * msg->point_step;
  msg->data.resize(msg->row_step);
  read(msg->data.data(), msg->row_step);
  return msg;
}

inline sensor_msgs::ImuPtr imu(uint64_t ns) {
  auto msg = boost::make_shared<sensor_msgs::Imu>();
  msg->header.stamp.fromNSec(ns);
  msg->header.frame_id = "utlidar_lidar";
  msg->orientation_covariance[0] = -1.;
  for (auto *v : {&msg->linear_acceleration, &msg->angular_velocity}) {
    v->x = take<double>(); v->y = take<double>(); v->z = take<double>();
  }
  return msg;
}

class Camera {
  cv::Mat u, v;
public:
  explicit Camera(ros::NodeHandle &nh) {
    std::vector<double> k, d;
    std::string model;
    if (!nh.getParam("as2/intrinsics", k) || k.size() != 4 ||
        !nh.getParam("as2/distortion", d) || !nh.getParam("as2/model", model))
      throw std::runtime_error("Missing camera calibration");
    const cv::Mat K = (cv::Mat_<double>(3,3) << k[0],0,k[2],0,k[1],k[3],0,0,1);
    const auto eye = cv::Mat::eye(3,3,CV_64F);
    if (model == "fisheye")
      cv::fisheye::initUndistortRectifyMap(K,d,eye,K,{1280,720},CV_32FC1,u,v);
    else if (model == "plumb_bob")
      cv::initUndistortRectifyMap(K,d,eye,K,{1280,720},CV_32FC1,u,v);
    else throw std::runtime_error("Unsupported camera model");
  }

  sensor_msgs::ImagePtr image(uint64_t ns) const {
    const auto length = take<uint32_t>();
    if (!length || length > 16 * 1024 * 1024) throw std::runtime_error("Bad JPEG length");
    std::vector<uint8_t> jpeg(length);
    read(jpeg.data(), length);
    const auto frame = cv::imdecode(jpeg, cv::IMREAD_COLOR);
    if (frame.size() != u.size()) throw std::runtime_error("AS2 image size changed");
    cv_bridge::CvImage rectified;
    rectified.header.stamp.fromNSec(ns);
    rectified.header.frame_id = "front_optical";
    rectified.encoding = "bgr8";
    cv::remap(frame, rectified.image, u, v, cv::INTER_LINEAR);
    return rectified.toImageMsg();
  }
};

// Little-endian RGB1 header <4sIQI3fII>, then one independent LZ4 block.
// Gather the original bytes, never round-trip coordinates through floating point.
inline void publish_frame(const sensor_msgs::PointCloud2 &cloud, uint64_t stamp,
                          const Eigen::Vector3d &position, const std::filesystem::path &dir,
                          uint32_t sequence, uint64_t total) {
  using Field = sensor_msgs::PointField;
  auto offset = [&](const char *name) {
    for (const auto &f : cloud.fields)
      if (f.name == name && f.datatype == Field::FLOAT32 && f.count == 1 &&
          size_t(f.offset) + 4 <= cloud.point_step) return f.offset;
    throw std::runtime_error("Missing FAST-LIVO2 XYZRGB field");
  };
  const auto x = offset("x"), y = offset("y"), z = offset("z"), rgb = offset("rgb");
  const size_t count = size_t(cloud.width) * cloud.height;
  if (cloud.is_bigendian || !count || count > LZ4_MAX_INPUT_SIZE / 15 ||
      cloud.row_step < size_t(cloud.width) * cloud.point_step ||
      cloud.data.size() < size_t(cloud.row_step) * cloud.height ||
      cloud.header.frame_id != "camera_init")
    throw std::runtime_error("Unexpected FAST-LIVO2 RGB layout");
  const uint32_t offsets[] = {x,x+1,x+2,x+3, y,y+1,y+2,y+3, z,z+1,z+2,z+3, rgb+2,rgb+1,rgb};
  std::vector<uint8_t> raw(15 * count), planes(15 * count);
  for (size_t row = 0; row < cloud.height; ++row) {
    const auto *p = cloud.data.data() + row * cloud.row_step;
    for (size_t i = 0; i < cloud.width; ++i, p += cloud.point_step)
      for (size_t k = 0; k < 15; ++k)
        raw[15 * (row * cloud.width + i) + k] = p[offsets[k]];
  }
  for (size_t k = 0; k < 15; ++k)
    for (size_t i = 0; i < count; ++i)
      planes[k * count + i] = raw[15 * i + k];
  std::vector<char> block(LZ4_compressBound(planes.size()));
  const int length = LZ4_compress_default(reinterpret_cast<const char *>(planes.data()),
                                         block.data(), planes.size(), block.size());
  if (length <= 0) throw std::runtime_error("LZ4 compression failed");
  char header[40] = {'R','G','B','1'};
  const uint32_t points = count;
  const Eigen::Vector3f xyz = position.cast<float>();
  std::memcpy(header + 4, &sequence, 4);
  std::memcpy(header + 8, &stamp, 8);
  std::memcpy(header + 16, &points, 4);
  std::memcpy(header + 20, xyz.data(), 12);
  std::memcpy(header + 32, &length, 4);
  const uint32_t crc = crc32(crc32(0, reinterpret_cast<Bytef *>(header), 36),
                             raw.data(), raw.size());
  std::memcpy(header + 36, &crc, 4);

  // Publish the high-water mark only after the immutable frame is readable.
  std::ofstream out;
  out.exceptions(std::ios::failbit | std::ios::badbit);
  out.open(dir / "frame.tmp", std::ios::binary);
  out.write(header, sizeof header);
  out.write(block.data(), length);
  out.close();
  std::filesystem::rename(dir / "frame.tmp", dir / (std::to_string(sequence) + ".lz4"));
  out.open(dir / "head.tmp");
  out << sequence << ' ' << stamp << ' ' << total << '\n';
  out.close();
  std::filesystem::rename(dir / "head.tmp", dir / "head");
}
} // namespace as2
