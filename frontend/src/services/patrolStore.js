import {sensorRequest} from '../workspace.js'

// The standalone data server mounts at /. Dashboard pages share the same proxy.
function request(data,query=''){
  const prefix=location.pathname==='/'?'':'/sensors'
  return sensorRequest(prefix+'/patrols'+query,data)
}

export function sameBinding(a,b){
  return !!a&&!!b&&a.frame==='map'&&b.frame==='map'&&
    (a.kind==='scene'||a.kind==='grid')&&a.kind===b.kind&&
    !!a.id&&a.id===b.id&&/^[a-f0-9]{64}$/.test(a.version)&&a.version===b.version
}

export const loadPatrols=()=>request()
export const savePatrol=(kind,item,revision)=>request({op:kind,item,revision})
export const removePatrol=(kind,id,revision)=>request({op:'delete',kind,id,revision})
export const saveResult=item=>request({op:'result',item})
export const loadResult=id=>request(undefined,'?id='+encodeURIComponent(id))
