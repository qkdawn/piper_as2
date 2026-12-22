// AS2 rig dimensions in metres. Motor order follows the MJCF, FR FL RR RL.
const {sin,cos,atan2,hypot,acos,sqrt,PI}=Math
const upper=.212, lower=.21344, hip=.1054
const clamp=(x,a,b)=>Math.max(a,Math.min(b,x))
const mix=(a,b,f)=>a+(b-a)*f

// Solve the lateral offset first, then the sagittal two-link chain.
export function solve(x,y,z,side){
  const d=sqrt(Math.max(.008,y*y+z*z-hip*hip))
  const roll=atan2(y,-z)-atan2(side*hip,d)
  const knee=-acos(clamp((x*x+d*d-upper*upper-lower*lower)/(2*upper*lower),-.99,.999))
  return [roll,atan2(-x,d)-atan2(lower*sin(knee),upper+lower*cos(knee)),knee]
}

// Attach a simulation-time sample to each frame, including historical recordings.
// Seeking the same frame must reproduce its original pose.
export function sample(s,previous){
  if(!s?.truth||s.motion)return
  const dt=s.t-previous?.t
  if(dt===0&&previous.motion){
    s.motion=previous.motion
    return
  }
  const last=dt>0&&dt<=1&&previous?.motion?previous:null
  const [x,y,a]=s.truth
  let velocity=s.velocity
  if(!velocity&&last){
    const [u,v,b]=last.truth
    velocity=[((x-u)*cos(a)+(y-v)*sin(a))/dt,((y-v)*cos(a)-(x-u)*sin(a))/dt,atan2(sin(a-b),cos(a-b))/dt]
  }
  const [vx,vy,w]=velocity||[0,0,0]
  const speed=hypot(vx,vy,.27*w)
  const hz=clamp((s.gait==='walk'?1.1:1.5)+speed*1.25,1,2.8)
  const down=+!!s.down
  const body=last?last.motion.down+clamp(down-last.motion.down,-dt*1.8,dt*1.8):down
  s.motion={vx,vy,w,hz,down:body,phase:last?last.motion.phase+dt*hz:0}
}

export function mixPose(from,to,f){
  const delta=to[2]-from[2]
  return [mix(from[0],to[0],f),mix(from[1],to[1],f),from[2]+atan2(sin(delta),cos(delta))*f]
}

export function posture(s,from=s,f=1){
  const m=s.motion,p=from.motion
  const [vx,vy,w,hz,down,phase]=['vx','vy','w','hz','down','phase'].map(k=>mix(p[k],m[k],f))
  const amount=clamp(hypot(vx,vy,.27*w)*5,0,1)*(1-down)
  const height=.311-.171*down+.007*amount*sin(4*PI*phase)
  const joints=[]
  for(let i=0;i<4;i++){
    const side=i%2?1:-1, front=i<2?1:-1
    const cycle=(phase+(front===side?.5:0))%1
    const swing=cycle>=.5,t=swing?2*cycle-1:2*cycle
    // Constant world-relative stance, smooth return during swing.
    const step=(swing?-cos(PI*t):1-2*t)*.25/hz
    const lift=swing?(s.gait==='high'?.102:.064)*amount*sin(PI*t)**2:0
    const dx=(vx-w*side*(.06+hip))*step
    const dy=(vy+w*front*.2119)*step
    const scale=Math.min(1,.12/Math.max(.001,hypot(dx,dy)))*(1-down)
    joints.push(...solve(dx*scale,side*hip+dy*scale,-height+lift,side))
  }
  const truth=mixPose(from.truth,s.truth,f)
  return {joints,truth,height,motion:{vx,vy,w,hz,down,phase}}
}
