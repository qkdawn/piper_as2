// ROS 2 Lyrical FollowPath adapter for the upstream Foxy SCAN pair.
// Only controller_server owns the Nav2 velocity output.
#include <nav2_core/controller.hpp>
#include <nav_msgs/msg/occupancy_grid.hpp>
#include "scan_turn.hpp"
#include <nav2_core/controller_exceptions.hpp>
#include <nav2_ros_common/node_utils.hpp>
#include <nav2_costmap_2d/costmap_2d_ros.hpp>
#include <nav2_regulated_pure_pursuit_controller/regulated_pure_pursuit_controller.hpp>
#include <pluginlib/class_list_macros.hpp>
#include <algorithm>
#include <atomic>
#include <cmath>
#include <mutex>
#include <string>

namespace as2 {
using Map = nav2_costmap_2d::Costmap2DROS;
using Path = nav_msgs::msg::Path;
using Pose = geometry_msgs::msg::PoseStamped;
using Cmd = geometry_msgs::msg::TwistStamped;
using Header = std_msgs::msg::Header;
using TurnGrid = nav_msgs::msg::OccupancyGrid;
static double angle(const geometry_msgs::msg::Quaternion &q) {
  return std::atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z));
}
// Reuse Nav2's angular speed profile. SCAN owns collision geometry.
class GoalRotation final
    : public nav2_regulated_pure_pursuit_controller::RegulatedPurePursuitController {
public:
  void rotate(const Pose &pose, const Pose &goal, const geometry_msgs::msg::Twist &speed,
              const TurnGrid &grid, double offset, Cmd &result) {
    std::lock_guard<std::mutex> params_lock(param_handler_->getMutex());
    const double yaw = angle(pose.pose.orientation);
    const double diff = angle(goal.pose.orientation) - yaw;
    const double delta = std::atan2(std::sin(diff), std::cos(diff));
    if (!turnClear(grid, pose.pose.position.x, pose.pose.position.y, yaw, delta, offset))
      throw nav2_core::NoValidControl("SCAN: collision or missing coverage during goal rotation");
    auto &v = result.twist;
    rotateToHeading(v.linear.x, v.angular.z, delta, speed);
  }
};

