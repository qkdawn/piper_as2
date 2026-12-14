const number=n=>n.toLocaleString('zh-CN')
const dateFormat=new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})
export const stamp=d=>dateFormat.format(d).replaceAll('/','-')
const labels={pcd:'机载点云',reference:'参考地图',live:'实时建图',offline:'离线建图'}

export function bagItem({name,count,seconds,created}){
  const date=new Date(created)
  return {type:'bag',name,date,title:stamp(date),label:'录制数据',
    meta:seconds.toFixed(2)+' s　·　'+number(count)+' 条消息',
    href:'./?replay='+encodeURIComponent(name),action:'回放',
    more:'#map/offline/'+name,secondary:'离线建图'}
}
export function mapItem(m){
  const date=m.created?new Date(m.created):null
  return {type:'map',pcd:m.mode==='pcd',name:m.id,date,title:m.name,label:labels[m.mode]||'地图',
    meta:date?stamp(date):'本地参考地图',href:'#map/'+m.id,action:'查看地图',
    more:'./maps/export?id='+encodeURIComponent(m.id),secondary:m.mode==='pcd'?'下载 PCD':'导出地图'}
}
