// Editor headings are degrees. Onboard headings are radians or null for free arrival.
function waypoint([x,y,heading]){
  const yaw=heading===null||heading===''?null:Number(heading)
  if(!Number.isFinite(x)||!Number.isFinite(y)||(yaw!==null&&!Number.isFinite(yaw)))
    throw Error('请输入有效坐标和朝向')
  return [x,y,yaw===null?null:yaw*Math.PI/180]
}

export function startPatrol(mapId,points,loops,{returnHome,pose}){
  if(!Number.isInteger(loops)||loops<1)throw Error('巡检圈数必须为正整数')
  if(!points.length)throw Error('请在地图上选择巡检点')
  const body={op:'start',mapId,waypoints:points.map(waypoint)}
  if(loops!==1)body.loops=loops
  if(returnHome){
    if(!pose)throw Error('等待机载定位后可设置返航')
    body.returnPose=pose
  }
  return body
}
