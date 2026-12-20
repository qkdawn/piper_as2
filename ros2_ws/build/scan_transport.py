"""Bind SCAN's ROS 2 inputs and outputs to a specific Nav2 route, without changing tracking."""
from pathlib import Path


def edit(name, *changes):
    p = Path('src/planner') / name
    text = p.read_text()
    for old, new, count in changes:
        if text.count(old) != count:
            raise ValueError(f'Unexpected SCAN source in {p}: {old}')
        text = text.replace(old, new)
    p.write_text(text)


edit('plan_env/include/plan_env/grid_map.h',
     ('  inline double getResolution();', '''  inline double getResolution();
  builtin_interfaces::msg::Time pending_cloud_, fused_cloud_;''', 1))
edit('plan_env/src/grid_map.cpp',
     ('  md_.use_cloud_update_ = true;', '''  pending_cloud_ = img->header.stamp;
  md_.use_cloud_update_ = true;''', 1),
     ('  raycastProcess();', '''  raycastProcess();
  if (md_.use_cloud_update_) fused_cloud_ = pending_cloud_;''', 1))
edit('plan_manage/include/plan_manage/scan_replan_fsm.h',
     ('  private:', '''  private:
    rclcpp::Publisher<nav_msgs::msg::Path>::SharedPtr trace_pub_;
    int64_t route_id_{0};
    rclcpp::Publisher<std_msgs::msg::Header>::SharedPtr fused_pub_;''', 1))
edit('plan_manage/src/scan_replan_fsm.cpp',
     ('    bspline_pub_ =', '''    trace_pub_ = node_->create_publisher<nav_msgs::msg::Path>("spline", 1);
    fused_pub_ = node_->create_publisher<std_msgs::msg::Header>("fused", 1);
    bspline_pub_ =''', 1),
     ('    bool success = planGlobalTrajByWaypoints(waypoints);',
      '''    bool success = planGlobalTrajByWaypoints(waypoints);
    route_id_ = success ? rclcpp::Time(msg->header.stamp).nanoseconds() : 0;''', 1),
     ('      visualization_->displayOptimalTraj(info->position_traj_, 0);', '''
      // Marker fields differ between Foxy and Lyrical. Use the same samples in a Path.
      nav_msgs::msg::Path trace;
      trace.header.frame_id = "odom";
      trace.header.stamp = node_->now();
      const double duration = info->position_traj_.getTimeSum();
      const int count = std::max(1, static_cast<int>(std::ceil(duration / 0.1)));
      for (int i=0; i<=count; ++i) {
        auto pt = info->position_traj_.evaluateDeBoorT(duration * i / count);
        geometry_msgs::msg::PoseStamped p;
        p.header = trace.header;
        p.pose.position.x = pt(0);
        p.pose.position.y = pt(1);
        p.pose.position.z = pt(2);
        p.pose.orientation.w = 1.;
        trace.poses.push_back(p);
      }
      trace_pub_->publish(trace);
      visualization_->displayOptimalTraj(info->position_traj_, 0);''', 1),
     ('bspline.traj_id = info->traj_id_;', 'bspline.traj_id = route_id_;', 2),
     ('    auto map = planner_manager_->grid_map_;\n\n    if (exec_state_ == WAIT_TARGET',
      '''    auto map = planner_manager_->grid_map_;
    std_msgs::msg::Header ack;
    ack.frame_id = "odom";
    ack.stamp = map->fused_cloud_;
    fused_pub_->publish(ack);

    if (exec_state_ == WAIT_TARGET''', 1))
edit('plan_manage/src/closed_loop_controller.cpp',
     ('#include <geometry_msgs/msg/twist.hpp>', '''#include <geometry_msgs/msg/twist.hpp>
#include <geometry_msgs/msg/twist_stamped.hpp>''', 1),
     ('create_publisher<geometry_msgs::msg::Twist>("cmd_vel", 20)',
      'create_publisher<geometry_msgs::msg::TwistStamped>("tracking", 1)', 1),
     ('    odom_yaw_ =', '    source_stamp_ = msg->header.stamp;\n    odom_yaw_ =', 1),
     ('cmd_vel_pub_->publish(cmd);', 'output(cmd);', 1),
     ('cmd_vel_pub_->publish(command);', 'output(command);', 1),
     ('rclcpp::Publisher<geometry_msgs::msg::Twist>::SharedPtr cmd_vel_pub_;',
      '''void output(const geometry_msgs::msg::Twist &cmd) {
    geometry_msgs::msg::TwistStamped reply;
    reply.header.stamp = source_stamp_;
    reply.header.frame_id = "scan_route_" + std::to_string(traj_id_);
    reply.twist = cmd;
    cmd_vel_pub_->publish(reply);
  }
  builtin_interfaces::msg::Time source_stamp_;
  rclcpp::Publisher<geometry_msgs::msg::TwistStamped>::SharedPtr cmd_vel_pub_;''', 1))

# Foxy uses a single executor for perception, trajectory checks and planning.
# An overrun must leave a turn for queued sensor subscriptions before retry.
edit('plan_manage/src/scan_replan_fsm.cpp',
     ('std::bind(&SCANReplanFSM::execFSMCallback, this)', '''[this]() {
      execFSMCallback();
      if (exec_timer_->is_ready()) exec_timer_->reset();
    }''', 1),
     ('std::bind(&SCANReplanFSM::checkCollisionCallback, this)', '''[this]() {
      checkCollisionCallback();
      if (safety_timer_->is_ready()) safety_timer_->reset();
    }''', 1))

# A failed A* search can erase every segment. Retrying L-BFGS with no
# new direction repeats the same search inside a single executor callback.
edit('bspline_opt/src/bspline_optimizer.cpp',
     ('      /*** Assign parameters to each segment ***/', '''      bool added_direction = false;
      /*** Assign parameters to each segment ***/''', 1),
     ('        //step 3\n        if (got_intersection_id >= 0)\n        {', '''        //step 3
        if (got_intersection_id >= 0)
        {
          added_direction = true;''', 1),
     ('      force_stop_type_ = STOP_FOR_REBOUND;', '''      if (!added_direction) {
        force_stop_type_ = STOP_FOR_ERROR;
        return false;
      }
      force_stop_type_ = STOP_FOR_REBOUND;''', 1))
