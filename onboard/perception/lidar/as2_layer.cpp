// Native Nav2 adapter for the current, self-filtered Unitree terrain snapshot.
#include "as2_volume.hpp"
#include <std_msgs/msg/u_int8_multi_array.hpp>
#include <nav2_mppi_controller/critic_function.hpp>
#include <nav2_mppi_controller/optimal_trajectory_validator.hpp>
#include <algorithm>
#include <cmath>
#include <mutex>
#include <nav2_costmap_2d/layer.hpp>
#include <nav2_costmap_2d/layered_costmap.hpp>
#include <nav_msgs/msg/occupancy_grid.hpp>
#include <pluginlib/class_list_macros.hpp>

namespace as2 {
using Grid = nav_msgs::msg::OccupancyGrid;
using namespace nav2_costmap_2d;

class TerrainLayer : public Layer {
  const bool global_;
  std::mutex mutex_;
  Grid::ConstSharedPtr latest_, active_;
  using Packet = std_msgs::msg::UInt8MultiArray;
  nav2::Subscription<Packet>::SharedPtr volume_sub_;
  std::shared_ptr<Volume> pending_, volume_;
  nav2::Subscription<Grid>::SharedPtr sub_;
  double x_{}, y_{}, c_{}, s_{}, tolerance_{};

protected:
  explicit TerrainLayer(bool global) : global_(global) {}

public:
  TerrainLayer() : TerrainLayer(false) {}
  void onInitialize() override {
    auto node = node_.lock();
    if (!node)
      throw std::runtime_error("Missing costmap node");
    enabled_ = true;
    current_ = false;
    tolerance_ = node->get_parameter("transform_tolerance").as_double();
    if (!global_) {
      volume_sub_ = node->create_subscription<Packet>(
          "/as2_nav/collision_scene",
          [this](Packet::ConstSharedPtr pkt) {
            const auto &b = pkt->data;
            if (b.size() < 16396 || std::memcmp(b.data(), "AS31", 4))
              return;
            int64_t ns;
            std::memcpy(&ns, b.data() + 4, 8);
            if (ns <= 0)
              return;
            auto msg = std::make_shared<Grid>();
            msg->header.stamp = rclcpp::Time(ns);
            msg->header.frame_id = "base_footprint";
            msg->data.resize(16384);
            std::memcpy(msg->data.data(), b.data() + 12, 16384);
            for (auto c : msg->data)
              if (c < -1 || c > 100)
                return;
            try {
              auto volume = std::make_shared<Volume>(b.data() + 16396, b.size() - 16396);
              std::lock_guard<std::mutex> lock(mutex_);
              latest_ = msg;
              pending_ = volume;
            } catch (const std::invalid_argument &) {
              return;
            }
          },
          rclcpp::SensorDataQoS().keep_last(1), callback_group_);
      return;
    }
    sub_ = node->create_subscription<Grid>(
        "/as2_nav/blockers",
        [this](Grid::ConstSharedPtr msg) {
          auto &g = msg->info;
          if (msg->header.frame_id != "base_footprint" || g.width != 128 || g.height != 128 ||
              msg->data.size() != 16384 || !(std::abs(g.resolution - .05) < 1e-6) ||
              g.origin.position.x != -3.2 || g.origin.position.y != -3.2 ||
              g.origin.orientation.w != 1. ||
              std::any_of(msg->data.begin(), msg->data.end(),
                          [](int value) { return value < -1 || value > 100; }))
            return;
          std::lock_guard<std::mutex> lock(mutex_);
          latest_ = std::move(msg);
        },
        rclcpp::SensorDataQoS().keep_last(1), callback_group_);
  }

  std::shared_ptr<const Volume> snapshot() {
    // MPPI and updateBounds both hold the master costmap mutex.
    if (!active_ || !current_)
      return {};
    double age = (clock_->now() - active_->header.stamp).seconds();
    return age >= 0 && age <= tolerance_ ? volume_ : nullptr;
  }
  bool isClearable() override { return true; }
  void reset() override {
    std::lock_guard<std::mutex> lock(mutex_);
    latest_.reset();
    pending_.reset();
    volume_.reset();
    current_ = false;
  }

