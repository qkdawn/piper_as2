import {icon,tool} from '/workspace.js'
import {request} from './api.js'
import {preview} from './review.js'
import {manage} from './manage.js'

export const el=id=>document.getElementById(id)
export const stamp=d=>new Date(d).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'}).replaceAll('/','-')
export function bytes(n){
  if(n==null)return '—'
  const i=Math.min(4,Math.floor(Math.log2(Math.max(1,n))/10))
  return (n/1024**i).toFixed(i?1:0)+' '+['B','KB','MB','GB','TB'][i]
}
export function node(tag,value,cls){
  const n=document.createElement(tag)
  if(value!=null)n.textContent=value
  if(cls)n.className=cls
  return n
}
export function btn(label,action,cls,key){
  const b=node('button',label,cls)
  if(key)b.insertAdjacentHTML('afterbegin',icon(key,16))
  b.onclick=action
  return b
}
export function props(container,values){
  container.replaceChildren()
  for(const [name,value] of Object.entries(values))container.append(node('dt',name),node('dd',value??'—'))
}
export function toast(text){
  const old=el('dcToast')
  old?.remove()
  const msg=node('div',text)
  msg.id='dcToast';msg.role='status';document.body.append(msg)
  setTimeout(()=>msg.remove(),3600)
}
const types={all:'全部资源',bag:'录制数据',map:'地图',sim:'仿真记录'}
const modes={offline:'离线建图',live:'实时建图',reference:'参考地图',import:'导入地图',manual:'手动遥操作',auto:'自主导航',mujoco:'MuJoCo',mixed:'混合实验'}
const glyph={bag:'scan',map:'map',sim:'lab'}
const columns={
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
export function createLibrary(root,open){
  root.append(el('libraryTemplate').content.cloneNode(true))
  const list=el('resourceList'),scroll=el('libraryScroll'),detail=el('resourceDetail'),query=el('resourceSearch'),sort=el('resourceSort')
  const selected=new Set(),tabs=el('resourceTypes'),layout=el('resourceLayout'),bulk=el('bulk')
  let items=[],shown=[],config={},anchor='',focus='',filter='all',mode='list',trash=false,menu,load=0,prior,dispose
  const chosen=()=>shown.filter(x=>selected.has(x.id))
  const ops=manage(refresh)
  const clear=()=>{selected.clear();anchor=focus='';update()}
  const action=(op,rows=chosen())=>ops.action(op,rows)
  const full=r=>trash?action('restore',[r]):open(r)
  const all=()=>{for(const x of shown)selected.add(x.id);update()}
  const close=()=>{menu?.remove();menu=null}
  function context(x,y){
    close()
    const rows=chosen(),r=rows[0]
    if(!r)return
    menu=node('div',null,'dcMenu');menu.role='menu'
    const add=(title,key,fn,cls)=>menu.append(btn(title,()=>{close();fn()},cls,key))
    if(!trash){
      if(rows.length===1){
        add(r.type==='map'?'查看地图':'回放',glyph[r.type],()=>full(r))
        if(!r.readonly)add('重命名','edit',()=>action('rename'))
        add('复制资源名称','data',()=>navigator.clipboard.writeText(r.name).then(()=>toast('名称已复制')).catch(()=>toast('复制失败')))
      }
      add('导出','download',()=>action('export'))
      if(!rows.some(x=>x.readonly))add('移入回收站','trash',()=>action('trash'),'warn')
    }else{
      add('恢复','reset',()=>action('restore'))
      add('永久删除','trash',()=>action('purge'),'warn')
    }
    document.body.append(menu)
    menu.style.left=Math.max(4,Math.min(x,innerWidth-menu.offsetWidth-8))+'px'
    menu.style.top=Math.max(4,Math.min(y,innerHeight-menu.offsetHeight-8))+'px'
  }
  document.addEventListener('pointerdown',e=>{if(menu&&!menu.contains(e.target))close()})
  scroll.addEventListener('scroll',close)
  function pick(id,e={}){
    if(e.shiftKey&&anchor&&shown.some(r=>r.id===anchor)){
      const idx=v=>shown.findIndex(x=>x.id===v),a=idx(anchor),b=idx(id)
      if(!e.ctrlKey)selected.clear()
      for(const r of shown.slice(Math.min(a,b),Math.max(a,b)+1))selected.add(r.id)
    }else{
      if(!e.ctrlKey&&!e.metaKey)selected.clear()
      if(selected.has(id))selected.delete(id)
      else selected.add(id)
      anchor=id
    }
    focus=id;update()
  }
  function showDetail(r){
    if(prior===r)return
    prior=r;dispose?.();dispose=null
    detail.hidden=!r
    if(!r)return
    el('detailName').textContent=r.name
    el('detailName').nextElementSibling.hidden=trash||r.readonly
    const labels=fields(r),keys=trash?columns.trash:[...columns[r.type],'文件大小','格式','消息数量','来源录包','帧数']
    props(el('detailFields'),Object.fromEntries([...new Set(keys)].filter(k=>labels[k]!=null).map(k=>[k,labels[k]])))
    const a=el('detailActions')
    a.replaceChildren(btn(trash?'恢复':r.type==='map'?'查看地图':'开始回放',()=>full(r),'dcPrimary',trash?'reset':r.type==='map'?'map':'play'))
    if(!trash)a.append(tool('download','导出',()=>action('export')))
    a.append(tool('more','更多操作',e=>context(e.clientX,e.clientY)))
    el('quickView').hidden=trash
    if(!trash)dispose=preview(el('quickView'),r,true)
  }
  function update(){
    const rows=chosen(),n=rows.length
    for(const row of list.children){
      const on=selected.has(row.dataset.id)
      row.classList.toggle('chosen',on)
      row.querySelector('input').checked=on
    }
    const check=el('dcAll')
    check.checked=!!n&&n===shown.length;check.indeterminate=!!n&&!check.checked
    el('resourceCount').textContent='共 '+shown.length+' 项'+(n?'　已选 '+n+' 项':'')
    bulk.hidden=n<2;root.querySelector('.libraryTools').hidden=n>=2
    if(n>=2){
      bulk.replaceChildren(node('b','已选 '+n+' 项　'+bytes(rows.reduce((a,b)=>a+b.size,0))),
        btn(trash?'恢复':'批量导出',()=>action(trash?'restore':'export')))
      if(!rows.some(x=>x.readonly))bulk.append(btn(trash?'永久删除':'移入回收站',()=>action(trash?'purge':'trash'),'warn'))
      bulk.append(tool('close','取消选择',clear))
    }
    showDetail(n===1?rows[0]:null)
  }
  const thumbs=new Map()
  const observer=new IntersectionObserver(entries=>{
    for(const {target,isIntersecting} of entries){
      if(!target.isConnected)continue
      if(isIntersecting&&!thumbs.has(target))thumbs.set(target,preview(target,target.item,false))
      else if(!isIntersecting){thumbs.get(target)?.();thumbs.delete(target)}
    }
  },{root:scroll,rootMargin:'150px'})
  function stopPreviews(){
    observer.disconnect()
    for(const stop of thumbs.values())stop()
    thumbs.clear()
  }
  function render(){
    stopPreviews();close()
    const q=query.value.trim().replaceAll('/','-').toLowerCase()
    const subset=items.filter(x=>!!x.deleted===trash)
    for(const t of tabs.children){
      t.setAttribute('aria-pressed',String(t.dataset.type===filter))
      t.lastChild.textContent=subset.filter(x=>t.dataset.type==='all'||x.type===t.dataset.type).length
    }
    tabs.hidden=trash
    el('trash').textContent='回收站 '+items.filter(x=>x.deleted).length
    el('trash').insertAdjacentHTML('afterbegin',icon('trash',15))
    el('trash').hidden=trash
    for(const b of layout.children)b.setAttribute('aria-pressed',String(b.dataset.layout===mode))
    shown=subset.filter(x=>(filter==='all'||trash||x.type===filter)&&[x.name,x.id,types[x.type],fields(x)['创建时间']].join(' ').toLowerCase().includes(q))
    const time=x=>(trash?x.deleted:x.created)||0
    shown.sort((a,b)=>sort.value==='name'?a.name.localeCompare(b.name,'zh-CN'):sort.value==='size'?b.size-a.size:sort.value==='duration'?(b.seconds||0)-(a.seconds||0):(time(b)-time(a))*(sort.value==='oldest'?-1:1))
    for(const id of selected)if(!shown.some(x=>x.id===id))selected.delete(id)
    const cols=columns[trash?'trash':filter]
    const head=el('columns'),check=node('input')
    check.type='checkbox';check.id='dcAll';check.setAttribute('aria-label','全选当前结果')
    check.onchange=()=>check.checked?all():clear()
    head.replaceChildren(check,node('span','名称'),...cols.map(k=>node('span',k)),node('span','操作'))
    head.hidden=mode==='cards'
    scroll.dataset.layout=mode
    scroll.style.setProperty('--cols','18px minmax(164px,2fr) '+cols.map(k=>k.endsWith('时间')?'150px':'minmax(83px,1fr)').join(' ')+' 36px')
    list.replaceChildren()
    for(const r of shown){
      const row=node('article',null,'resource '+r.type),box=node('input'),name=node('div',null,'resourceMain')
      row.dataset.id=r.id;box.type='checkbox';box.setAttribute('aria-label','选择 '+r.name)
      name.title=r.name;name.innerHTML=icon(glyph[r.type],19)
      name.append(node('b',r.name))
      if(mode==='cards'&&!trash){
        const thumb=node('div',null,'thumbnail');thumb.item=r;row.append(thumb);observer.observe(thumb)
      }
      row.append(box,name)
      const data=fields(r)
      for(const k of mode==='cards'?['文件大小',trash?'删除时间':'创建时间']:cols)row.append(node('span',data[k]??'—','dcCell'))
      const more=tool('more','更多操作',e=>{e.stopPropagation();if(!selected.has(r.id))pick(r.id);context(e.clientX,e.clientY)})
      row.append(more)
      row.onclick=e=>{if(!e.target.closest('button'))pick(r.id,e.target===box?{ctrlKey:true,shiftKey:e.shiftKey}:e)}
      row.ondblclick=e=>{if(!e.target.closest('input,button'))full(r)}
      row.oncontextmenu=e=>{e.preventDefault();if(!selected.has(r.id))pick(r.id);context(e.clientX,e.clientY)}
      list.append(row)
    }
    el('libraryStatus').textContent=shown.length?'':q?'未找到匹配的资源':trash?'回收站为空':'暂无'+(filter==='all'?'资源':types[filter])
    update()
  }
  async function refresh(){
    const token=++load
    try{
      const data=await request('/resources')
      if(token!==load)return
      items=data.items;config=data.storage
      el('storage').textContent='存储空间　'+bytes(config.used)+'　/　可用 '+bytes(config.free)
      const position=scroll.scrollTop
      render();scroll.scrollTop=position
    }catch(e){el('libraryStatus').textContent=e.message}
  }
  for(const [id,title] of Object.entries(types)){
    const b=btn(title,()=>{filter=id;selected.clear();scroll.scrollTop=0;render()})
    b.dataset.type=id;b.append(node('small'));tabs.append(b)
  }
  for(const [id,title] of [['list','列表视图'],['cards','缩略图视图']]){
    const b=tool(id,title,()=>{mode=id;render()})
    b.dataset.layout=id;layout.append(b)
  }
  query.before(Object.assign(node('span'),{innerHTML:icon('find',17)}))
  sort.before(tool('reset','刷新资源',refresh))
  detail.querySelector('.ws-heading').append(tool('close','关闭资源详情',clear))
  el('detailName').after(tool('edit','重命名',()=>action('rename')))
  const divider=el('divider')
  divider.onpointerdown=e=>divider.setPointerCapture(e.pointerId)
  divider.onpointermove=e=>{
    if(divider.hasPointerCapture(e.pointerId))detail.style.width=Math.max(285,Math.min(540,innerWidth-e.clientX))+'px'
  }
  sort.onchange=query.oninput=()=>{scroll.scrollTop=0;render()}
  scroll.onclick=e=>{if(!e.target.closest('article,#columns'))clear()}
  el('resourceImport').insertAdjacentHTML('afterbegin',icon('upload',16))
  el('resourceImport').onclick=()=>trash?action('purge',items.filter(x=>x.deleted)):ops.importFiles()
  el('storage').onclick=()=>ops.storage(config)
  el('trash').onclick=()=>{location.hash='trash'}
  document.addEventListener('keydown',e=>{
    if(root.hidden||document.querySelector('dialog[open]')||e.target.closest('input:not([type=checkbox]),textarea,select,[contenteditable]'))return
    const i=shown.findIndex(x=>x.id===focus),r=chosen()
    if(e.key==='Escape'){e.preventDefault();if(menu)close();else if(r.length)clear();else if(trash)location.hash='library';return}
    if(e.ctrlKey&&e.key.toLowerCase()==='a')all()
    else if(['ArrowUp','ArrowDown'].includes(e.key)&&shown.length){
      const idx=Math.min(shown.length-1,Math.max(0,i+(e.key==='ArrowUp'?-1:1)))
      pick(shown[idx].id,e);list.children[idx].scrollIntoView({block:'nearest'})
    }else if(e.key==='Enter'&&r.length===1&&!e.target.closest('button'))full(r[0])
    else if(e.key==='F2'&&r.length===1&&!r[0].readonly&&!trash)action('rename')
    else if(e.key==='Delete'&&r.length&&!r.some(x=>x.readonly))action(trash?'purge':'trash')
    else return
    e.preventDefault()
  })
  let normal
  return {refresh,items:()=>items,export:r=>action('export',[r]),pause(){load++;close();stopPreviews();dispose?.();prior=null},
    show(bin){
      if(bin!==trash){
        if(bin)normal={query:query.value,selected:[...selected],top:scroll.scrollTop}
        trash=bin;selected.clear();query.value=bin?'':normal?.query||''
        if(!bin)normal?.selected.forEach(id=>selected.add(id))
        render();scroll.scrollTop=bin?0:normal?.top||0
      }
      const b=el('resourceImport')
      b.innerHTML=bin?'清空回收站':icon('upload',16)+'导入数据'
      b.className=bin?'warn':'dcPrimary'
      return refresh()
    }}
}
