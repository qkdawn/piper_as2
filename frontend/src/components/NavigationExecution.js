import {h} from 'vue'

// A read-only projection of the executor snapshot. No local task state.
export default function NavigationExecution({state}) {
  const points=state.waypoints
  if(!Array.isArray(points)||!points.length)return null
  const completed=Number.isInteger(state.completed)?state.completed:0
  const current=['starting','running','paused','failed'].includes(state.phase)?completed:-1
  const coordinate=value=>Number.isFinite(value)?value.toFixed(2):'—'
  return h('section',{'aria-label':'执行端巡检路线'},[
    h('p',{role:'status'},`执行端路线 · 已完成 ${completed} / ${points.length} 站`),
    h('small',`地图 ${state.mapId||'未知'} · ${state.frame||'未知坐标系'}`),
    h('ol',{style:{padding:0,listStyle:'none'}},points.map((point,index)=>h('li',{
      key:index,'aria-current':index===current?'step':undefined,
      style:{display:'flex',gap:'12px',margin:'6px 0',fontWeight:index===current?'600':undefined}
    },[
      h('span',`${index+1}. ${coordinate(point[0])}, ${coordinate(point[1])}`),
      h('span',point[2]===null?'自由朝向':`${coordinate(point[2]*180/Math.PI)}°`),
      h('span',index<completed?'已完成':index===current?'当前站':'未完成')
    ])))
  ])
}
NavigationExecution.props=['state']
