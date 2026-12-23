#pragma once

#include <plan_manage/planner_manager.h>
#include <map>
#include <queue>
#include <tuple>

namespace scan_pose {
using XY = Eigen::Vector2d;
using Pose = Guide::Pose;
using scan_planner::UniformBspline;

inline double turn(double a, double b) { return std::remainder(b - a, 2 * M_PI); }

// Flat-ground experiment. Project the same vertical source indices as SCAN's
// inflation, but retain the full area of each occupied voxel at wall corners.
class Slice {
  GridMap &map;
  double z, radius, offset;
  int left, bottom, width;
  std::vector<std::vector<int>> rows;

  bool clearDisk(const XY &p, double r) const {
    const double x = p.x()/cell, y = p.y()/cell, d = r/cell;
    if (x-d <= left || x+d >= left+width || y-d <= bottom ||
        y+d >= bottom+int(rows.size())) return false;
    for (int j = int(std::floor(y-d)); j <= int(std::floor(y+d)); ++j) {
      const auto &row = rows[j-bottom];
      if (row.empty()) continue;
      const double dy = std::max(0., std::abs(j+.5-y)-.5);
      const double extent = std::sqrt(std::max(0., d*d-dy*dy));
      auto it = std::lower_bound(row.begin(), row.end(), x-extent-1);
      if (it != row.end() && *it <= x+extent) return false;
    }
    return true;
  }

public:
  const double cell;
  Slice(GridMap &m, double height, double radius, double offset, double up, double down)
    : map(m), z(height), radius(radius), offset(offset), cell(m.getResolution()) {
    Eigen::Vector3d origin, size;
    m.getRegion(origin, size);
    left = std::lround(origin.x()/cell);
    bottom = std::lround(origin.y()/cell);
    width = std::lround(size.x()/cell);
    rows.resize(std::lround(size.y()/cell));
    const int k = int(std::floor(z/cell));
    for (int j=0; j<int(rows.size()); ++j)
      for (int i=left; i<left+width; ++i)
        for (int h=k-int(std::ceil(up/cell)); h<=k+int(std::ceil(down/cell)); ++h)
          if (m.getOccupancy(Eigen::Vector3i(i,j+bottom,h)) == 1) {
            rows[j].push_back(i);
            break;
          }
  }

  bool clear(const Pose &p, double extra=0) const {
    const XY axis = offset * XY(std::cos(p.yaw), std::sin(p.yaw));
    return !map.getInflateOccupancy({p.xy.x(),p.xy.y(),z},p.yaw)
        && clearDisk(p.xy+axis, radius+extra) && clearDisk(p.xy-axis, radius+extra);
  }

  // Between two samples, either disk centre moves at most translation
  // plus the corresponding arc. Cover each interval from its midpoint.
  bool swept(const Pose &a, const Pose &b) const {
    const double angle = turn(a.yaw,b.yaw);
    const double bound = (b.xy-a.xy).norm() + offset*std::abs(angle);
    const int n = std::max(1,int(std::ceil(bound/cell)));
    for (int i=0; i<n; ++i) {
      const double u = (i+.5)/n;
      if (!clear({a.xy+u*(b.xy-a.xy),a.yaw+u*angle}, bound/(2*n))) return false;
    }
    return clear(b);
  }
};

struct Limits {
  double vx, vy, omega, accel;
  // Peak component along a body axis during simultaneous yaw and translation.
  double translation(const Pose &a, const Pose &b) const {
    const XY v = b.xy-a.xy;
    const double mid = a.yaw + turn(a.yaw,b.yaw)/2;
    const double half = std::abs(turn(a.yaw,b.yaw))/2;
    auto peak = [&](double axis) {
      const double diff = std::abs(std::remainder(std::atan2(v.y(),v.x())-axis,M_PI));
      return v.norm()*std::cos(std::max(0.,diff-half));
    };
    return std::max(peak(mid)/vx,peak(mid+M_PI/2)/vy);
  }

