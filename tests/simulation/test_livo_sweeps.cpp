// Standalone regression for the FAST-LIVO2 adapter. Only Eigen is required.
#include "../../simulation/fastlivo2/sweeps.hpp"
#include <cassert>

int main() {
  SweepBuffer scans;
  const Eigen::Matrix3d identity = Eigen::Matrix3d::Identity();
  const Eigen::Vector3d origin = Eigen::Vector3d::Zero();
  scans.begin(2, 1.);
  scans.begin(3, 2.);
  scans.begin(1, 3.);
  // IMU startup lost the first point. Its tail must not enter scan two.
  assert(scans.update(1, {}, .5, identity, origin).empty());
  assert(scans.update(2, {9,9,9, 2,0,0}, 1.5, identity, origin).empty());

  // Rotate 90 degrees and translate by one metre. The earlier body point
  // (2,0,0) should now be (0,-1,0). The next scan must remain buffered.
  Eigen::Matrix3d turn;
  turn << 0,-1,0, 1,0,0, 0,0,1;
  const Eigen::Vector3d position(1,0,0);
  const auto body = scans.update(3, {0,0,1, 0,2,0, 3,0,0}, 2.5, turn, position);
  assert(body == std::vector<float>({0,-1,0, 0,0,1, 0,2,0}));
  scans.begin(2, 4.);
  scans.begin(2, 5.);
  const auto gap = scans.update(4, {0,1,2, 3,4,5, 6,7,8, 9,10,11}, 5., identity, origin);
  assert(gap == std::vector<float>({1,3,0, 0,1,2, 3,4,5, 6,7,8, 9,10,11}));
}