  void updateBounds(double, double, double, double *lx, double *ly, double *hx,
                    double *hy) override {
    // Include the previous rotated extent so vanished obstacles are recomposed.
    auto expand = [&]() {
      const double r = 3.2 * (std::abs(c_) + std::abs(s_));
      *lx = std::min(*lx, x_ - r);
      *ly = std::min(*ly, y_ - r);
      *hx = std::max(*hx, x_ + r);
      *hy = std::max(*hy, y_ + r);
    };
    if (active_)
      expand();
    Grid::ConstSharedPtr msg;
    std::shared_ptr<Volume> scene;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      msg = latest_;
      scene = pending_;
    }
    const auto now = clock_->now();
    current_ = active_ && (now - active_->header.stamp).seconds() <= tolerance_;
    if (!msg)
      return;
    const double age = (now - msg->header.stamp).seconds();
    if (age < 0 || age > tolerance_)
      return;
    try {
      auto t = tf_->lookupTransform(layered_costmap_->getGlobalFrameID(), msg->header.frame_id,
                                    rclcpp::Time(msg->header.stamp))
                   .transform;
      auto &q = t.rotation;
      double a = std::atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z));
      c_ = std::cos(a);
      s_ = std::sin(a);
      x_ = t.translation.x;
      y_ = t.translation.y;
      if (scene) {
        scene->tx = x_;
        scene->ty = y_;
        scene->cosine = c_;
        scene->sine = s_;
        volume_ = scene;
      }
      active_ = msg;
      current_ = true;
      expand();
    } catch (const tf2::TransformException &) {
      // TF can lag the sensor. Retry on the next costmap tick.
    }
  }

  void updateCosts(Costmap2D &master, int i0, int j0, int i1, int j1) override {
    if (!active_)
      return;
    // Inverse sample free space, keeping unknown and static costs intact.
    for (int j = j0; j < j1; ++j) {
      for (int i = i0; i < i1; ++i) {
        double x, y;
        master.mapToWorld(i, j, x, y);
        x -= x_;
        y -= y_;
        int u = std::floor(64 + 20 * (x * c_ + y * s_));
        int v = std::floor(64 + 20 * (y * c_ - x * s_));
        if (u < 0 || u >= 128 || v < 0 || v >= 128)
          continue;
        auto cost = active_->data[v * 128 + u];
        if (cost == 100)
          master.setCost(i, j, LETHAL_OBSTACLE);
        else if (cost >= 0) {
          // Never open unknown static space. Values 1..99 stay below inscribed.
          const auto old = master.getCost(i, j);
          const auto graded = static_cast<unsigned char>(
              std::lround(cost * (INSCRIBED_INFLATED_OBSTACLE - 1) / 99.));
          if ((old == NO_INFORMATION && !global_) || (old != NO_INFORMATION && graded > old))
            master.setCost(i, j, graded);
        }
      }
    }
    // A rotated 5 cm obstacle can fall between global master cell centers.
    for (int k = 0; k < 16384; ++k) {
      if (active_->data[k] != 100)
        continue;
      double u = (k % 128 - 63.5) * .05, v = (k / 128 - 63.5) * .05;
      unsigned i, j;
      if (master.worldToMap(x_ + c_ * u - s_ * v, y_ + s_ * u + c_ * v, i, j) && int(i) >= i0 &&
          int(i) < i1 && int(j) >= j0 && int(j) < j1)
        master.setCost(i, j, LETHAL_OBSTACLE);
    }
  }
};

class BlockageLayer final : public TerrainLayer {
public:
  BlockageLayer() : TerrainLayer(true) {}
};
} // namespace as2
PLUGINLIB_EXPORT_CLASS(as2::BlockageLayer, nav2_costmap_2d::Layer)
PLUGINLIB_EXPORT_CLASS(as2::TerrainLayer, nav2_costmap_2d::Layer)

namespace as2 {
using namespace mppi;
static std::shared_ptr<const Volume> snapshot(nav2_costmap_2d::Costmap2DROS &map) {
  for (auto &p : *map.getLayeredCostmap()->getPlugins()) {
    auto layer = std::dynamic_pointer_cast<TerrainLayer>(p);
    if (layer)
      return layer->snapshot();
  }
  return {};
}
class VolumeValidator final : public OptimalTrajectoryValidator {
public:
  ValidationResult validateTrajectory(const Eigen::ArrayXXf &path,
                                      const models::ControlSequence &seq,
                                      const geometry_msgs::msg::PoseStamped &pose,
                                      const geometry_msgs::msg::Twist &speed,
                                      const nav_msgs::msg::Path &plan,
                                      const geometry_msgs::msg::Pose &goal) override {
    auto v = snapshot(*costmap_ros_);
    if (!v)
      return ValidationResult::SOFT_RESET;
    for (int i = 0; i < path.rows(); ++i) {
      if (v->hit(path(i, 0), path(i, 1), path(i, 2))) {
        RCLCPP_WARN(node_.lock()->get_logger(), "AS2 URDF collision at sample %d", i);
        return ValidationResult::SOFT_RESET;
      }
    }
    auto result =
        OptimalTrajectoryValidator::validateTrajectory(path, seq, pose, speed, plan, goal);
    if (result != ValidationResult::SUCCESS)
      RCLCPP_WARN(node_.lock()->get_logger(), "AS2 3D clear, Nav2 footprint rejected trajectory");
    return result;
  }
};
} // namespace as2
namespace mppi::critics {
class AS2VolumeCritic final : public CriticFunction {
  float collision_cost_{};

public:
  void initialize() override {
    // This critic follows CostCritic in the AS2 controller configuration.
    collision_cost_ =
        parent_.lock()->get_parameter(parent_name_ + ".CostCritic.collision_cost").as_double();
    if (!std::isfinite(collision_cost_) || collision_cost_ <= 0)
      throw std::invalid_argument("AS2 requires a positive CostCritic collision cost");
  }
  void score(CriticData &data) override {
    auto v = as2::snapshot(*costmap_ros_);
    if (!v) {
      data.fail_flag = true;
      return;
    }
    const auto &t = data.trajectories;
    int valid = 0;
    for (int i = 0; i < t.x.rows(); ++i) {
      int j = 0;
      while (j < t.x.cols() && !v->hit(t.x(i, j), t.y(i, j), t.yaws(i, j)))
        ++j;
      if (j == t.x.cols()) {
        ++valid;
        continue;
      }
      // Reuse the configured collision penalty; keep marker costs finite.
      data.costs(i) += collision_cost_;
      if (size_t(i) < data.trajectories_in_collision.size())
        data.trajectories_in_collision[i] = true;
    }
    if (!valid) {
      RCLCPP_WARN(logger_, "AS2 URDF collision on all %d sampled paths", int(t.x.rows()));
      data.fail_flag = true;
    }
  }
};
} // namespace mppi::critics
PLUGINLIB_EXPORT_CLASS(mppi::critics::AS2VolumeCritic, mppi::critics::CriticFunction)
PLUGINLIB_EXPORT_CLASS(as2::VolumeValidator, mppi::OptimalTrajectoryValidator)
