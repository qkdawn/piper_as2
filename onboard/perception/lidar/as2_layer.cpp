// Native Nav2 adapter for the current, self-filtered Unitree terrain snapshot.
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
  nav2::Subscription<Grid>::SharedPtr sub_;
  double x_{}, y_{}, c_{}, s_{}, tolerance_{};

protected:
  explicit TerrainLayer(bool global) : global_(global) {}

public:
  TerrainLayer() : TerrainLayer(false) {}
  void onInitialize() override {
    auto node = node_.lock();
    if (!node) throw std::runtime_error("Missing costmap node");
    enabled_ = true;
    current_ = false;
    tolerance_ = node->get_parameter("transform_tolerance").as_double();
    sub_ = node->create_subscription<Grid>(
      global_ ? "/as2_nav/blockers" : "/as2_nav/terrain",
      [this](Grid::ConstSharedPtr msg) {
        auto &g = msg->info;
        if (msg->header.frame_id != "base_footprint" || g.width != 128 || g.height != 128 ||
            msg->data.size() != 16384 || !(std::abs(g.resolution - .05) < 1e-6) ||
            g.origin.position.x != -3.2 || g.origin.position.y != -3.2 ||
            g.origin.orientation.w != 1. ||
            std::any_of(msg->data.begin(), msg->data.end(),
                        [](int value){return value < -1 || value > 100;})) return;
        std::lock_guard<std::mutex> lock(mutex_);
        latest_ = std::move(msg);
      }, rclcpp::SensorDataQoS().keep_last(1), callback_group_);
  }

  bool isClearable() override {return true;}
  void reset() override {
    std::lock_guard<std::mutex> lock(mutex_);
    latest_.reset();
    current_ = false;
  }

  void updateBounds(double, double, double, double *lx, double *ly,
                    double *hx, double *hy) override {
    // Include the previous rotated extent so vanished obstacles are recomposed.
    auto expand = [&]() {
      const double r = 3.2 * (std::abs(c_) + std::abs(s_));
      *lx = std::min(*lx, x_-r); *ly = std::min(*ly, y_-r);
      *hx = std::max(*hx, x_+r); *hy = std::max(*hy, y_+r);
    };
    if (active_) expand();
    Grid::ConstSharedPtr msg;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      msg = latest_;
    }
    const auto now = clock_->now();
    current_ = active_ && (now - active_->header.stamp).seconds() <= tolerance_;
    if (!msg) return;
    const double age = (now - msg->header.stamp).seconds();
    if (age < 0 || age > tolerance_) return;
    try {
      auto t = tf_->lookupTransform(layered_costmap_->getGlobalFrameID(),
                                    msg->header.frame_id, rclcpp::Time(msg->header.stamp)).transform;
      auto &q = t.rotation;
      double a = std::atan2(2*(q.w*q.z+q.x*q.y), 1-2*(q.y*q.y+q.z*q.z));
      c_ = std::cos(a); s_ = std::sin(a);
      x_ = t.translation.x; y_ = t.translation.y;
      active_ = msg;
      current_ = true;
      expand();
    } catch (const tf2::TransformException &) {
      // TF can lag the sensor. Retry on the next costmap tick.
    }
  }

  void updateCosts(Costmap2D &master, int i0, int j0, int i1, int j1) override {
    if (!active_) return;
    // Inverse sample free space, keeping unknown and static costs intact.
    for (int j=j0; j<j1; ++j) {
      for (int i=i0; i<i1; ++i) {
        double x, y;
        master.mapToWorld(i, j, x, y);
        x -= x_; y -= y_;
        int u = std::floor(64 + 20*(x*c_ + y*s_));
        int v = std::floor(64 + 20*(y*c_ - x*s_));
        if (u<0 || u>=128 || v<0 || v>=128) continue;
        auto cost = active_->data[v*128+u];
        if (cost == 100) master.setCost(i, j, LETHAL_OBSTACLE);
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
    for (int k=0; k<16384; ++k) {
      if (active_->data[k] != 100) continue;
      double u = (k%128 - 63.5)*.05, v = (k/128 - 63.5)*.05;
      unsigned i, j;
      if (master.worldToMap(x_ + c_*u - s_*v, y_ + s_*u + c_*v, i, j) &&
          int(i)>=i0 && int(i)<i1 && int(j)>=j0 && int(j)<j1)
        master.setCost(i, j, LETHAL_OBSTACLE);
    }
  }
};

class BlockageLayer final : public TerrainLayer {
public:
  BlockageLayer() : TerrainLayer(true) {}
};
}
PLUGINLIB_EXPORT_CLASS(as2::BlockageLayer, nav2_costmap_2d::Layer)
PLUGINLIB_EXPORT_CLASS(as2::TerrainLayer, nav2_costmap_2d::Layer)
