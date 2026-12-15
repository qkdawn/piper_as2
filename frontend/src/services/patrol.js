import {angle, headings, walkTracker} from './planner.js'

export const maxGoals = 16
export const actions = {arrive:'仅到达', wait:'停留 5 秒', snapshot:'地图快照'}

export function draftKey(map) {
  if (!map.version) return null
  return 'as2:patrol:'+JSON.stringify([map.version,map.origin,map.resolution,map.width,map.height])
}

export function readDraft(raw,map) {
  try {
    const saved = JSON.parse(raw)
    const valid = point => Number.isInteger(point.i) && point.i>=-1 && point.i<map.width*map.height &&
      (point.a===null || Number.isInteger(point.a) && point.a>=0 && point.a<headings)
    if (!saved || saved.key!==draftKey(map) || !saved.key || !valid(saved.start) ||
        !Number.isInteger(saved.pad) || saved.pad<0 || saved.pad>15 || typeof saved.patrol!=='boolean' ||
        !Array.isArray(saved.goals) || !saved.goals.length || saved.goals.length>maxGoals ||
        !saved.goals.every(p=>valid(p) && Object.hasOwn(actions,p.action))) return null
    return saved
  } catch { return null }
}

// Keep the exact arrival heading at the leg boundary, even when the station
// didn't request one. An independent search would allow an unchecked turn.
export function planPatrol(planner,start,goals) {
  const path=[],stops=[]
  let from=start,length=0
  for (const [k,goal] of goals.entries()) {
    const leg=planner.search(from.i,goal.i,from.a,goal.a)
    if (!leg.path.length || leg.path.length===1)
      return {path:[],error:'第 '+(k+1)+' 站'+(leg.path.length?'与上一位置重合':'不可达')}
    length+=leg.length
    for (let j=k?1:0;j<leg.path.length;j++) path.push(leg.path[j])
    from=path.at(-1)
    stops.push({index:path.length-1,action:goal.action})
  }
  return {path,length,stops}
}

export function patrolTracker(planner,route) {
  const tracker=walkTracker(planner,route.path)
  let completed=0,wait=0
  const snapshot=()=>({...tracker.snapshot(),completed,wait,done:completed===route.stops.length&&!wait})
  function tick(dt) {
    if (wait>0) wait=Math.max(0,wait-dt)
    else if (completed<route.stops.length) {
      const next=route.stops[completed]
      if (tracker.tick(dt).index===next.index) {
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
