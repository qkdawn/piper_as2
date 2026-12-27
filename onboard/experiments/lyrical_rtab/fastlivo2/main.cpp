// AS2MAP supplies timestamped JT128, IMU and JPEG records over stdin. The ROS 2
// graph is local to this job. Archive the actual publisher message before any
// middleware queue, with exposure time separate from the original ROS header.
#include "LIVMapper.h"
#include "sweeps.hpp"
#include "live_input.hpp"
#include <rclcpp/serialization.hpp>
#include <sqlite3.h>

using Cloud = sensor_msgs::msg::PointCloud2;
namespace fs = std::filesystem;

class ColorBag {
  sqlite3 *db = nullptr;
  sqlite3_stmt *insert = nullptr;
  rclcpp::Serialization<Cloud> serializer;
  rclcpp::SerializedMessage cdr;

  void check(int rc) {
    if (rc != SQLITE_OK) throw std::runtime_error(sqlite3_errmsg(db));
  }
public:
  explicit ColorBag(const fs::path &path) {
    check(sqlite3_open(path.c_str(), &db));
    check(sqlite3_exec(db,
      "CREATE TABLE topics(id INTEGER PRIMARY KEY,name TEXT NOT NULL,type TEXT NOT NULL,"
      "serialization_format TEXT NOT NULL,offered_qos_profiles TEXT NOT NULL);"
      "INSERT INTO topics VALUES(1,'/cloud_registered','sensor_msgs/msg/PointCloud2','cdr','');"
      "CREATE TABLE messages(id INTEGER PRIMARY KEY,topic_id INTEGER NOT NULL,"
      "timestamp INTEGER NOT NULL,data BLOB NOT NULL);"
      "CREATE INDEX timestamp_idx ON messages(timestamp);", nullptr, nullptr, nullptr));
    check(sqlite3_prepare_v2(db, "INSERT INTO messages(topic_id,timestamp,data) VALUES(1,?,?)",
                             -1, &insert, nullptr));
  }
  void write(uint64_t exposure, const Cloud &cloud) {
    serializer.serialize_message(&cloud, &cdr);
    check(sqlite3_bind_int64(insert, 1, exposure));
    check(sqlite3_bind_blob(insert, 2, cdr.get_rcl_serialized_message().buffer, cdr.size(), SQLITE_STATIC));
    if (sqlite3_step(insert) != SQLITE_DONE) throw std::runtime_error(sqlite3_errmsg(db));
    check(sqlite3_reset(insert));
    check(sqlite3_clear_bindings(insert));
  }
  ~ColorBag() {
    sqlite3_finalize(insert);
    sqlite3_close(db);
  }
};

void map_stream(const rclcpp::Node::SharedPtr &node, const fs::path &spool) {
  LIVMapper mapper(node);
  mapper.initializeSubscribersAndPublishers(node);
  as2::Camera camera(*node);
  ColorBag bag("rgb/rgb_0.db3");
  uint32_t frames = 0;
  uint64_t points = 0, exposure = 0;
  mapper.on_registered = [&](const Cloud &cloud) {
    if (!cloud.width || !cloud.height) return;
    bag.write(exposure, cloud);
    points += uint64_t(cloud.width) * cloud.height;
    as2::publish_frame(cloud, exposure, mapper._state.pos_end, spool, ++frames, points);
  };

  std::ofstream poses, scans;
  poses.exceptions(std::ios::failbit | std::ios::badbit);
  scans.exceptions(std::ios::failbit | std::ios::badbit);
  poses.open("poses.txt");
  scans.open("body.f32", std::ios::binary);
  poses << std::setprecision(17);
  SweepBuffer sweeps;
  std::vector<float> slice;
  size_t consumed = 0, pairs = 0;
  auto &group = mapper.LidarMeasures;
  std::cin.tie(nullptr);
  while (true) {
    const char kind = as2::take<char>();
    if (kind == 'E') break;
    const auto ns = as2::take<uint64_t>();
    if (kind == 'I') mapper.imu_cbk(as2::imu(ns));
    else if (kind == 'J') mapper.img_cbk(camera.image(ns));
    else if (kind == 'C') {
      const auto queued = mapper.lid_raw_data_buffer.size();
      mapper.standard_pcl_cbk(as2::scan(ns));
      if (mapper.lid_raw_data_buffer.size() != queued + 1 || mapper.lid_raw_data_buffer.back()->empty())
        throw std::runtime_error("Missing JT128 scan after preprocessing");
      sweeps.begin(mapper.lid_raw_data_buffer.back()->size(), mapper.returns_ns.latest());
    } else throw std::runtime_error("Unknown AS2 sensor record");

    while (!mapper.img_time_buffer.empty()) {
      exposure = mapper.img_time_buffer.front().nanoseconds();
      const auto queued = mapper.img_time_buffer.size();
      if (!mapper.sync_packages(group)) {
        if (mapper.img_time_buffer.size() < queued) continue;
        break;
      }
      mapper.handleFirstFrame();
      mapper.processImu();
      mapper.stateEstimationAndMapping();
      if (group.lio_vio_flg == LIO) {
        consumed = group.pcl_proc_cur->size();
        slice.clear();
        for (const auto &p : *mapper.feats_undistort)
          slice.insert(slice.end(), {p.x, p.y, p.z});
      } else if (group.lio_vio_flg == VIO) {
        const auto &state = mapper._state;
        const auto xyz = sweeps.update(consumed, slice, exposure, state.rot_end, state.pos_end);
        if (slice.empty() && xyz.empty()) continue;
        Eigen::Quaterniond q(state.rot_end);
        poses << exposure << ' ' << state.pos_end.transpose() << ' '
              << q.coeffs().transpose() << ' ' << xyz.size()/3 << '\n';
        if (!xyz.empty()) {
          scans.write(reinterpret_cast<const char*>(xyz.data()), xyz.size()*sizeof(float));
          ++pairs;
        }
      }
    }
  }
  poses.close();
  scans.close();
  if (!frames || !pairs) throw std::runtime_error("Missing native color or synchronized body scans");
}

int main(int argc, char **argv) {
  const auto spool = std::getenv("AS2_RGB_DIR");
  if (!spool) throw std::runtime_error("Missing AS2_RGB_DIR");
  rclcpp::init(argc, argv);
  map_stream(std::make_shared<rclcpp::Node>("laserMapping"), spool);
  rclcpp::shutdown();
}
