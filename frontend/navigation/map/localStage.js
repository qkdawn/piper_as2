import {watch} from 'vue'
import {darkView} from '../../shared/renderers/viewTheme.js'
import * as T from 'three'
import {loadRig} from '../../shared/renderers/twin.js'
import {posture} from '../../shared/renderers/gait.js'

// Local coordinates are forward -Z, left -X, up +Y. The map and paths
// already rotate with the base, so only apply roll and pitch to the rig.
const axes=new T.Matrix4().makeBasis(
  new T.Vector3(0,0,-1),new T.Vector3(-1,0,0),new T.Vector3(0,1,0))
const stance=posture({truth:[0,0,0],motion:{vx:0,vy:0,w:0,down:0,phase:0,hz:1}}).joints

export function localStage(scene){
  const key=new T.DirectionalLight(0xfff8ef,1.85)
  const rim=new T.DirectionalLight(0x78cbff,2.5)
  key.position.set(3,5,2)
  rim.position.set(-3,2,-4)
  scene.add(key,rim,new T.HemisphereLight(0xe0efff,0x7396c6,1.65))

  // Fade the reference grid in world space, independently of sensor range.
  const ground=new T.Mesh(new T.PlaneGeometry(24,24),new T.ShaderMaterial({
    depthWrite:false,transparent:true,side:T.DoubleSide,
    uniforms:{floorTone:{value:new T.Color()},gridTone:{value:new T.Color()}},
    vertexShader:`
      varying vec2 p;
      void main(){
        p=position.xy;
        gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);
      }`,
    fragmentShader:`
      varying vec2 p;
      uniform vec3 floorTone,gridTone;
      float grid(vec2 uv){
        vec2 width=max(fwidth(uv),vec2(.0001));
        vec2 line=abs(fract(uv+.5)-.5)/width;
        return 1.-smoothstep(.0,1.,min(line.x,line.y));
      }
      void main(){
        float fade=1.-smoothstep(1.,6.5,length(p));
        float lines=.25*grid(p*2.)+.19*grid(p*.5);
        vec3 surface=mix(floorTone,gridTone,lines);
        float shade=exp(-dot(p*p,vec2(14.,5.5)));
        gl_FragColor=vec4(surface*(1.-.85*shade),fade);
        #include <colorspace_fragment>
      }`
  }))
  ground.rotation.x=-Math.PI/2
  ground.position.y=-.014
  ground.renderOrder=-3
  scene.add(ground)

  // Preserve the navigation footprint, without adding a clearance margin.
  const footprint=new T.Group()
  const shape=new T.Shape()
  shape.moveTo(-.306,-.476)
  shape.lineTo(.306,-.476)
  shape.lineTo(.306,.485)
  shape.lineTo(-.306,.485)
  shape.closePath()
  const fill=new T.Mesh(new T.ShapeGeometry(shape),new T.MeshBasicMaterial({
    color:0x50bfff,opacity:.085,transparent:true,depthWrite:false,side:T.DoubleSide
  }))
  const edge=new T.LineLoop(new T.BufferGeometry().setFromPoints(shape.getPoints()),
    new T.LineBasicMaterial({color:0x73ccff,opacity:.58,transparent:true,depthWrite:false}))
  footprint.rotation.x=-Math.PI/2
  footprint.add(fill,edge)
  scene.add(footprint)
  const tip=new T.Shape()
  tip.moveTo(-.11,.51)
  tip.quadraticCurveTo(-.13,.52,-.1,.54)
  tip.lineTo(-.02,.6)
  tip.quadraticCurveTo(0,.615,.02,.6)
  tip.lineTo(.1,.54)
  tip.quadraticCurveTo(.13,.52,.11,.51)
  tip.lineTo(0,.55)
  tip.closePath()
  const heading=new T.Mesh(new T.ShapeGeometry(tip),new T.MeshBasicMaterial({color:0x80e8ff,side:T.DoubleSide}))
  heading.position.set(0,.31,.014)
  footprint.add(heading)
  watch(darkView,dark=>{
    const {floorTone,gridTone}=ground.material.uniforms
    floorTone.value.setHex(dark?0x182638:0xecf2f9)
    gridTone.value.setHex(dark?0x50799a:0x517192)
    edge.material.color.setHex(dark?0x73ccff:0x1668bd)
    heading.material.color.setHex(dark?0x80e8ff:0x1463d5)
  },{immediate:true})
}

export async function localRobot(scene,signal){
  const rig=await loadRig()
  if(signal.aborted)return
  const base=new T.Group()
  base.setRotationFromMatrix(axes)
  base.add(rig.root)
  scene.add(base)
  const q=new T.Quaternion(),foot=new T.Vector3()
  return (rpy,joints)=>{
    q.identity()
    if(rpy)q.setFromEuler(new T.Euler(T.MathUtils.degToRad(rpy[0]),T.MathUtils.degToRad(rpy[1]),0,'ZYX'))
    base.position.y=0
    base.updateMatrixWorld()
    rig.pose([q.w,q.x,q.y,q.z],joints??stance)
    // Same sole reference as the existing posture viewer.
    base.position.y=.027-Math.min(...rig.feet.map(node=>node.getWorldPosition(foot).y))
  }
}