class ScanController final : public nav2_core::Controller {
  GoalRotation rotation_;
  std::shared_ptr<Map> map_;
  nav2::TransformBuffer::SharedPtr tf_;
  rclcpp::Clock::SharedPtr clock_;
  nav2::Publisher<Path>::SharedPtr path_;
  nav2::Subscription<Cmd>::SharedPtr output_;
  nav2::Subscription<Header>::SharedPtr fused_;
  nav2::Subscription<TurnGrid>::SharedPtr turn_;
  struct Inbox {
    std::mutex mutex;
    Header cloud;
    TurnGrid::ConstSharedPtr turn;
    Cmd cmd;
    int64_t received = 0;
  };
  std::shared_ptr<Inbox> inbox_;
  Path guide_;
  std::string route_;
  double max_speed_{};
  double offset_{};
  std::atomic<double> limit_{0.0};
  double tolerance_{};
  static void require(bool ok, const char *reason) {
    if (!ok)
      throw nav2_core::NoValidControl(reason);
  }

public:
  void configure(const nav2::LifecycleNode::WeakPtr &parent, std::string name,
                 nav2::TransformBuffer::SharedPtr tf, std::shared_ptr<Map> map) override {
    auto node = parent.lock();
    map_ = map;
    tf_ = tf;
    clock_ = node->get_clock();
    max_speed_ = nav2::declare_or_get_parameter<double>(node, name + ".max_speed");
    require(std::isfinite(max_speed_) && max_speed_ > 0, "SCAN: invalid tracker speed");
    limit_ = max_speed_;
    offset_ = nav2::declare_or_get_parameter<double>(node, name + ".cylinder_offset");
    tolerance_ = map_->get_parameter("transform_tolerance").as_double();
    rotation_.configure(parent, name + ".goal_rotation", tf, map);
    auto box = inbox_ = std::make_shared<Inbox>();
    path_ = node->create_publisher<Path>("/as2_scan/initial_path", rclcpp::QoS(1));
    turn_ = node->create_subscription<TurnGrid>(
        "/as2_scan/turn_grid", [box](TurnGrid::ConstSharedPtr msg) {
          std::lock_guard<std::mutex> lock(box->mutex);
          box->turn = msg;
        }, rclcpp::QoS(1));
    output_ = node->create_subscription<Cmd>(
        "/as2_scan/tracking",
        [box, clock = clock_](Cmd::ConstSharedPtr msg) {
          std::lock_guard<std::mutex> lock(box->mutex);
          box->cmd = *msg;
          box->received = clock->now().nanoseconds();
        },
        rclcpp::QoS(1));
    fused_ = node->create_subscription<Header>(
        "/as2_scan/fused",
        [box](Header::ConstSharedPtr msg) {
          std::lock_guard<std::mutex> lock(box->mutex);
          box->cloud = *msg;
        },
        rclcpp::QoS(1));
  }
  void cleanup() override {
    reset();
    rotation_.cleanup();
    output_.reset();
    fused_.reset();
    turn_.reset();
    path_.reset();
    inbox_.reset();
    map_.reset();
    tf_.reset();
  }
  void activate() override {
    reset();
    rotation_.activate();
    path_->on_activate();
  }
  void deactivate() override {
    rotation_.deactivate();
    path_->on_deactivate();
    reset();
  }
  void reset() override {
    rotation_.reset();
    guide_ = Path{};
    route_.clear();
  }
  void newPathReceived(const Path &p) override {
    guide_ = p;
    route_.clear();
  }
  void setSpeedLimit(const double &value, const bool &percentage) override {
    limit_ = value == 0 ? max_speed_ :
        std::clamp(percentage ? max_speed_ * value / 100. : value, 0., max_speed_);
  }
  Cmd computeVelocityCommands(const Pose &pose, const geometry_msgs::msg::Twist &speed,
                              nav2_core::GoalChecker *checker, const Path &local,
                              const Pose &goal) override {
    Cmd result;
    auto now = clock_->now();
    result.header.frame_id = map_->getBaseFrameID();
    result.header.stamp = now;
    require(!guide_.poses.empty() && pose.header.frame_id == "odom", "SCAN: missing route or odom");
    Cmd command;
    Header cloud;
    TurnGrid::ConstSharedPtr turn;
    int64_t rx;
    {
      std::lock_guard<std::mutex> lock(inbox_->mutex);
      command = inbox_->cmd;
      cloud = inbox_->cloud;
      turn = inbox_->turn;
      rx = inbox_->received;
    }
    auto fresh = [&](int64_t ns) {
      auto dt = (now.nanoseconds() - ns) * 1e-9;
      return ns > 0 && dt >= 0 && dt <= tolerance_;
    };
    const auto fused_ns = rclcpp::Time(cloud.stamp).nanoseconds();
    if (!fresh(fused_ns)) {
      require(fused_ns > 0, "SCAN: waiting for first fused lidar stamp");
      const double age = (now.nanoseconds() - fused_ns) * 1e-9;
      throw nav2_core::NoValidControl(
          std::string(age < 0 ? "SCAN: future fused lidar" : "SCAN: stale fused lidar") +
          " age=" + std::to_string(age) + "s tolerance=" + std::to_string(tolerance_) + "s");
    }
    require(path_->get_subscription_count() > 0 && output_->get_publisher_count() == 1 &&
                fused_->get_publisher_count() == 1,
            "SCAN: missing or ambiguous endpoint");
    double a = 0, x = 0, y = 0;
    if (guide_.header.frame_id != "odom") {
      try {
        auto t = tf_->lookupTransform("odom", guide_.header.frame_id, tf2::TimePointZero);
        require(fresh(rclcpp::Time(t.header.stamp).nanoseconds()), "SCAN: stale map transform");
        a = angle(t.transform.rotation);
        x = t.transform.translation.x;
        y = t.transform.translation.y;
      } catch (const tf2::TransformException &) {
        throw nav2_core::ControllerTFError("SCAN map to odom unavailable");
      }
    }
    // controller_server supplies the full goal in the local costmap frame.
    // A zero twist alone can also mean an emergency stop or missing spline.
    const bool finished = !route_.empty() && command.header.frame_id == route_ + "/finished";
    if (!route_.empty()) {
      if (!finished && command.header.frame_id != route_)
        return result;
      require(fresh(rx) && fresh(rclcpp::Time(command.header.stamp).nanoseconds()),
              "SCAN: stale tracker or odometry");
    }
    // Already at the station on a new goal: no nonzero spline is needed.
    if (route_.empty() || finished) {
      require(checker && goal.header.frame_id == pose.header.frame_id, "SCAN: invalid goal frame");
      if (checker->isGoalXYReached(pose.pose, goal.pose, speed, local)) {
        if (!checker->isGoalReached(pose.pose, goal.pose, speed, local)) {
          require(turn && turn_->get_publisher_count() == 1 && turn->header.frame_id == "odom" &&
                  fresh(rclcpp::Time(turn->header.stamp).nanoseconds()),
                  "SCAN: missing, ambiguous or stale turn grid");
          rotation_.rotate(pose, goal, speed, *turn, offset_, result);
        }
        return result;
      }
    }
    if (route_.empty()) {
      Path ref;
      ref.header.frame_id = "odom";
      ref.header.stamp = now;
      for (auto &v : guide_.poses) {
        auto &p = v.pose.position;
        Pose q;
        q.header = ref.header;
        q.pose.position.x = x + cos(a) * p.x - sin(a) * p.y;
        q.pose.position.y = y + sin(a) * p.x + cos(a) * p.y;
        const double yaw = a + angle(v.pose.orientation);
        q.pose.orientation.z = std::sin(yaw / 2);
        q.pose.orientation.w = std::cos(yaw / 2);
        auto &last = ref.poses.empty() ? pose.pose.position : ref.poses.back().pose.position;
        if (std::hypot(q.pose.position.x - last.x, q.pose.position.y - last.y) > 1e-6)
          ref.poses.push_back(q);
      }
      require(!ref.poses.empty(), "SCAN: no segment");
      ref.poses.back().pose.orientation = goal.pose.orientation;
      route_ = "scan_route_" + std::to_string(now.nanoseconds());
      path_->publish(ref);
      return result;
    }
    if (finished)
      return result;
    auto &v = command.twist;
    require(std::isfinite(v.linear.x) && std::isfinite(v.linear.y) && std::isfinite(v.angular.z),
            "SCAN: invalid command");
    double scale = std::min(1., limit_.load() / std::max(1e-9, std::hypot(v.linear.x, v.linear.y)));
    v.linear.x *= scale;
    v.linear.y *= scale;
    result.twist = v;
    return result;
  }
};
} // namespace as2
PLUGINLIB_EXPORT_CLASS(as2::ScanController, nav2_core::Controller)
