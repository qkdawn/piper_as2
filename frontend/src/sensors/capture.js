import {watch} from 'vue'

export async function browserPreview(rtc,video){
  if(location.pathname!=='/sensors/')throw Error('请在工作台 http://127.0.0.1:8765/sensors/ 使用 WebRTC 预览')
  if(!rtc.connected)throw Error('请先在顶部连接 AS2，再开始 WebRTC 预览')
  const owner=crypto.randomUUID(),subs=new Map(),frames=[]
  const media='webrtc/video',session=rtc.stream
  const stop=new URL('./stop',location.href)
  function leave(){
    release()
    navigator.sendBeacon(stop,new Blob([JSON.stringify({owner})],{type:'application/json'}))
  }
  function release(){
    window.removeEventListener('pagehide',leave)
    for(const off of subs.values())off()
    subs.clear()
  }
  window.addEventListener('pagehide',leave)
  function push(topic,data){
    if(frames.length>=64)frames.shift()
    frames.push([topic,performance.now(),data])
  }
  function camera(){
    let last=video.webkitVideoDecodedByteCount||0,id
    const stream=()=>video.srcObject=rtc.stream
    function sample(now,{width,height,mediaTime}){
      const total=video.webkitVideoDecodedByteCount||0
      push(media,{width,height,mediaTime,bytes:Math.max(0,total-last)})
      last=total
      id=video.requestVideoFrameCallback(sample)
    }
    rtc.video(true)
    stream()
    const unwatch=watch(()=>rtc.stream,stream)
    id=video.requestVideoFrameCallback(sample)
    return ()=>{
      unwatch()
      video.cancelVideoFrameCallback(id)
      video.srcObject=null
      if(rtc.stream===session)rtc.video(false)
    }
  }
  return {
    owner,
    update(rows){
      const selected=new Set(rows.filter(row=>row.selected).map(row=>row.topic))
      for(const [topic,off] of subs){
        if(!selected.has(topic)){
          off()
          subs.delete(topic)
        }
      }
      for(const topic of selected){
        if(!subs.has(topic)){
          subs.set(topic,topic===media?camera():rtc.subscribe(topic,frame=>push(topic,frame.data)))
        }
      }
    },
    batch(){
      const now=performance.now()
      return {owner,frames:frames.splice(0).filter(([,t])=>now-t<=2000)
        .map(([topic,t,data])=>[topic,now-t,data])}
    },
    close:release,leave
  }
}