  double interval(const Pose &a, const Pose &b) const {
    return std::max({.75*translation(a,b), .75*std::abs(turn(a.yaw,b.yaw))/omega,
                     std::sqrt((b.xy-a.xy).norm()/accel)});
  }
};

// A* on a start-anchored position grid with periodic heading. A terminal
// connector preserves the exact requested XY even off lattice. Yaw is a
// preference, never an instruction to replace an occupied goal position.
inline std::vector<Pose> search(const Slice &map, Pose start, Pose goal,
                                const Limits &lim, double offset, int &expanded) {
  const double r = map.cell;
  // At most one voxel of probe motion per heading bin, including quarter turns.
  const int bins = 4*std::max(1,int(std::ceil(M_PI_2*offset/r)));
  const double step = 2*M_PI/bins;
  const int gx = std::lround((goal.xy.x()-start.xy.x())/r);
  const int gy = std::lround((goal.xy.y()-start.xy.y())/r);
  if (!map.clear(start)) return {};
  std::vector<double> arrivals;
  for (int k=0; k<bins; ++k) {
    double yaw = start.yaw+k*step;
    if (map.clear({goal.xy,yaw})) arrivals.push_back(yaw);
  }
  if (map.clear(goal)) arrivals.push_back(goal.yaw);
  if (arrivals.empty()) return {};

  struct Node { int x,y,k; double g; int parent; };
  std::vector<Node> nodes;
  std::map<std::tuple<int,int,int>,int> best;
  using Entry = std::pair<double,int>;
  std::priority_queue<Entry,std::vector<Entry>,std::greater<Entry>> open;
  auto pose = [&](const Node &n) -> Pose {
    return {start.xy+r*XY(n.x,n.y),start.yaw+n.k*step};
  };
  auto cost = [&](const Pose &a, const Pose &b) {
    return std::max(lim.translation(a,b),std::abs(turn(a.yaw,b.yaw))/lim.omega);
  };
  auto enqueue = [&](Node n) {
    auto key = std::make_tuple(n.x,n.y,n.k);
    auto it = best.find(key);
    if (it != best.end() && nodes[it->second].g <= n.g) return;
    const Pose p = pose(n);
    if (n.parent >= 0 && !map.swept(pose(nodes[n.parent]),p)) return;
    // Lower bound over feasible terminal orientations. Translation and
    // rotation may overlap, but the terminal preference is always charged.
    const double travel = (goal.xy-p.xy).norm()/std::hypot(lim.vx,lim.vy);
    double h = std::numeric_limits<double>::infinity();
    for (double yaw : arrivals)
      h = std::min(h, std::max(travel,std::abs(turn(p.yaw,yaw))/lim.omega)
                   + std::abs(turn(yaw,goal.yaw))/lim.omega);
    best[key] = int(nodes.size());
    open.emplace(n.g+h,int(nodes.size()));
    nodes.push_back(n);
  };

  enqueue({0,0,0,0.,-1});
  double solution = std::numeric_limits<double>::infinity();
  int last = -1;
  while (!open.empty()) {
    const auto [f,id] = open.top();
    open.pop();
    if (f >= solution) break;
    const Node cur = nodes[id];
    if (best.at({cur.x,cur.y,cur.k}) != id) continue;
    ++expanded;
    const Pose p = pose(cur);
    if (cur.x == gx && cur.y == gy) {
      for (double yaw : arrivals) {
        Pose candidate{goal.xy,yaw};
        const double score = cur.g + cost(p,candidate) + std::abs(turn(yaw,goal.yaw))/lim.omega;
        if (score < solution && map.swept(p,candidate)) {
          solution = score;
          last = id;
        }
      }
    }
    for (int dx=-1; dx<=1; ++dx)
      for (int dy=-1; dy<=1; ++dy)
        for (int dk=-1; dk<=1; ++dk) {
          if (!dx && !dy && !dk) continue;
          Node n{cur.x+dx,cur.y+dy,(cur.k+dk+bins)%bins,cur.g,id};
          n.g += cost(p,pose(n));
          enqueue(n);
        }
  }
  if (last < 0) return {};
  std::vector<Pose> chain{goal};
  for (int i=last; i>=0; i=nodes[i].parent) chain.push_back(pose(nodes[i]));
  // Re-evaluate shortcuts in units of *executed* cubic time. Include all
  // feasible arrival headings: adding a final in-place turn to a faster
  // lattice route can cost more than ending the translation at another yaw.
  std::vector<double> time(chain.size(),std::numeric_limits<double>::infinity());
  std::vector<size_t> next(chain.size());
  std::vector<double> terminal(chain.size());
  for (size_t i=1; i<chain.size(); ++i) {
    for (double yaw : arrivals) {
      const Pose target{goal.xy,yaw};
      const double t = 3*lim.interval(chain[i],target) + std::abs(turn(yaw,goal.yaw))/lim.omega;
      if (t < time[i] && map.swept(chain[i],target)) {
        time[i] = t;
        terminal[i] = yaw;
      }
    }
    for (size_t j=1; j<i; ++j) {
      const double t = time[j] + 3*lim.interval(chain[i],chain[j]);
      if (t < time[i] && map.swept(chain[i],chain[j])) {
        time[i] = t;
        next[i] = j;
      }
    }
  }
  if (!std::isfinite(time.back())) return {};
  std::vector<Pose> path{start};
  for (size_t i=chain.size()-1; i>0; i=next[i]) {
    Pose p = next[i] ? chain[next[i]] : Pose{goal.xy,terminal[i]};
    p.yaw = path.back().yaw + turn(path.back().yaw,p.yaw);
    if (p.yaw != path.back().yaw || p.xy != path.back().xy) path.push_back(p);
  }
  return path;
}

// Each primitive interpolates translation and unwrapped yaw with the same
// cubic basis. Triple control points give zero velocity and acceleration at
// joins. Three equal knot intervals h give peak slope .75/h and accel 1/h².
inline bool spline(const std::vector<Pose> &path, double z, const Limits &lim,
                   UniformBspline &position, Schedule &heading) {
  if (path.size()<2) return false;
  Eigen::MatrixXd xyz(3,3*path.size()), yaw(3,3*path.size());
  Eigen::VectorXd knots(xyz.cols()+4);
  knots[3] = 0;
  for (size_t i=0; i<path.size(); ++i) {
    const Pose &p = path[i];
    xyz.middleCols(3*i,3).colwise() = Eigen::Vector3d(p.xy.x(),p.xy.y(),z);
    yaw.middleCols(3*i,3).setConstant(p.yaw);
    if (!i) continue;
    const Pose &a = path[i-1];
    const double h = lim.interval(a,p);
    if (!(h>0)) return false;
    for (int j=1; j<=3; ++j) knots[3*i+j] = knots[3*i] + j*h;
  }
  const int end = xyz.cols();
  for (int j=1; j<=3; ++j) {
    knots[3-j] = -j*knots[4];
    knots[end+j] = knots[end] + j*(knots[end]-knots[end-1]);
  }
  position = UniformBspline(xyz,3,knots[4]);
  position.setKnot(knots);
  UniformBspline angles(yaw,3,knots[4]);
  angles.setKnot(knots);
  const int n = std::max(1,int(std::ceil(knots[end]/sample_period)));
  heading.dt = knots[end]/n;
  for (int i=0; i<=n; ++i)
    heading.samples.push_back(angles.evaluateDeBoorT(i*heading.dt).x());
  return true;
}
} // namespace scan_pose
