import {h} from 'vue'
import {routeProgress} from '../patrol/patrol.js'

// A read-only projection of the executor snapshot. No local task state.
export default function NavigationExecution({state,names=[]}) {
  const points=state.waypoints
  if(!Array.isArray(points)||!points.length)return null
  const {completed,total,loop,loops,visited,active}=routeProgress(state)
  // Simulation uses frame as its sample index, onboard uses it for the TF frame.
  const frame=state.mapFrame??(typeof state.frame==='string'?state.frame:null)
  const coordinate=value=>Number.isFinite(value)?value.toFixed(2):'—'
  return h('section',{class:'routeExecution','aria-label':'执行端巡检路线'},[
    h('p',{id:'patrolProgress','data-completed':completed,role:'status'},`执行端路线 · 已完成 ${completed} / ${total} 站`),
    h('progress',{value:completed,max:total,'aria-label':'任务进度'}),
    state.mapId?h('small',{title:`地图 ${state.mapId} · ${frame||'未知坐标系'}`},'地图 '+state.mapId.slice(0,8)):null,
    loops>1?h('small',` 第 ${loop} / ${loops} 圈`):null,
    h('ol',points.map((point,index)=>h('li',{
      key:index,'aria-current':index===active?'step':undefined
    },[
      h('span',`${index+1}. ${names[index]?names[index]+' · ':''}${coordinate(point[0])}, ${coordinate(point[1])}`),
      h('span',point[2]===null||state.auto_yaw?.[index]?'自由朝向':`${coordinate(point[2]*180/Math.PI)}°`),
      h('span',index<visited?'已完成':index===active?'当前站':'未完成')
    ])))
  ])
}
NavigationExecution.props=['state','names']
