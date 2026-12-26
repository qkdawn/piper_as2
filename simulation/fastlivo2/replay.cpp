// Live ROS and bag input share the post-visual state and the
// full body scan, not the wall-clock stamped, FOV-limited RGB publication.
#include "LIVMapper.h"
#include "sweeps.hpp"
#include <ros/callback_queue.h>
#include <rosbag/bag.h>
#include <rosbag/view.h>
#include <filesystem>
#include <geometry_msgs/PoseStamped.h>

int main(int argc, char **argv) {
  ros::init(argc, argv, "laserMapping");
  if (argc != 3 && argc != 4) return 2;
  const bool live = std::string(argv[1]) == "--live";
  ros::NodeHandle nh;
  image_transport::ImageTransport it(nh);
  LIVMapper mapper(nh);
  mapper.initializeSubscribersAndPublishers(nh, it);
  auto fused = nh.advertise<geometry_msgs::PoseStamped>("as2/livo/pose", 10);
  std::ofstream frames;
  if (argc == 4) {
    frames.exceptions(std::ios::failbit | std::ios::badbit);
    frames.open(argv[3], std::ios::binary);
  }
  std::filesystem::path output(argv[2]);
  std::ofstream poses, scans;
  poses.exceptions(std::ios::failbit | std::ios::badbit);
  scans.exceptions(std::ios::failbit | std::ios::badbit);
  poses.open(output / "poses.txt");
  scans.open(output / "body.f32", std::ios::binary);
  poses << std::setprecision(17);
  std::deque<uint64_t> exposure;
  SweepBuffer sweeps;
  std::vector<float> slice;
  size_t consumedPoints = 0;
  size_t pairs = 0;
  auto cloudInput = [&](const sensor_msgs::PointCloud2ConstPtr &cloud) {
    const auto queued = mapper.lid_raw_data_buffer.size();
    mapper.standard_pcl_cbk(cloud);
    if (mapper.lid_raw_data_buffer.size() != queued + 1 ||
        mapper.lid_raw_data_buffer.back()->empty())
      throw std::runtime_error("Missing JT128 scan after preprocessing");
    const auto &points = mapper.lid_raw_data_buffer.back()->points;
    sweeps.begin(points.size(), mapper.lid_header_time_buffer.back() + points.back().curvature / 1000.);
  };
  // Retain integer exposure times alongside images accepted by the upstream filter.
  auto imageInput = [&](const sensor_msgs::ImageConstPtr &image) {
    mapper.img_cbk(image);
    if (mapper.img_buffer.size() > exposure.size())
      exposure.push_back(image->header.stamp.toNSec());
  };
  auto drain = [&] {
    auto &group = mapper.LidarMeasures;
    while (!exposure.empty()) {
      const auto stamp = exposure.front();
      const bool ready = mapper.sync_packages(group);
      const bool consumed = mapper.img_buffer.size() < exposure.size();
      if (consumed) exposure.pop_front();
      if (!ready) {
        if (consumed) continue;
        break;
      }
      // VIO may annotate or convert the BGR image in place.
      cv::Mat image;
      if (frames.is_open() && group.lio_vio_flg == VIO)
        image = group.measures.back().img.clone();
      mapper.handleFirstFrame();
      mapper.processImu();
      mapper.stateEstimationAndMapping();
      if (group.lio_vio_flg == LIO) {
        // VIO clears feats_undistort. AS2 uses identity LiDAR-to-IMU.
        consumedPoints = group.pcl_proc_cur->size();
        slice.clear();
        for (const auto &p : *mapper.feats_undistort)
          slice.insert(slice.end(), {p.x, p.y, p.z});
      } else if (group.lio_vio_flg == VIO) {
        const auto &state = mapper._state;
        const auto xyz = sweeps.update(consumedPoints, slice, group.measures.back().vio_time,
                                       state.rot_end, state.pos_end);
        if (slice.empty() && xyz.empty()) continue;
        Eigen::Quaterniond q(state.rot_end);
        poses << stamp << ' ' << state.pos_end.transpose() << ' '
              << q.coeffs().transpose() << ' ' << xyz.size()/3 << '\n';
        if (!xyz.empty())
          scans.write(reinterpret_cast<const char*>(xyz.data()), xyz.size()*sizeof(float));
        geometry_msgs::PoseStamped pose;
        pose.header.stamp.fromNSec(stamp);
        pose.header.frame_id = "camera_init";
        auto &pos = pose.pose.position;
        pos.x = state.pos_end.x(); pos.y = state.pos_end.y(); pos.z = state.pos_end.z();
        auto &rot = pose.pose.orientation;
        rot.x = q.x(); rot.y = q.y(); rot.z = q.z(); rot.w = q.w();
        fused.publish(pose);
        if (frames.is_open()) {
          if (image.type() != CV_8UC3 || image.cols != 1280 || image.rows != 720)
            throw std::runtime_error("Expected rectified AS2 BGR image");
          // A zero count preserves trajectory timing without a scan or image.
          const double values[] = {pos.x,pos.y,pos.z,rot.x,rot.y,rot.z,rot.w};
          const uint32_t count = xyz.size()/3;
          frames.write(reinterpret_cast<const char*>(&stamp), sizeof(stamp));
          frames.write(reinterpret_cast<const char*>(values), sizeof(values));
          frames.write(reinterpret_cast<const char*>(&count), sizeof(count));
          if (count) {
            frames.write(reinterpret_cast<const char*>(xyz.data()), xyz.size()*sizeof(float));
            frames.write(reinterpret_cast<const char*>(image.data), image.total()*image.elemSize());
          }
          frames.flush();
        }
        if (!xyz.empty()) ++pairs;
      }
    }
  };
  if (live) {
    mapper.sub_pcl.shutdown();
    mapper.sub_pcl = nh.subscribe<sensor_msgs::PointCloud2>(mapper.lid_topic, 200000, cloudInput);
    mapper.sub_img.shutdown();
    mapper.sub_img = nh.subscribe<sensor_msgs::Image>(mapper.img_topic, 200000, imageInput);
    while (ros::ok()) {
      ros::getGlobalCallbackQueue()->callOne(ros::WallDuration(.01));
      drain();
    }
  } else {
    rosbag::Bag bag(argv[1], rosbag::bagmode::Read);
    for (const auto &event : rosbag::View(bag)) {
      if (auto cloud = event.instantiate<sensor_msgs::PointCloud2>()) {
        cloudInput(cloud);
      } else if (auto imu = event.instantiate<sensor_msgs::Imu>()) {
        mapper.imu_cbk(imu);
      } else if (auto image = event.instantiate<sensor_msgs::Image>()) {
        imageInput(image);
      } else {
        throw std::runtime_error("Unexpected input type");
      }
      drain();
    }
  }
  poses.close();
  scans.close();
  if (!pairs) throw std::runtime_error("No synchronized FAST-LIVO2 output");
  if (frames.is_open()) {
    const uint64_t end = 0;
    frames.write(reinterpret_cast<const char*>(&end), sizeof(end));
    frames.close();
  }
  return 0;
}
