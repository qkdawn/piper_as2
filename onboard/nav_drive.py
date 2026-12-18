"""AS2 native sport-request transport for user-started Nav2 tasks.

Uses installed unitree_api/Request, same sport1008/1003 wire API as the existing
AS2 SDK. Startup creates publishers/subscribers only, never a motor request.
The final /cmd_vel source must be Nav2 Collision Monitor, not raw controller output.
"""
import json
import math
import time


class DriveGate:
    def __init__(self, send):
        self.send = send
        self.task = None

    def control(self, command):
        op, task = command.get('op'), command.get('taskid')
        if not isinstance(task,str) or not task:
            raise ValueError('Task identity is required')
        if op == 'enable':
            if self.task is not None and self.task != task:
                raise ValueError('Another task owns the drive')
            self.task = task
        elif op in ('pause','stop'):
            if self.task == task:
                self.task = None
                self.send(1003,{},1,False)
        else:
            raise ValueError('Unsupported drive operation')

    def velocity(self, x,y,yaw):
        if self.task is None:return
        if not all(math.isfinite(v) for v in (x,y,yaw)):
            raise ValueError('Invalid velocity')
        self.send(1008,{'x':float(x),'y':float(y),'z':float(yaw)},0,True)


def request(message_type, api, values, priority, noreply):
    msg = message_type()
    msg.header.identity.id = time.monotonic_ns()
    msg.header.identity.api_id = api
    msg.header.policy.priority = priority
    msg.header.policy.noreply = noreply
    msg.parameter = json.dumps(values,allow_nan=False,separators=(',',':'))
    return msg


def serve():
    import rclpy
    from geometry_msgs.msg import TwistStamped
    from std_msgs.msg import String
    from unitree_api.msg import Request,Response
    rclpy.init()
    node = rclpy.create_node('as2_nav_drive')
    output = node.create_publisher(Request,'/api/sport/request',1)
    status = node.create_publisher(String,'/as2_nav/drive_state',1)
    last_error = ['']
    gate = DriveGate(lambda api,p,priority,noreply:output.publish(request(Request,api,p,priority,noreply)))
    def report():
        status.publish(String(data=json.dumps({'taskid':gate.task,'enabled':gate.task is not None,'error':last_error[0]})))
    def command(msg):
        try:
            body=json.loads(msg.data)
            gate.control(body)
            last_error[0]=''
        except (ValueError,TypeError,AttributeError) as exc:
            last_error[0]=str(exc)
        report()
    def velocity(msg):
        try:gate.velocity(msg.twist.linear.x,msg.twist.linear.y,msg.twist.angular.z)
        except ValueError as exc:last_error[0]=str(exc);report()
    def response(msg):
        if msg.header.identity.api_id == 1003:
            last_error[0]='' if msg.header.status.code == 0 else 'StopMove response '+str(msg.header.status.code)
            report()
    subs=[node.create_subscription(String,'/as2_nav/task_control',command,1),
          node.create_subscription(TwistStamped,'/cmd_vel',velocity,1),
          node.create_subscription(Response,'/api/sport/response',response,1)]
    timer=node.create_timer(1.,report)
    try:rclpy.spin(node)
    finally:node.destroy_node();rclpy.shutdown()


if __name__=='__main__':serve()
