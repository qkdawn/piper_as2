import {positions} from './pcd.js'
import {SvgIcon} from '/workspace.js'

const number=n=>n.toLocaleString('zh-CN')
const dateFormat=new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})
export const stamp=d=>dateFormat.format(d).replaceAll('/','-')
const labels={pcd:'机载点云',reference:'参考地图',live:'实时建图',offline:'离线建图'}

function bagItem({name,count,seconds,created}){
  const date=new Date(created)
  return {type:'bag',name,date,title:stamp(date),label:'录制数据',
    meta:seconds.toFixed(2)+' s　·　'+number(count)+' 条消息',
    href:'./?replay='+encodeURIComponent(name),action:'回放',
    more:'#map/offline/'+name,secondary:'离线建图'}
}
function mapItem(m){
  const date=m.created?new Date(m.created):null
  return {type:'map',pcd:m.mode==='pcd',name:m.id,date,title:m.name,label:labels[m.mode]||'地图',
    meta:date?stamp(date):'本地参考地图',href:'#map/'+m.id,action:'查看地图',
    more:'./maps/export?id='+encodeURIComponent(m.id),secondary:m.mode==='pcd'?'下载 PCD':'导出地图'}
}

// Project actual LiDAR samples into a compact, non-persistent preview.
function plotCloud(canvas,xyz){
  if(!xyz.length)return false
  const ctx=canvas.getContext('2d'),w=canvas.width,h=canvas.height
  const projected=[]
  for(let i=0;i<xyz.length;i+=3){
    const x=xyz[i],y=xyz[i+1],z=xyz[i+2]
    if(Math.hypot(x,y,z)<.25)continue
    // Use the playback camera's initial azimuth and elevation.
    const depth=.47*x-.882*y
    projected.push([.882*x+.47*y,.548*depth-.836*z,z])
  }
  if(!projected.length)return false
  const range=axis=>{
    const vals=projected.map(p=>p[axis]).sort((a,b)=>a-b)
    return [vals[Math.floor(vals.length*.005)],vals[Math.floor(vals.length*.995)]]
  }
  const [left,right]=range(0),[top,bottom]=range(1),[low,high]=range(2)
  const scale=Math.min(.86*w/Math.max(.1,right-left),.78*h/Math.max(.1,bottom-top))
  for(const [x,y,z] of projected){
    const t=Math.max(0,Math.min(1,(z-low)/Math.max(.1,high-low)))
    ctx.fillStyle='hsl('+(198-t*112)+' 95% 65%)'
    ctx.fillRect(w/2+(x-(left+right)/2)*scale,h/2+(y-(bottom+top)/2)*scale,3.6,3.6)
  }
  return true
}
function plotGrid(canvas,grid){
  const ctx=canvas.getContext('2d'),{width:w,height:h,pixels}=grid
  const scale=Math.min((canvas.width-36)/w,(canvas.height-36)/h)
  ctx.translate((canvas.width-w*scale)/2,(canvas.height+h*scale)/2)
  ctx.scale(scale,-scale)
  for(let i=0;i<pixels.length;i++){
    if(pixels[i]===127)continue
    ctx.fillStyle=pixels[i]===0?'#324d70':'#fff'
    ctx.fillRect(i%w,Math.floor(i/w),1.12,1.12)
  }
  return true
}

async function preview(item,canvas,signal){
  const bag=item.type==='bag'
  const url=(bag?'./library/preview?dataset=':item.pcd?'./maps/cloud?id=':'./maps/grid?id=')+encodeURIComponent(item.name)
  const res=await fetch(url,{signal})
  if(!res.ok||res.status===204)return
  const data=bag||item.pcd?await positions(res):await res.json()
  if(signal.aborted||!(bag||item.pcd?plotCloud(canvas,data):plotGrid(canvas,data)))return
  if(!bag){
    const size=item.pcd?number(data.length/3)+' 个点':data.resolution*100+' cm / 格'
    item.meta=item.date?item.meta+' · '+size:data.width+' × '+data.height+' 格　·　'+size
  }
  return true
}

