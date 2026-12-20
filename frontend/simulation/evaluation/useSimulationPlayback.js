import {shallowReactive,watchEffect} from 'vue'
import {sample} from '../../shared/renderers/gait.js'

// Keep the frame arrays and their costmaps out of Vue's deep reactivity.
export function useSimulationPlayback(session,{signal,capture,mine,onStart}){
  let since=0
  const fields=['scene','sceneVersion','run','revision','mapId','frame','phase','saving','note','waypoint_index','completed']
  function showLive(force=false){
    const {live,shown}=session
    if(!live.phase||playback.replaying)return
    if(!force&&fields.every(key=>live[key]===shown?.[key]))return
    const continuous=live.run===shown?.run&&live.scene===shown?.scene&&live.sceneVersion===shown?.sceneVersion
    sample(live,continuous?shown:null)
    session.shown=live
  }
  const playback=shallowReactive({
    recording:null,playing:false,cursor:0,navStart:0,clip:[],demo:null,loading:null,
    get replaying(){return !!this.recording},
    get frame(){return this.recording?.[this.cursor]},
    get lastIndex(){return this.recording.length-1},
    get duration(){return this.recording.at(-1).elapsed},
    get ended(){return this.replaying&&!this.playing&&this.cursor===this.lastIndex},
    get hasClip(){return this.clip.length>0},
    get isClip(){return this.recording===this.clip},
    get clipAllowed(){
      return !session.live.active||['unmapped','ready','paused','arrived','blocked'].includes(session.live.phase)
    },
    get canReplayClip(){return !this.replaying&&this.hasClip&&this.clipAllowed},
    get interrupted(){return this.replaying&&session.live.active&&(!this.isClip||!this.clipAllowed)},
    remember,leave,seek,playDemo,showLive,
    playClip(){replay(this.clip,0)},
    cancelLoad(){this.loading?.abort()},
    reset(){
      this.cancelLoad()
      this.loading=this.recording=this.demo=null
      this.playing=false
      this.clip=[]
    },
    observeMap(){
      const {phase,id}=session.live
      if(phase==='mapping'||(this.demo?.id&&id&&id!==this.demo.id)){
        if(this.replaying)leave()
        this.demo=null
      }
    }
  })

  function remember(frame,first){
    if(first)playback.clip=[]
    playback.clip.push({...frame,map:frame.map||playback.clip.at(-1)?.map})
    if(playback.clip.length>1800)playback.clip.shift()
  }
  function leave(){
    playback.playing=false
    playback.recording=null
    showLive(true)
  }
  function replay(frames,start){
    if(!frames?.length||session.live.active&&frames!==playback.clip)return
    onStart()
    if(frames===playback.clip&&frames[0].elapsed){
      const offset=frames[0].elapsed
      for(const frame of frames)frame.elapsed-=offset
    }
    playback.recording=frames
    playback.navStart=start
    seek(start,true)
  }
  function seek(index,play){
    playback.cursor=index
    since=performance.now()-playback.frame.elapsed*1000
    playback.playing=play
  }
  function step(){
    const t=(performance.now()-since)/1000
    while(playback.cursor<playback.lastIndex&&playback.recording[playback.cursor+1].elapsed<=t)playback.cursor++
    if(playback.cursor===playback.lastIndex)playback.playing=false
  }
  watchEffect(cleanup=>{
    if(playback.replaying&&playback.playing){
      const timer=setInterval(step,48)
      cleanup(()=>clearInterval(timer))
    }
  })

  async function playDemo(){
    if(playback.loading||session.live.active)return
    const snapshot=session.live
    const run=()=>{
      const {frames}=playback.demo
      replay(frames,capture.value?0:Math.max(0,frames.findIndex(s=>s.phase!=='mapping')))
    }
    if(playback.demo)return run()
    const request=playback.loading=new AbortController()
    const task=AbortSignal.any([signal,request.signal])
    try{
      const response=await fetch('/api/replay',{signal:task})
      if(!response.ok)throw Error('实录不可用，请检查地图版本')
      const doc=await response.json()
      if(task.aborted||snapshot.scene!==session.live.scene||session.live.active||playback.replaying)return
      if(session.live.id&&session.live.id!==doc.id||mine.value&&doc.sceneVersion!==snapshot.sceneVersion)
        throw Error('实录与当前场景或地图版本不匹配')
      function expand(frames,layers,offset){
        let start
        return frames.map(f=>{
          for(const k of ['map','local','global'])if(f[k])layers[k]=f[k]
          if(!layers.map)return null
          start??=f.t
          return {...layers,...f,scene:snapshot.scene,sceneVersion:snapshot.sceneVersion,elapsed:offset+f.t-start}
        }).filter(Boolean)
      }
      const survey=expand(doc.survey||[],{},0)
      const nav=expand(doc.frames,session.live.id===doc.id?{map:session.live.map}:{},survey.length?survey.at(-1).elapsed+.4:0)
      if(!nav.length)throw Error('缺少导航实录')
      const frames=[...survey,...nav]
      frames.forEach((s,i)=>sample(s,frames[i-1]))
      playback.demo={id:doc.id,frames}
      run()
    }catch(e){if(!task.aborted)throw e}
    finally{if(playback.loading===request)playback.loading=null}
  }
  return playback
}
