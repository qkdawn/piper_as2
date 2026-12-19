import {angle, headings, walkTracker} from './planner.js'

export const maxGoals = 16
export const maxLoops = 8
export const empty = (i=-1)=>({i,a:null,action:'arrive'})
export const actions = {arrive:'仅到达', wait:'停留 5 秒', snapshot:'地图快照'}

export function draftKey(map) {
  if (!map.version) return null
  return 'as2:patrol:'+JSON.stringify([map.version,map.origin,map.resolution,map.width,map.height,
    ...(map.id||map.frame&&map.frame!=='map'?[map.id||'',map.frame||'map']:[])])
}

export function readDraft(raw,map) {
  try {
    const saved = JSON.parse(raw)
    const valid = point => Number.isInteger(point.i) && point.i>=-1 && point.i<map.width*map.height &&
      (point.a===null || Number.isInteger(point.a) && point.a>=0 && point.a<headings)
    if (!saved || saved.key!==draftKey(map) || !saved.key || !valid(saved.start) ||
        !Number.isInteger(saved.pad) || saved.pad<0 || saved.pad>15 || typeof saved.patrol!=='boolean' ||
        saved.loops!=null && !validLoops(saved.loops) || !Array.isArray(saved.goals) || !saved.goals.length || saved.goals.length>maxGoals ||
        !saved.goals.every(p=>valid(p) && Object.hasOwn(actions,p.action))) return null
    return saved
  } catch { return null }
}

const validLoops = loops => Number.isInteger(loops) && loops>=1 && loops<=maxLoops

// Assets are in the map frame. Only this adapter knows the planner's cell and
// heading lattice. An invalid coordinate must never wrap into an adjacent row.
export function gridTarget(map, point) {
  if (!point) return empty()
  const {x,y,yaw,action='arrive'}=point
  if (![x,y].every(Number.isFinite) || !(yaw===null || Number.isFinite(yaw) && Math.abs(yaw)<=180) ||
      !Object.hasOwn(actions,action)) throw Error('巡检点格式或到站动作无效')
  const col=Math.floor((x-map.origin[0])/map.resolution),row=Math.floor((y-map.origin[1])/map.resolution)
  if (col<0 || row<0 || col>=map.width || row>=map.height) throw Error('巡检点超出当前地图范围')
  return {i:col+row*map.width,a:yaw===null?null:(Math.round(yaw/360*headings)+headings)%headings,
    action,...(point.pointId?{pointId:point.pointId}:{})}
}

export function gridPlace(map,{i,a,action,pointId}) {
  if (i<0) return null
  return {x:map.origin[0]+(i%map.width+.5)*map.resolution,
    y:map.origin[1]+(Math.floor(i/map.width)+.5)*map.resolution,
    yaw:a===null?null:(a>headings/2?a-headings:a)*360/headings,action,...(pointId?{pointId}:{})}
}

function pointError(planner,pixels,start,goals,patrol){
  for(const [k,{i,a}] of [start,...goals].entries()){
    const name=!k?'起点':patrol?'第 '+k+' 站':'终点'
    if(i<0)return '请选择'+name
    if(pixels[i]!==254)return name+(pixels[i]===127?'在未知区':'在障碍物上')
    if(!planner.count[i])return name+'在膨胀区'
    if(a!==null&&!planner.fits(i,a))return name+'朝向受阻，请单击自动选朝向'
  }
  if(patrol&&goals.length<2)return '巡检至少需要两站'
}

// Keep the exact arrival heading at the leg boundary, including across loops.
// The map and clearance are fixed during this call, so identical legs may be
// reused, but a takeover must plan from its new start and elapsed stop count.
export function planPatrol(planner,pixels,{start,goals,patrol,loops=1,offset=0}) {
  const error=pointError(planner,pixels,start,goals,patrol)
  if(error)return {path:[],error}
  const total=goals.length*loops
  if(!validLoops(loops)||goals.length>maxGoals||!Number.isInteger(offset)||offset<0||offset>=total)
    return {path:[],error:'巡检圈数或进度无效'}
  const path=[],stops=[],legs=new Map()
  let from=start,length=0
  for (let k=offset;k<total;k++) {
    const index=k%goals.length,goal=goals[index]
    const key=JSON.stringify([from.i,from.a,goal.i,goal.a])
    if(!legs.has(key)){
      const {path,length}=planner.search(from.i,goal.i,from.a,goal.a)
      legs.set(key,{path,length})
    }
    const leg=legs.get(key)
    // Shared endpoints are legitimate at a loop seam or after manual parking.
    const coincident=leg.path.length===1
    if (!leg.path.length || coincident && !(k>0&&index===0 || k===offset&&start?.manual))
      return {path:[],error:'第 '+(index+1)+' 站'+(coincident?'与上一位置重合':'不可达')}
    length+=leg.length
    for (let j=path.length?1:0;j<leg.path.length;j++) path.push(leg.path[j])
    from=path.at(-1)
    stops.push({index:path.length-1,action:goal.action})
  }
  return {path,length,stops}
}

export function patrolTracker(planner,route) {
  const tracker=walkTracker(planner,route.path)
  let completed=0,wait=0,index=0
  const snapshot=()=>({...tracker.snapshot(),completed,wait,done:completed===route.stops.length&&!wait})
  function tick(dt) {
    if (wait>0) wait=Math.max(0,wait-dt)
    else if (completed<route.stops.length) {
      const next=route.stops[completed]
      if(index<next.index)index=tracker.tick(dt).index
      if(index===next.index){
        completed++
        if (next.action==='wait') wait=5
      }
    }
    return snapshot()
  }
  return {snapshot,tick}
}

// Grid rehearsal only. Select one swept and verified edge nearest the requested
// body-frame direction. Never slide around an obstacle to satisfy a command.
export function manualStep(planner,pose,{vx,vy,wz}) {
  const {i,a}=pose, yaw=a*angle
  let dest=i,heading=a
  if (wz) heading=(a+Math.sign(wz)+headings)%headings
  else {
    if (!vx&&!vy) return null
    const [x,y]=planner.xy(i), axis=Math.round((yaw+Math.atan2(vy,vx))*4/Math.PI)*Math.PI/4
    dest=planner.cell(x+Math.round(Math.cos(axis)),y+Math.round(Math.sin(axis)))
  }
  if (dest<0 || !planner.neighbors(a*planner.n+i).some(([id])=>id===heading*planner.n+dest)) return null
  return {i:dest,a:heading,yaw:heading*angle,xy:planner.world(dest)}
}