const {h,createApp,computed,shallowRef,shallowReactive,onScopeDispose}=Vue
const glyph=(name,size)=>h(SvgIcon,{name,size})
const ResourceCard={
  props:['item'],
  setup({item}){
    const bag=item.type==='bag',symbol=bag?'scan':'map',thumbnail=shallowRef(),ready=shallowRef(false)
    // Only request visible previews. Vue tears down both observation and in-flight IO on unmount.
    const controller=new AbortController()
    const observer=new IntersectionObserver(entries=>{
      if(!entries.some(e=>e.isIntersecting))return
      observer.disconnect()
      preview(item,thumbnail.value,controller.signal).then(ok=>{ready.value=!!ok}).catch(()=>{}) // Keep the file icon when no preview is available.
    })
    Vue.onMounted(()=>observer.observe(thumbnail.value.parentNode))
    onScopeDispose(()=>{observer.disconnect();controller.abort()})
    return ()=>h('article',{class:['resource',item.type]},[
      h('a',{class:'resourceMain',title:bag?item.name:item.title,href:item.href},[
        h('div',{class:'thumbnail'},[ready.value?null:glyph(symbol,38),
          h('canvas',{ref:thumbnail,width:720,height:340,hidden:!ready.value,'aria-hidden':true})]),
        h('span',{class:'kind'},[glyph(symbol,15),h('span',item.label)]),
        h('div',{class:'resourceBody'},[h('b',item.title),h('span',{class:'resourceMeta'},item.meta)])
      ]),
      h('div',{class:'resourceActions'},[
        h('a',{href:item.href},[glyph(bag?'play':'map',16),item.action]),
        h('a',{href:item.more,download:bag?null:item.pcd?item.name+'.pcd':'as2-map.zip'},
          [glyph(bag?'layers':'download',16),item.secondary])
      ])
    ])
  }
}

export function createLibrary(root,read){
  const ui=shallowReactive({items:[],filter:'all',query:'',sort:'recent',mode:'cards',loading:false,error:''})
  const search=computed(()=>ui.query.toLowerCase().trim().replaceAll('/','-'))
  const matches=computed(()=>ui.items.filter(x=>(ui.filter==='all'||ui.filter===x.type)&&
      [x.title,x.name,x.label,x.meta].join(' ').toLowerCase().includes(search.value)).sort((a,b)=>{
    if(ui.sort==='name')return a.title.localeCompare(b.title,'zh-CN')
    if(!a.date||!b.date)return Number(!!b.date)-Number(!!a.date)
    return (b.date-a.date)*(ui.sort==='oldest'?-1:1)
  }))
  let sequence=0
  const notice=computed(()=>ui.loading?'正在读取资源…':ui.error||(matches.value.length?'':search.value?
    '没有匹配的资源':ui.filter==='map'?'暂无地图':ui.filter==='bag'?'暂无录制数据':'暂无本地资源'))
  const layouts=[['cards','缩略图视图'],['list','列表视图']]
  const count=kind=>ui.items.filter(x=>kind==='all'||x.type===kind).length
  const app=createApp({
    components:{ResourceCard,SvgIcon},render:AS2Views.library,
    setup:()=>({...Vue.toRefs(ui),show,layouts,count,notice,matches})
  })
  app.mount(root)
  function pause(){
    sequence++
    ui.items=[]
  }
  onScopeDispose(()=>{pause();app.unmount()})
  async function show(){
    const token=++sequence
    ui.items=[]
    ui.loading=true
    const [bags,maps]=await Promise.allSettled([read('./library'),read('./maps/list')])
    if(token!==sequence)return
    ui.loading=false
    ui.items=[...(bags.value||[]).map(bagItem),...(maps.value||[]).map(mapItem)].map(shallowReactive)
    const failed=[bags.reason&&'录包',maps.reason&&'地图'].filter(Boolean).join('、')
    ui.error=failed&&failed+'读取失败，请刷新'
  }
  return {show,pause}
}
