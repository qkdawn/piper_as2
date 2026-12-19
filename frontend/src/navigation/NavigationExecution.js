import {h} from 'vue'

// A read-only projection of the executor snapshot. No local task state.
export default function NavigationExecution({state}) {
  const points=state.waypoints
  if(!Array.isArray(points)||!points.length)return null
  const completed=Number.isInteger(state.completed)?state.completed:0
  // Older executors send an expanded route. New ones send one lap plus optional home.
  const total=state.total??points.length
  const loops=state.loops??1
  const count=points.length-(state.returnHome?1:0)
  const lap=Math.min(Math.floor(completed/count),loops-1)
  const position=completed-lap*count
  const current=['starting','running','paused','failed'].includes(state.phase)?position:-1
  const coordinate=value=>Number.isFinite(value)?value.toFixed(2):'—'
  return h('section',{'aria-label':'执行端巡检路线'},[
    h('p',{role:'status'},`执行端路线 · 已完成 ${completed} / ${total} 站`),
    h('small',`地图 ${state.mapId||'未知'} · ${state.frame||'未知坐标系'}`),
    loops>1?h('small',` · 第 ${lap+1} / ${loops} 圈`):null,
    h('ol',{style:{padding:0,listStyle:'none'}},points.map((point,index)=>h('li',{
      key:index,'aria-current':index===current?'step':undefined,
      style:{display:'flex',gap:'12px',margin:'6px 0',fontWeight:index===current?'600':undefined}
    },[
      h('span',`${index+1}. ${coordinate(point[0])}, ${coordinate(point[1])}`),
      h('span',point[2]===null?'自由朝向':`${coordinate(point[2]*180/Math.PI)}°`),
      h('span',index<position?'已完成':index===current?'当前站':'未完成')
    ])))
  ])
}
NavigationExecution.props=['state']
