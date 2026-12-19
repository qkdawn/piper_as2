export const maxGoals = 16
export const maxLoops = 8
export const actions = {arrive:'仅到达', wait:'停留 5 秒', snapshot:'地图快照'}

// Editor headings are degrees. Nav2 headings are radians or null for free arrival.
export function waypoint([x,y,heading]){
  const yaw=heading===null||heading===''?null:Number(heading)
  if(!Number.isFinite(x)||!Number.isFinite(y)||(yaw!==null&&!Number.isFinite(yaw)))
    throw Error('请输入有效坐标和朝向')
  return [x,y,yaw===null?null:yaw*Math.PI/180]
}
