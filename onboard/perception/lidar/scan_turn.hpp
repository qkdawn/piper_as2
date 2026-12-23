#pragma once
#include <algorithm>
#include <cmath>
#include <vector>

namespace as2 {
// The SCAN map has already inflated each occupied voxel for cylinder radius
// and height. Check both center arcs at grid crossings and inside each interval.
template<class Grid>
bool turnClear(const Grid &grid, double x, double y, double yaw, double delta, double offset) {
  const auto &info = grid.info;
  const double cell = info.resolution;
  const double cx = (x - info.origin.position.x) / cell;
  const double cy = (y - info.origin.position.y) / cell;
  const double radius = offset / cell;
  if (!(cell > 0 && std::isfinite(cell) && radius >= 0 && radius < std::max(info.width, info.height)
        && cx >= 0 && cx < info.width && cy >= 0 && cy < info.height
        && std::isfinite(yaw) && std::isfinite(delta)) ||
      grid.data.size() != size_t(info.width) * info.height)
    return false;
  const double pi = std::acos(-1.);
  for (double start : {yaw, yaw + pi}) {
    const double lo = start + std::min(0., delta), hi = start + std::max(0., delta);
    std::vector<double> cuts{lo, hi};
    auto crossing = [&](double angle) {
      angle = lo + std::remainder(angle - lo, 2*pi);
      if (angle > lo && angle < hi) cuts.push_back(angle);
    };
    // cos(theta - pi/2) = sin(theta), so the same equation covers both axes.
    auto boundaries = [&](double center, double phase) {
      for (double line = std::ceil(center - radius); line <= center + radius; ++line) {
        const double a = std::acos(std::clamp((line - center) / radius, -1., 1.));
        crossing(phase + a);
        crossing(phase - a);
      }
    };
    if (radius > 0) {
      boundaries(cx, 0.);
      boundaries(cy, pi/2);
    }
    std::sort(cuts.begin(), cuts.end());
    auto clear = [&](double angle) {
      const double i = std::floor(cx + radius * std::cos(angle));
      const double j = std::floor(cy + radius * std::sin(angle));
      return i >= 0 && i < info.width && j >= 0 && j < info.height &&
             grid.data[size_t(j) * info.width + size_t(i)] == 0;
    };
    double prev = lo;
    for (double angle : cuts) {
      if (!clear(angle) || !clear((angle + prev) / 2)) return false;
      prev = angle;
    }
  }
  return true;
}
} // namespace as2
