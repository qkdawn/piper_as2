#pragma once
#include <Eigen/Core>
#include <algorithm>
#include <cmath>
#include <limits>
#include <vector>

namespace scan_pose {
inline constexpr double sample_period = 0.01; // SCAN trajectory collision sampling period
// Experimental guide for non-self-intersecting paths. Projection lets the
// optimizer query the same heading at a position before time allocation.
struct Guide {
  struct Pose { Eigen::Vector2d xy; double yaw; };
  std::vector<Pose> poses;

  void append(const Eigen::Vector3d &p, double yaw) {
    if (!poses.empty()) {
      const double last = poses.back().yaw;
      yaw = last + std::remainder(yaw - last, 2 * M_PI);
    }
    poses.push_back({p.head<2>(), yaw});
  }

  double at(const Eigen::Vector3d &p, double tangent) const {
    double best = std::numeric_limits<double>::infinity();
    double yaw = tangent;
    for (size_t i = 1; i < poses.size(); ++i) {
      const auto &a = poses[i - 1], &b = poses[i];
      const Eigen::Vector2d edge = b.xy - a.xy;
      if (edge.squaredNorm() == 0) continue;
      const Eigen::Vector2d v = p.head<2>() - a.xy;
      double u = std::clamp(v.dot(edge) / edge.squaredNorm(), 0., 1.);
      double d = (v - u * edge).squaredNorm();
      if (d < best) {
        best = d;
        yaw = a.yaw + u * (b.yaw - a.yaw);
      }
    }
    return yaw;
  }
};

// yaw_pts are unwrapped heading samples, including both local spline ends.
// Keep a snapshot for the active trajectory even while accepting a new route.
struct Schedule {
  std::vector<double> samples;
  double dt = 0;

  double rate(double t) const {
    if (samples.size() < 2 || dt <= 0 || t >= (samples.size()-1)*dt) return 0;
    const size_t i = std::min(size_t(t / dt), samples.size()-2);
    return (samples[i+1] - samples[i]) / dt;
  }

  double at(double t, double tangent) const {
    if (samples.empty() || dt <= 0) return tangent;
    double k = std::clamp(t / dt, 0., double(samples.size() - 1));
    size_t i = size_t(k);
    if (i + 1 == samples.size()) return samples.back();
    return samples[i] + (k - i) * (samples[i + 1] - samples[i]);
  }
};
}
