import {positions} from './pcd.js'
import {icon,tool,el} from '/workspace.js'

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

async function preview(card,item,signal){
  const canvas=document.createElement('canvas')
  canvas.width=720;canvas.height=340
  const bag=item.type==='bag'
  const url=(bag?'./library/preview?dataset=':item.pcd?'./maps/cloud?id=':'./maps/grid?id=')+encodeURIComponent(item.name)
  const res=await fetch(url,{signal})
  if(!res.ok||res.status===204)return
  const data=bag||item.pcd?await positions(res):await res.json()
  if(!card.isConnected||signal.aborted)return
  const rendered=bag||item.pcd?plotCloud(canvas,data):plotGrid(canvas,data)
  if(!rendered)return
  canvas.setAttribute('aria-hidden','true')
  card.querySelector('.thumbnail').replaceChildren(canvas)
  if(!bag){
    const meta=card.querySelector('.resourceMeta')
    const size=item.pcd?number(data.length/3)+' 个点':data.resolution*100+' cm / 格'
    meta.textContent=item.date?item.meta+' · '+size:data.width+' × '+data.height+' 格　·　'+size
  }
}

function cardFor(item){
  const card=document.createElement('article'),bag=item.type==='bag'
  card.className='resource '+item.type
  card.innerHTML='<a class="resourceMain"><div class="thumbnail">'+icon(bag?'scan':'map',38)+'</div>'+
    '<span class="kind">'+icon(bag?'scan':'map',15)+'<span></span></span>'+
    '<div class="resourceBody"><b></b><span class="resourceMeta"></span></div></a>'+
    '<div class="resourceActions"><a></a><a></a></div>'
  const [open,primary,secondary]=card.querySelectorAll('a')
  open.title=bag?item.name:item.title
  open.href=primary.href=item.href
  card.querySelector('.kind span').textContent=item.label
  card.querySelector('b').textContent=item.title
  card.querySelector('.resourceMeta').textContent=item.meta
  primary.innerHTML=icon(bag?'play':'map',16)+item.action
  secondary.href=item.more
  if(!bag)secondary.download=item.pcd?item.name+'.pcd':'as2-map.zip'
  secondary.innerHTML=icon(bag?'layers':'download',16)+item.secondary
  return card
}

export function createLibrary(root,read){
  root.append(el('libraryTemplate').content.cloneNode(true))
  const entries=el('resourceList'),notice=el('libraryStatus'),query=el('resourceSearch')
  const sort=el('resourceSort'),layout=el('resourceLayout'),types=el('resourceTypes')
  let items=[],filter='all',sequence=0,mode='cards',pending,error=''
  const observer=new IntersectionObserver(changes=>{
    for(const {target,isIntersecting} of changes){
      if(!isIntersecting||!target.isConnected||root.hidden)continue
      observer.unobserve(target)
      preview(target,target.item,pending.signal).catch(()=>{}) // Keep file icon when preview is unavailable.
    }
  })
  function render(){
    observer.disconnect()
    pending?.abort()
    pending=new AbortController()
    const search=query.value.toLowerCase().trim().replaceAll('/','-')
    const matches=items.filter(x=>(filter==='all'||filter===x.type)&&
      [x.title,x.name,x.label,x.meta].join(' ').toLowerCase().includes(search))
    matches.sort((a,b)=>{
      if(sort.value==='name')return a.title.localeCompare(b.title,'zh-CN')
      if(!a.date||!b.date)return Number(!!b.date)-Number(!!a.date)
      return (b.date-a.date)*(sort.value==='oldest'?-1:1)
    })
    for(const btn of types.children){
      const kind=btn.dataset.type
      btn.setAttribute('aria-pressed',String(filter===kind))
      btn.firstElementChild.textContent=items.filter(x=>kind==='all'||x.type===kind).length
    }
    for(const btn of layout.children)btn.setAttribute('aria-pressed',String(mode===btn.dataset.layout))
    entries.dataset.layout=mode
    entries.replaceChildren()
    notice.textContent=error||(matches.length?'':search?'没有匹配的资源':filter==='map'?'暂无地图':filter==='bag'?'暂无录制数据':'暂无本地资源')
    for(const item of matches){
      const card=item.card??=cardFor(item)
      card.item=item
      entries.append(card)
      if(!card.querySelector('canvas'))observer.observe(card)
    }
  }
  function pause(){
    sequence++
    observer.disconnect()
    pending?.abort()
  }
  async function show(){
    const token=++sequence
    refresh.disabled=true
    notice.textContent='正在读取资源…'
    const [bags,maps]=await Promise.allSettled([read('./library'),read('./maps/list')])
    if(token!==sequence)return
    refresh.disabled=false
    items=[...(bags.value||[]).map(bagItem),...(maps.value||[]).map(mapItem)]
    error=[bags.reason&&'录包',maps.reason&&'地图'].filter(Boolean).join('、')
    if(error)error+='读取失败，请刷新'
    render()
  }
  for(const [id,title] of [['cards','缩略图视图'],['list','列表视图']]){
    const button=tool(id,title,()=>{mode=id;render()})
    button.dataset.layout=id
    layout.append(button)
  }
  const refresh=tool('reset','刷新资源',show)
  layout.after(refresh)
  for(const btn of types.children)btn.onclick=()=>{filter=btn.dataset.type;render()}
  sort.onchange=query.oninput=render
  return {show,pause}
}
