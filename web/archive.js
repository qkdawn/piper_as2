// The archive endpoint only stores historical frames. It has no simulation controls.
export function recorder(button,onError){
  const level=document.createElement('select')
  level.setAttribute('aria-label','录制内容')
  level.innerHTML='<option>标准录制</option><option>完整录制</option>'
  button.before(level)
  let session
  function notify(message){
    const tip=document.createElement('div')
    tip.className='archiveTip';tip.setAttribute('role','status');tip.textContent=message
    document.body.append(tip);setTimeout(()=>tip.remove(),3500)
  }
  function flush(s,finish=false){
    if(!s||!s.frames.length&&!s.started)return
    const payload=JSON.stringify({id:s.id,mode:s.mode,frames:s.frames,start:!s.started,full:s.full,finish})
    s.started=true;s.frames=[];s.size=0
    s.pending++
    s.chain=s.chain.then(async()=>{
      if(s.failed)return
      const res=await fetch('/api/archive',{method:'POST',headers:{'Content-Type':'application/json'},body:payload})
      if(!res.ok)throw Error('保存失败，已写入的片段会保留')
      if(finish)notify('仿真记录已保存')
    }).catch(e=>{
      s.failed=true;notify(e.message)
      if(session===s){session=null;level.disabled=false;onError()}
    }).finally(()=>s.pending--)
  }
  function stop(){
    if(session)flush(session,true)
    session=null;level.disabled=false
  }
  window.addEventListener('pagehide',stop)
  return {
    start(mode){
      level.disabled=true
      session={id:'sim-'+crypto.randomUUID().replaceAll('-',''),mode,full:level.selectedIndex===1,frames:[],size:0,pending:0,chain:Promise.resolve()}
    },
    stop,
    push(frame,mode){
      const s=session
      if(!s)return
      if(s.pending>=6){stop();notify('存储速度不足，已结束录制');onError();return}
      const {local,global,cloud,map,...base}=frame
      const f=s.full?{...base,local,global,cloud}:base
      if(!s.started&&s.frames.length===0)f.map=map
      f.event=!s.started?'开始实验':s.mode!==mode?'切换模式':frame.collision&&!s.collision?'发生碰撞':
        frame.phase!==s.phase?({running:'开始导航',arrived:'到达目标',blocked:'路径受阻',paused:'暂停',planning:'规划路径',manual:'手动控制'}[frame.phase]||''):
        frame.replans>s.replans?'重新规划':''
      s.phase=frame.phase;s.mode=mode;s.collision=frame.collision;s.replans=frame.replans
      s.frames.push(f);s.size+=JSON.stringify(f).length
      if(!s.started||s.frames.length>=6||s.size>500000)flush(s)
    }
  }
}
