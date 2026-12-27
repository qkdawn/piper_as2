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
  if (argc < 3) return 2;
  const bool rgb = argc > 3 && std::string(argv[3]) == "--rgb";
  const int stream_index = rgb ? 4 : 3;
  if (argc > stream_index + 1) return 2;
  const bool live = std::string(argv[1]) == "--live";
  ros::NodeHandle nh;
  image_transport::ImageTransport it(nh);
  LIVMapper mapper(nh);
  mapper.initializeSubscribersAndPublishers(nh, it);
  auto fused = nh.advertise<geometry_msgs::PoseStamped>("as2/livo/pose", 10);
  std::ofstream frames;
  if (argc > stream_index) {
    frames.exceptions(std::ios::failbit | std::ios::badbit);
    frames.open(argv[stream_index], std::ios::binary);
  }
  std::filesystem::path output(argv[2]);
  // Keep FAST-LIVO2's PointCloud2 message intact. Its header uses wall time,
  // so record at the exposure time of the synchronous VIO publication.
  rosbag::Bag colors;
  ros::CallbackQueue color_queue;
  ros::NodeHandle color_node(nh);
  ros::Subscriber color_sub;
  ros::Time exposure;
  if (rgb) {
    colors.open((output / "rgb.bag").string(), rosbag::bagmode::Write);
    color_node.setCallbackQueue(&color_queue);
    color_sub = color_node.subscribe<sensor_msgs::PointCloud2>("/cloud_registered", 0,
        [&](const sensor_msgs::PointCloud2ConstPtr &msg) {
          if (msg->width && msg->height)
            colors.write("/cloud_registered", exposure, *msg);
        });
  }
  std::ofstream poses, scans;
  poses.exceptions(std::ios::failbit | std::ios::badbit);
  scans.exceptions(std::ios::failbit | std::ios::badbit);
  poses.open(output / "poses.txt");
  scans.open(output / "body.f32", std::ios::binary);
  poses << std::setprecision(17);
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
    sweeps.begin(points.size(), mapper.returns_ns.latest());
  };
  auto drain = [&] {
    auto &group = mapper.LidarMeasures;
    while (!mapper.img_time_buffer.empty()) {
      const auto stamp = mapper.img_time_buffer.front().toNSec();
      const auto queued = mapper.img_time_buffer.size();
      if (!mapper.sync_packages(group)) {
        if (mapper.img_time_buffer.size() < queued) continue;
        break;
      }
      // VIO may annotate or convert the BGR image in place.
      cv::Mat image;
      if (frames.is_open() && group.lio_vio_flg == VIO)
        image = group.measures.back().img.clone();
      mapper.handleFirstFrame();
      mapper.processImu();
      mapper.stateEstimationAndMapping();
      if (rgb) {
        exposure.fromNSec(stamp);
        color_queue.callAvailable();
      }
      if (group.lio_vio_flg == LIO) {
        // VIO clears feats_undistort. AS2 uses identity LiDAR-to-IMU.
        consumedPoints = group.pcl_proc_cur->size();
        slice.clear();
        for (const auto &p : *mapper.feats_undistort)
          slice.insert(slice.end(), {p.x, p.y, p.z});
      } else if (group.lio_vio_flg == VIO) {
        const auto &state = mapper._state;
        const auto xyz = sweeps.update(consumedPoints, slice, stamp,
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
        mapper.img_cbk(image);
      } else {
        throw std::runtime_error("Unexpected input type");
      }
      drain();
    }
  }
  poses.close();
  scans.close();
  if (rgb) colors.close();
  if (!pairs) throw std::runtime_error("No synchronized FAST-LIVO2 output");
  if (frames.is_open()) {
    const uint64_t end = 0;
    frames.write(reinterpret_cast<const char*>(&end), sizeof(end));
    frames.close();
  }
  return 0;
}
