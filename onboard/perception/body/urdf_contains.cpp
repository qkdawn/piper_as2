// Adapter for leggedrobotics/robot_self_filter 4c3badd. No ROS graph or TF publisher.
#include <cstddef>
#include <cstdint>
#include "robot_self_filter/bodies.h"

using namespace robot_self_filter;

extern "C" int as2_contains(const double* xyz, size_t count, const double* rows,
                            size_t shapes_count, uint8_t* mask) {
  for (size_t i = 0; i < shapes_count; ++i) {
    // kind, three dimensions, padding, row-major 3x4 link-from-shape transform
    const double* row = rows + i * 17;
    const double* t = row + 5;
    const double pad = row[4];
    const tf2::Transform pose(tf2::Matrix3x3(t[0], t[1], t[2], t[4], t[5], t[6],
                                           t[8], t[9], t[10]),
                              tf2::Vector3(t[3], t[7], t[11]));
    auto mark = [&](bodies::Body& body) {
      body.setPose(pose);
      for (size_t j = 0; j < count; ++j) {
        if (mask[j]) continue;
        const double* p = xyz + 3 * j;
        mask[j] = body.containsPoint(tf2::Vector3(p[0], p[1], p[2]));
      }
    };
    if (row[0] == 1) {
      shapes::Sphere shape(row[1]);
      bodies::Sphere body(&shape);
      body.setPadding(pad);
      mark(body);
    } else if (row[0] == 2) {
      shapes::Cylinder shape(row[1], row[2]);
      bodies::Cylinder body(&shape);
      body.setPadding(pad, pad);
      mark(body);
    } else if (row[0] == 3) {
      shapes::Box shape(row[1], row[2], row[3]);
      bodies::Box body(&shape);
      body.setPadding(pad, pad, pad);
      mark(body);
    } else {
      return -1;
    }
  }
  return 0;
}
