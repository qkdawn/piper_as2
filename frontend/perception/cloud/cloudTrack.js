import {Vector3} from 'three'

// The mounted sensor's calibrated base_link transform is not available.
// Project the FAST-LIO reference point, with the same axes as previewLayout.
export function displayTrack(track,{cameraInit,step}){
  if(!Array.isArray(track)||track.length>128||
    !track.every(p=>Array.isArray(p)&&p.length===3&&p.every(Number.isFinite)))return []
  return (cameraInit??step>0)?track.map(([x,y,z])=>[x,-z,y]):track
}

export function projectTrack(track,camera,width,height){
  let path='',last=null
  const point=new Vector3()
  for(const position of track){
    const {x,y,z}=point.fromArray(position).project(camera)
    if(!(z>=-1&&z<=1)){
      last=null
      continue
    }
    const pixel=[(x+1)*width/2,(1-y)*height/2]
    path+=(last?'L':'M')+pixel.join(' ')
    last=pixel
  }
  return {path,last}
}
