export const stamp=d=>new Date(d).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'}).replaceAll('/','-')
export function bytes(n){
  if(n==null)return '—'
  const i=Math.min(4,Math.floor(Math.log2(Math.max(1,n))/10))
  return (n/1024**i).toFixed(i?1:0)+' '+['B','KB','MB','GB','TB'][i]
}
export const types={all:'全部资源',bag:'录制数据',map:'地图',sim:'仿真记录'}
const modes={pcd:'机载点云',onboard:'机载录制',offline:'离线建图',live:'历史地图',reference:'参考地图',import:'导入地图',manual:'手动遥操作',auto:'自主导航',mujoco:'MuJoCo',grid:'平面预演',mixed:'混合实验'}
export const glyph={bag:'scan',map:'map',sim:'lab'}
export const columns={
  all:['类型','文件大小','创建时间'],bag:['录制时长','话题数量','文件大小','创建时间'],
  map:['建图方式','分辨率','地图尺寸','创建时间'],sim:['实验类型','场景','录制时长','创建时间'],
  trash:['类型','文件大小','删除时间']
}
export function fields(r){
  return {'类型':types[r.type],'文件大小':bytes(r.size),'创建时间':r.created?stamp(r.created):'—','删除时间':r.deleted?stamp(r.deleted):'—',
    '录制时长':r.seconds==null?'—':r.seconds.toFixed(2)+' s','话题数量':r.topics,'消息数量':r.count?.toLocaleString(),
    '建图方式':modes[r.mode],'分辨率':r.resolution?+(r.resolution*100).toFixed(3)+' cm':'—','地图尺寸':r.dimensions,
    '实验类型':modes[r.mode],'场景':r.scene,'来源录包':r.source,'帧数':r.frames,'格式':r.format}
}
