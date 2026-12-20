import {h} from 'vue'

// The active map ID is unset during the initial match. Use the locator's own ID.
export default function RobotLocalization({state,mapId}) {
  const runtime=state.runtime
  const loc=runtime?.localization
  const row=(status,items=[],tracking=false)=>h('div',{class:'robotLocation','aria-label':'真机定位'},[
    h('b',{class:{tracking}},'定位 · '+status),...items.map(text=>h('em',text))
  ])
  if(!state.connected||state.phase==='offline')return row('等待机载连接')
  if(state.age>2)return row('机载快照过期')
  if(['loading','uploading'].includes(state.phase))return row('正在加载地图')
  if(!loc?.mapId)return row('等待机载定位数据')
  if(loc.mapId!==mapId||state.mapId&&state.mapId!==mapId)return row('机载地图与所选地图不一致')
  const odom=loc.odometry==='robot_pose'?'宇树 robot_pose':loc.odometry==='fastlio'?'FAST-LIO2':loc.odometry
  const source=[odom||'未上报',runtime.odometryFilter].filter(Boolean).join(' + ')
  const items=['里程计 '+source,'地图匹配 '+(loc.tracking||'未上报')]
  const frames=loc.globalMatch?.frames
  if(Number.isInteger(frames)&&frames>0)items.push('上次全局匹配 '+(loc.globalMatch.search?loc.globalMatch.search+' · ':'')+frames+' 帧')
  if(Number.isFinite(loc.score))items.push('匹配分 '+loc.score.toFixed(3))
  if(loc.error||runtime.phase==='error')return row('异常',[...items,loc.error||runtime.error].filter(Boolean))
  const tracking=loc.localized===true&&runtime.phase==='ready'&&state.phase!=='localizing'&&state.mapId===mapId
  return row(tracking?'跟踪中':'等待定位确认',items,tracking)
}
