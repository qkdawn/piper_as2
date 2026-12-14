import * as T from './three.module.min.js'
import {OrbitControls} from './OrbitControls.js'

// Store orbit in target-relative units so a moving rig can be fitted without losing its view.
export function orbit(canvas,draw,angles,range,limits,pan=false){
  const eye=new T.PerspectiveCamera(48,1,.02,240)
  eye.up.set(0,0,1)
  eye.position.set(1,0,0)
  const controls=new OrbitControls(eye,canvas)
  controls.enablePan=pan
  controls.minDistance=range[0]
  controls.maxDistance=range[1]
  controls.minPolarAngle=Math.PI/2-limits[1]
  controls.maxPolarAngle=Math.PI/2-limits[0]
  controls.zoomSpeed=1.95
  function reset([az,el]=angles,distance=1){
    controls.target.set(0,0,0)
    eye.position.set(Math.cos(az)*Math.cos(el),Math.sin(az)*Math.cos(el),Math.sin(el)).multiplyScalar(distance)
    controls.update()
  }
  reset()
  controls.addEventListener('change',draw)
  return {
    controls,eye,reset,
    get azimuth(){return Math.atan2(eye.position.y,eye.position.x)},
    get elevation(){return Math.PI/2-controls.getPolarAngle()},
    zoom(factor){
      const offset=eye.position.clone().sub(controls.target)
      eye.position.copy(controls.target).addScaledVector(offset,factor)
      controls.update()
    }
  }
}
