import {computed,ref,watch} from 'vue'
import {posture} from '../../shared/renderers/gait.js'
import {laserHit} from '../scenes/scenes.js'

const n=(v,k=2)=>Number.isFinite(v)?(Math.abs(v)<.5*10**-k?0:v).toFixed(k):'—'
export {n as formatReading}

export function useNavigationTelemetry({live,current,playback,recorder,archive}){
  const metrics=computed(()=>readings(current.value))
  const feedback=computed(()=>joints(current.value))
  const surveyDuration=ref(null)
  let surveyStart=0
  watch(live,(s,last)=>{
    if(s.scene!==last.scene||s.run!==last.run)surveyDuration.value=null
    if(s.phase==='mapping'&&Number.isFinite(s.t)){
      if(last.phase!=='mapping')surveyStart=s.t
      surveyDuration.value=s.t-surveyStart
    }
  })
  const survey=computed(()=>{
    const {map,scan,maps,registrations,travel,elapsed,phase}=current.value
    const ranges=scan?.filter(laserHit)||[]
    const mapping=phase==='mapping'
    const recording=archive.value
    const duration=playback.replaying?elapsed:recorder.value?.active?recording?.duration:surveyDuration.value??recording?.duration
    return [
      [playback.replaying?'回放时长':mapping&&!recorder.value?.active?'建图时长':'采集时长',
        Number.isFinite(duration)?n(duration,1)+' s':'—'],
      ['激光回波',scan?.length?ranges.length+' / '+scan.length:'—'],
      ['最近距离',ranges.length?n(Math.min(...ranges))+' m':'—'],
      ['行程',Number.isFinite(travel)?n(travel)+' m':'—'],
      ['占据栅格',map?map.w+' × '+map.h:'—'],
      mapping?['地图更新',maps!=null?maps+' 次':'—']:
        ['点云配准',registrations!=null?registrations+' 次':'—']
    ]
  })
  return {survey,metrics,feedback}
}

function readings(s){
  return [
    ['speed','线速度 · m/s',n(s.speed)],['spin','角速度 · rad/s',n(s.yaw_rate)],
    ['travel','行程 · m',n(s.travel)],['registrations','点云配准 · 次',s.registrations??'—'],
    ['contacts','碰撞接触',s.contacts??'—'],['clock','仿真时间 · s',n(s.t,1)]
  ]
}

function joints(s){
  if(!s.motion)return {sensor:'',legs:{}}
  const {joints,height}=posture(s)
  const ranges=s.scan?.filter(laserHit)||[]
  const distance=ranges.length?n(Math.min(...ranges)):'—'
  const legs={}
  for(const [i,leg] of ['右前','左前','右后','左后'].entries()){
    legs[leg]=joints.slice(i*3,i*3+3).map(v=>n(v*180/Math.PI,1)+'°').join(' / ')
  }
  return {legs,sensor:'髋 / 大腿 / 小腿　腿部高度 '+n(height*100,1)+' cm　最近激光 '+distance+' m'}
}
