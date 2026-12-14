const paths={
  warning:'M10.3 4a2 2 0 0 1 3.4 0l8 14a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3zM12 9v4m0 3v.3',
  checked:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M8 12l3 3 5-6',
  find:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',
  upload:'M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5',
  trash:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
  edit:'M4 20l4-1L21 6l-3-3L5 16zM15 6l3 3',
  ruler:'M3 15 15 3l6 6L9 21zM6 12l3 3m0-6 2 2m1-5 3 3',
  trail:'M6 6a2.5 2.5 0 1 0 0 .1M6 6h10a3 3 0 0 1 0 6H8a3 3 0 0 0 0 6h10m5 0a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0',
  back:'M4 12h16M11 5l-7 7 7 7',
  more:'M5 12h.2M12 12h.2M19 12h.2',
  loop:'M3 11V8l3-3h14m-4-3 4 3-4 3M21 13v3l-3 3H4m4 3-4-3 4-3',
  tasks:'M3 5l2 2 4-4M12 5h9M3 12l2 2 4-4M12 12h9M3 19l2 2 4-4M12 19h9',
  cards:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  list:'M3 5h2m4 0h12M3 12h2m4 0h12M3 19h2m4 0h12',
  play:'M6 4l13 8-13 8z',
  pause:'M6 4h4v16H6zM14 4h4v16h-4z',
  replay:'M3.5 11a8.5 8.5 0 1 1 2.2 6.8M3.5 4.5V11H10',
  up:'m6 15 6-6 6 6',
  prevFrame:'M5 5v14M19 5v14L8 12z',
  nextFrame:'M19 5v14M5 5v14l11-7z',
  download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  fold:'M3 4h18v16H3zM9 4v16m7-10-2 2 2 2',
  focus:'M2 8h20v12H2zM2 4h20M7 8v12',
  expand:'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6',
  close:'M5 5l14 14M5 19 19 5',
  plus:'M4 12h16M12 4v16',
  minus:'M4 12h16',
  reset:'M3 11a9 9 0 1 1 2 7M3 4v7h7',
  scan:'M21.8 10a10 10 0 1 1-7.7-7.8M17 11a5 5 0 1 1-4-4M12 12l9-9M12 12h.1',
  cam:'M2 6h13v12H2zm13 4 7-4v12l-7-4',
  dog:'M5 7h11l2-3h3l1 5h-5l-2 4H6zm0 0L2 5m5 8-3 3 2 5m5-8-2 6m6-6 3 3-2 5m-3-8-1 6',
  pulse:'M2 12h5l3-9 4 18 3-9h5',
  joints:'M5 5l6 5m2 4 6 5m0-14-6 5m-2 4-6 5M9 12a3 3 0 1 1 6 0 3 3 0 1 1-6 0M4 4h2v2H4zM18 4h2v2h-2zM4 18h2v2H4zM18 18h2v2h-2z',
  data:'M4 6a8 3.5 0 1 0 16 0 8 3.5 0 1 0-16 0v12a8 3.5 0 0 0 16 0V6M4 12a8 3.5 0 0 0 16 0',
  map:'M3 5l6-3 6 3 6-3v17l-6 3-6-3-6 3zM9 2v17m6-14v17',
  battery:'M2 7h18v10H2zM23 10v4M5 10v4m3-4v4m3-4v4m3-4v4',
  clock:'M2 12a10 10 0 1 1 20 0 10 10 0 1 1-20 0M12 6v6l4 2',
  next:'M9 6l6 6-6 6',
  settings:'M9.5 3 10 2h4l.6 2.4 2.1 1.2L19 5l2 3.5-1.8 1.9v3.2l1.8 1.9-2 3.5-2.3-.6-2.1 1.2L14 22h-4l-.6-2.4-2.1-1.2L5 19l-2-3.5 1.8-1.9v-3.2L3 8.5 5 5l2.3.6 2.1-1.2zM8.5 12a3.5 3.5 0 1 0 7 0 3.5 3.5 0 1 0-7 0',
  grid:'M3 3h18v18H3zM3 9h18M3 15h18M9 3v18M15 3v18',
  wifi:'M2 8a15 15 0 0 1 20 0M5.5 12a10 10 0 0 1 13 0m-10 4a5 5 0 0 1 7 0M12 19h.01',
  lab:'M12 2 2.8 7v10l9.2 5 9.2-5V7zM3 7l9 5 9-5m-9 5v10M7.5 4.5l9 5',
  layers:'M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  chip:'M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
}
export function icon(name,size=18){
  return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`
}

const page=document.body
const select=s=>document.querySelector(s)
export function tool(name,label,handler){
  const button=document.createElement('button')
  button.type='button'
  button.className='ws-tool'
  button.title=label
  button.setAttribute('aria-label',label)
  button.innerHTML=icon(name)
  button.onclick=handler
  return button
}

// Only workspace preferences are shared between the two loopback ports.
const preference=key=>document.cookie.split('; ').includes('as2_'+key+'=1')
function settings(){
  const modal=document.createElement('dialog')
  modal.className='ws-modal preferences-modal'
  modal.setAttribute('aria-label','系统设置')
  modal.innerHTML='<div class="ws-heading"><h2>系统设置</h2></div>'
  modal.firstChild.append(tool('close','关闭',()=>modal.close()))
  for(const [key,label] of [['fold','默认折叠导航栏'],['hideRecent','隐藏最近工作']]){
    const row=document.createElement('label'),input=document.createElement('input')
    input.type='checkbox'
    input.checked=preference(key)
    input.onchange=()=>{
      document.cookie='as2_'+key+'='+Number(input.checked)+'; Max-Age=31536000; Path=/; SameSite=Strict'
      if(key==='fold')fold(input.checked)
      else select('.recent').hidden=input.checked
    }
    row.append(label,input)
    modal.append(row)
  }
  const storage=document.createElement('div')
  storage.innerHTML='<h3>数据与存储</h3><input aria-label="新资源存储目录"><button>保存目录</button><button>清理缓存</button><output></output>'
  const path=storage.querySelector('input')
  fetch('/api/archive').then(r=>r.json()).then(data=>{path.value=data.path||''}).catch(()=>{})
  storage.querySelectorAll('button').forEach((b,i)=>b.onclick=async()=>{
    const r=await fetch('/api/archive',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op:i?'clear':'configure',path:path.value})})
    storage.querySelector('output').textContent=r.ok?'已完成':'操作失败，请检查存储目录和后台任务'
  })
  modal.append(storage)
  page.append(modal)
  modal.onclose=()=>{modal.remove();history.replaceState(null,'','/')}
  modal.showModal()
}
const head=select('.platform-head')
function taskIndicator(host){
  const link=document.createElement('a')
  link.className='task-indicator'
  link.hidden=true
  host.append(link)
  async function update(){
    if(document.hidden)return
    try{
      const response=await fetch('/task-status',{cache:'no-store',signal:AbortSignal.timeout(2500)})
      if(!response.ok)throw Error()
      const s=await response.json()
      link.href=select('.rail [data-page="collect"]').href
      const map=['running','stopping','ready','error'].includes(s.phase)
      const parts=[]
      if(map){
        link.href=select('.rail [data-page="map"]').href+'/'+s.mode
        parts.push(({running:({capture:'机载录制任务',sync:'同步录包'})[s.stage]||(s.mode==='live'?'实时建图':'离线建图'),stopping:'结束建图中',ready:'地图待保存',error:'建图中断'})[s.phase])
      }
      if(s.recording)parts.push('电脑录制中')
      if(s.dropped)parts.push('丢弃 '+s.dropped+' 条')
      if(s.error&&!parts.length)parts.push('采集异常')
      if(!parts.length&&['live','waiting','connecting'].includes(s.capture))parts.push(s.capture==='live'?'电脑采集中':'等待采集')
      if(s.capture==='unavailable')throw Error()
      link.hidden=!parts.length
      link.classList.toggle('warning',!!(s.error||s.dropped))
      link.textContent=compact.matches?(s.dropped?'录制有丢弃':map&&s.recording?'建图 · 录制':parts[0]):parts.join(' · ')
      link.setAttribute('aria-label',parts.join(' · '))
      link.title=[...parts,map&&'已融合 '+s.frames+' 帧',s.error].filter(Boolean).join(' · ')
    }catch{
      if(!link.hidden){
        link.textContent='任务状态未知'
        link.title='采集服务暂不可用'
        link.classList.add('warning')
      }
    }
  }
  async function poll(){
    await update()
    setTimeout(poll,1800)
  }
  poll()
}
if(head&&select('.rail'))taskIndicator(select('#drive-top')||head)
// Use the existing h1 so every route has a single current page heading.
export function pageHeading(section,current='',onBack,backId=''){
  const title=head.querySelector('h1')
  const previous=title.closest('.ws-trail')
  title.textContent=current||section
  document.title=[current,section,'Unitree AS2'].filter(Boolean).join(' · ')
  if(!current){
    previous?.replaceWith(title)
    title.removeAttribute('title')
    return
  }
  const trail=document.createElement('div')
  trail.className='ws-trail'
  const parent=document.createElement('span')
  parent.className='ws-parent'
  parent.textContent=section
  const slash=document.createElement('span')
  slash.className='ws-slash'
  slash.setAttribute('aria-hidden','true')
  slash.textContent='/'
  const back=tool('back','返回'+section,onBack)
  if(backId)back.id=backId
  title.title=current
  if(previous)previous.replaceWith(trail)
  else title.before(trail)
  trail.append(back,parent,slash,title)
}

const compact=matchMedia('(max-width:820px)')
const toggle=tool('fold','收起导航',()=>fold(!page.classList.contains('rail-folded')))
toggle.id='ws-toggle'
function fold(on){
  page.classList.toggle('rail-folded',on)
  toggle.setAttribute('aria-expanded',String(!on))
  toggle.title=on?'展开导航':'收起导航'
  toggle.setAttribute('aria-label',toggle.title)
}
if(head&&!page.classList.contains('driving')){
  head.prepend(toggle)
  const returnLink=head.querySelector('a.primary-action[href="/simulation"]')
  if(returnLink){
    const target=returnLink.href
    returnLink.remove()
    pageHeading('仿真实验',head.querySelector('h1').textContent,()=>location.assign(target))
  }
  const focus=tool('focus','沉浸模式',()=>{
    const on=page.classList.toggle('immersive')
    focus.title=on?'退出沉浸模式':'沉浸模式'
    focus.setAttribute('aria-label',focus.title)
    focus.setAttribute('aria-pressed',String(on))
  })
  focus.id='ws-focus'
  head.append(focus)
  const adjust=()=>fold(compact.matches||preference('fold'))
  compact.addEventListener('change',adjust)
  adjust()
  document.addEventListener('keydown',e=>{
    if(e.key!=='Escape'||select('dialog[open],#twin.expanded,.max-stage'))return
    if(compact.matches&&!page.classList.contains('rail-folded')){fold(true);e.preventDefault()}
    else if(page.classList.contains('immersive')){e.wasImmersive=true;focus.click()}
  })
  if(page.classList.contains('overview')){
    select('.recent').hidden=preference('hideRecent')
    if(new URLSearchParams(location.search).has('settings'))settings()
  }
}


// Open the static example only on demand. Leaving this page would discard its recording.
const sampleLink=select('.sample-link')
if(head&&sampleLink)sampleLink.onclick=e=>{
  if(e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return
  e.preventDefault()
  const modal=document.createElement('dialog')
  modal.className='ws-modal sample-dialog'
  modal.setAttribute('aria-label','点云示例')
  modal.innerHTML='<div class="ws-heading"><h2>点云示例</h2></div><iframe src="/pointcloud/viewer" title="静态示例点云"></iframe>'
  modal.firstChild.append(tool('close','关闭点云示例',()=>modal.close()))
  modal.onclose=()=>modal.remove()
  page.append(modal)
  modal.showModal()
}

// Background work remains visible across modules. No device endpoints are used.
if(head){
  const sensor=page.classList.contains('sensors-page')
  const endpoint=sensor?'/resources/tasks':'/api/archive'
  const menu=document.createElement('dialog')
  menu.className='ws-modal taskDialog'
  menu.innerHTML='<div class="ws-heading"><h2>后台任务</h2></div><div class="taskList"></div>'
  menu.firstChild.append(tool('close','关闭任务',()=>menu.close()))
  const button=tool('tasks','后台任务',()=>{menu.showModal();pollWork()})
  button.hidden=true
  head.insertBefore(button,head.querySelector('#ws-focus'))
  page.append(menu)
  let busy=false
  async function pollWork(){
    if(busy||document.hidden)return
    busy=true
    try{
      const result=await fetch(endpoint,{signal:AbortSignal.timeout(3500)})
      if(!result.ok)return
      const data=await result.json(),tasks=sensor?data:data.tasks
      if(!tasks)return
      document.dispatchEvent(new CustomEvent('resourceTasks',{detail:tasks}))
      button.hidden=!tasks.length
      button.classList.toggle('working',tasks.some(x=>x.phase==='等待'||x.phase==='处理中'))
      if(!menu.open)return
      const list=menu.lastElementChild
      list.replaceChildren()
      for(const job of tasks){
        const line=document.createElement('div'),title=document.createElement('span')
        title.textContent=job.title+'　'+(job.error||job.phase)
        line.append(title)
        if(job.phase==='等待'||job.phase==='处理中'){
          const bar=document.createElement('progress')
          bar.max=100;bar.value=job.progress;line.append(bar)
          const cancel=tool('close','取消任务',async()=>{
            await fetch(sensor?'/resources':'/api/archive',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op:'cancel',id:job.id})})
            pollWork()
          })
          line.append(cancel)
        }else if(job.download){
          const a=document.createElement('a')
          a.textContent='下载';a.href=(sensor?'':'http://127.0.0.1:8780')+job.download;a.download=''
          line.append(a)
        }
        list.append(line)
      }
    }catch{}finally{busy=false}
  }
  pollWork()
  setInterval(pollWork,sensor?1600:5000)
  document.addEventListener('visibilitychange',pollWork)
}

// Time-based playback shared by the data center and simulation views.
export function timeline(dom,duration,render,step,initial=0,onStateChange=()=>{}){
  function node(tag,text,cls){
    const element=document.createElement(tag)
    if(text!=null)element.textContent=text
    if(cls)element.className=cls
    return element
  }
  function btn(text,action){
    const button=node('button',text)
    button.type='button'
    button.onclick=action
    return button
  }
  let ms=initial,playing=false,loop=false,zoom=1,from=0,to=duration,last=0,timer,tracks=[],offset=0
  const seek=node('input'),elapsed=node('output'),play=tool('play','播放',()=>toggle(!playing))
  const frames=node('div',null,'transportSteps'),options=node('div',null,'transportOptions')
  frames.setAttribute('role','group');frames.setAttribute('aria-label','回放控制')
  let rate=1
  const picker=node('div',null,'ratePicker'),menu=node('div',null,'rateMenu')
  const speed=btn('',()=>showRates(menu.hidden))
  menu.setAttribute('role','group');menu.setAttribute('aria-label','播放速度')
  function showRates(open){
    menu.hidden=!open
    speed.setAttribute('aria-expanded',open)
    if(open)menu.querySelector('[aria-pressed=true]').focus({preventScroll:true})
  }
  function chooseRate(value){
    rate=value
    speed.innerHTML=value+'×'+icon('up',14)
    speed.title='播放速度 '+value+'×'
    speed.setAttribute('aria-label',speed.title)
    for(const b of menu.children)b.setAttribute('aria-pressed',Number(b.value)===rate)
    showRates(false)
  }
  for(const x of [.25,.5,1,2,4]){
    const b=btn(x+'×',()=>{chooseRate(x);speed.focus({preventScroll:true})})
    b.value=x;menu.append(b)
  }
  picker.append(speed,menu)
  chooseRate(1)
  picker.onfocusout=e=>{if(!picker.contains(e.relatedTarget))showRates(false)}
  picker.onkeydown=e=>{
    if(menu.hidden)return
    if(e.key==='Escape'){
      e.stopPropagation();e.preventDefault();showRates(false);speed.focus()
    }else if(e.key==='ArrowUp'||e.key==='ArrowDown'){
      e.preventDefault()
      const items=[...menu.children],i=items.indexOf(e.target)
      items[(i+(e.key==='ArrowUp'?-1:1)+items.length)%items.length].focus()
    }
  }
  const wrap=node('div',null,'trackPane'),canvas=node('canvas'),ctx=canvas.getContext('2d')
  const prev=tool('prevFrame','上一帧',()=>step(-1)),next=tool('nextFrame','下一帧',()=>step(1))
  prev.id='previousScan';next.id='nextScan';play.id='play';seek.id='seek';speed.id='playbackRate';elapsed.id='elapsed'
  seek.type='range';seek.min=0;seek.max=duration;seek.step='any';seek.setAttribute('aria-label','回放进度')
  const repeat=tool('loop','循环播放',()=>{loop=!loop;repeat.setAttribute('aria-pressed',loop)})
  const expand=tool('layers','多轨时间轴',()=>{wrap.hidden=!wrap.hidden;expand.setAttribute('aria-pressed',!wrap.hidden);paint()})
  repeat.setAttribute('aria-pressed','false')
  expand.setAttribute('aria-pressed','false')
  wrap.hidden=true
  const start=btn('设为起点',()=>{if(ms<to)from=ms;paint()})
  const end=btn('设为终点',()=>{if(ms>from)to=ms;paint()})
  wrap.append(canvas,tool('minus','缩小时间轴',()=>{zoom=Math.max(1,zoom/2);paint()}),tool('plus','放大时间轴',()=>{zoom=Math.min(128,zoom*2);paint()}),start,end,btn('全部区间',()=>{from=0;to=duration;zoom=1;paint()}))
  frames.append(prev,play,next)
  options.append(repeat,picker,expand)
  dom.replaceChildren(wrap,frames,elapsed,seek,options)
  function updateButton(){
    const state=playing?'pause':duration&&ms>=to?'replay':'play'
    if(play.dataset.state===state)return
    play.dataset.state=state
    play.title={pause:'暂停',replay:'重播',play:'播放'}[state]
    play.setAttribute('aria-label',play.title)
    play.innerHTML=icon(state,20)
  }
  function paint(){
    updateButton()
    if(wrap.hidden||!canvas.clientWidth||!duration)return
    const w=canvas.width=canvas.clientWidth*2,h=canvas.height=Math.max(46,tracks.length*38)
    const span=duration/zoom
    offset=Math.min(duration-span,Math.max(0,ms-span/2))
    const x=t=>100+(t-offset)/span*(w-110)
    ctx.fillStyle='#eef4ff';ctx.fillRect(Math.max(100,x(from)),0,Math.max(0,x(to)-Math.max(100,x(from))),h)
    ctx.font='22px sans-serif'
    tracks.forEach(([label,points,color],i)=>{
      ctx.fillStyle='#506482';ctx.fillText(label,2,38*i+27);ctx.fillStyle=color
      for(const t of points)if(t>=offset&&t<=offset+span)ctx.fillRect(x(t),38*i+6,4,26)
    })
    ctx.fillStyle='#142d4e';ctx.fillRect(x(ms),0,3,h)
  }
  canvas.onclick=e=>go(offset+Math.max(0,(2*e.offsetX-100)/(canvas.width-110))*duration/zoom)
  const resize=new ResizeObserver(paint);resize.observe(canvas)
  function update(value){
    ms=Math.min(duration,Math.max(0,value))
    elapsed.textContent=(ms/1000).toFixed(2)+' / '+(duration/1000).toFixed(2)+' s'
    seek.value=ms
    seek.style.setProperty('--progress',(duration?100*ms/duration:0)+'%')
    render(ms);paint()
  }
  function toggle(on){
    playing=on&&duration>0;clearInterval(timer);updateButton()
    onStateChange(playing)
    if(!playing)return
    if(ms>=to||ms<from)update(from)
    last=performance.now()
    timer=setInterval(()=>{
      const now=performance.now(),value=ms+(now-last)*rate
      last=now
      if(value>=to&&!loop)toggle(false)
      update(value>=to?(loop?from:to):value)
    },50)
  }
  function go(value){toggle(false);update(value)}
  seek.oninput=()=>go(Number(seek.value))
  play.disabled=seek.disabled=!duration
  if(!duration)next.disabled=prev.disabled=true
  function playAt(value){
    if(value<from||value>=to){from=0;to=duration}
    update(value)
    toggle(true)
  }
  return {
    go,playAt,draw:()=>update(ms),time:()=>ms,
    tracks(items){tracks=items;paint()},
    dispose(){clearInterval(timer);resize.disconnect();dom.replaceChildren()}
  }
}
