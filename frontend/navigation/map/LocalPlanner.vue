<script setup>
import {darkView,viewBackground} from '../../shared/renderers/viewTheme.js'
import {computed,onMounted,onBeforeUnmount,ref,watch} from 'vue'
import * as THREE from 'three'
import {OrbitControls} from 'three/addons/controls/OrbitControls.js'
import {scanScene,scanXYZ} from './scanLayers.js'

const props=defineProps(['layers','pose','state','planner','path','visible'])
const scan=computed(()=>props.planner==='SCAN')
const canvas=ref(null),count=ref(0),samples=ref(0),error=ref('')
let renderer,controls,resize,scene,camera,cloud,fan,best,obstacles,guide
let debug
const overlays=ref({occupied:true,inflated:false,search:true,trials:true,cylinders:true})
const collisionLabel=hit=>hit===1?'命中':hit===0?'未命中':'越界'
const totals=ref({occupied:0,inflated:0}),stats=ref({})
function toggle(key){
 overlays.value[key]=!overlays.value[key]
 debug?.toggle(key,overlays.value[key])
 render()
}
function updateOverlay(key,data){
 if(!debug)return
 try{
  if(key==='attempts')stats.value=debug.attempts(data||[])
  else totals.value[key]=debug.voxels(key,data)
 }catch{
  if(key==='attempts')stats.value=debug.attempts([])
  else totals.value[key]=debug.voxels(key,null)
 }
 render()
}
// Stop tracking live payloads while hidden. Rebuild once from the latest frame on reveal.
function watchVisible(source,update){
 const paused=Symbol()
 watch(()=>props.visible?source():paused,value=>{if(value!==paused)update(value)})
}
for(const key of ['occupied','inflated','attempts'])watchVisible(()=>props.layers[key],data=>updateOverlay(key,data))
watchVisible(()=>props.layers.cylinders,data=>{debug?.cylinders(data);render()})
let drawFrame=null,sizeDirty=true
function render(){
 if(!props.visible||!renderer||drawFrame!==null)return
 drawFrame=requestAnimationFrame(()=>{
  drawFrame=null
  if(!props.visible)return
  // Resizing clears the WebGL buffer. Resize and paint in the same frame.
  if(sizeDirty){
   const {clientWidth:w,clientHeight:h}=canvas.value
   if(!w||!h)return
   renderer.setSize(w,h,false)
   camera.aspect=w/h
   camera.updateProjectionMatrix()
   sizeDirty=false
  }
  renderer.render(scene,camera)
 })
}
const cameraKey='as2.patrol.localCamera.v1'
function rememberCamera(){
 try{sessionStorage.setItem(cameraKey,JSON.stringify(camera.position.toArray()))}catch{}
}
function setView(position){
 if(!controls)return
 controls.target.set(0,.13,-.88)
 camera.position.set(.16,1.36,1.55)
 if(Array.isArray(position)&&position.length===3&&position.every(Number.isFinite)){
  const saved=new THREE.Vector3(...position)
  const distance=saved.distanceTo(controls.target)
  if(distance>=controls.minDistance&&distance<=controls.maxDistance)camera.position.copy(saved)
 }
 controls.update()
 render()
}
function reset(){
 setView()
 try{sessionStorage.removeItem(cameraKey)}catch{}
}
function sideView(){
 if(!controls)return
 controls.target.set(0,.24,0)
 camera.position.set(2.1,.48,0)
 controls.update()
 render()
}
defineExpose({reset,sideView})
function positions(object,xyz,colors){
 const g=new THREE.BufferGeometry()
 g.setAttribute('position',new THREE.Float32BufferAttribute(xyz,3))
 if(colors)g.setAttribute('color',new THREE.Float32BufferAttribute(colors,3))
 object.geometry.dispose()
 object.geometry=g
 object.visible=xyz.length>0
}
const bytes=data=>Uint8Array.from(atob(data),c=>c.charCodeAt(0))
function updateCloud(){
 if(!cloud)return
 const data=props.layers.cloud
 try{
  const packed=scanXYZ(data?.data)
  const n=packed.length/3
  if(n&&(!cloud.geometry.attributes.position||cloud.geometry.attributes.position.count<n)){
   cloud.geometry.dispose()
   cloud.geometry=new THREE.BufferGeometry()
   const capacity=THREE.MathUtils.ceilPowerOfTwo(n)
   for(const name of ['position','color']){
    const buffer=new THREE.BufferAttribute(new Float32Array(3*capacity),3)
    cloud.geometry.setAttribute(name,buffer.setUsage(THREE.DynamicDrawUsage))
   }
  }
  const {position,color}=cloud.geometry.attributes
  const shade=new THREE.Color()
  for(let i=0;i<packed.length;i+=3){
   const z=packed[i+1]
   position.setXYZ(i/3,packed[i],z,packed[i+2])
   shade.setHSL(.66-.66*THREE.MathUtils.clamp(z/1.2,0,1),.98,.54)
   color.setXYZ(i/3,shade.r,shade.g,shade.b)
  }
  if(n)for(const attr of [position,color]){
   attr.clearUpdateRanges()
   attr.addUpdateRange(0,packed.length)
   attr.needsUpdate=true
  }
  count.value=n
 }catch{count.value=0}
 cloud.geometry.setDrawRange(0,count.value)
 cloud.visible=count.value>0
 render()
}
function updateFan(){
 if(!fan)return
 const coords=[],colors=[]
 samples.value=0
 try{
  const data=new DataView(bytes(props.layers.fan||'').buffer)
  for(let i=0;i<data.byteLength;){
   const color=new THREE.Color().setRGB(data.getUint8(i)/255,data.getUint8(i+1)/255,data.getUint8(i+2)/255,THREE.SRGBColorSpace)
   const n=data.getUint8(i+3)
   i+=4
   if(n<2||i+n*4>data.byteLength)throw Error()
   let last
   for(let j=0;j<n;j++,i+=4){
    const point=[-data.getInt16(i+2,true)/1000,.03,-data.getInt16(i,true)/1000]
    if(last){
     coords.push(...last,...point)
     colors.push(color.r,color.g,color.b,color.r,color.g,color.b)
    }
    last=point
   }
   samples.value++
  }
 }catch{coords.length=colors.length=samples.value=0}
 positions(fan,coords,colors)
 render()
}
function updateMap(){
 if(!obstacles)return
 const [x,y,a]=props.pose||[]
 const c=Math.cos(a),s=Math.sin(a)
 const grid=props.layers.grid
 const cells=[],line=[]
 if(Number.isFinite(a)){
  if(grid?.hits){
   const {origin,res,w,hits,yaw}=grid
   const dx=origin[0]-x,dy=origin[1]-y
   const left=dx*s-dy*c,back=-dx*c-dy*s
   const ca=Math.cos(yaw-a)*res,sa=Math.sin(yaw-a)*res
   // Occupied cells are a 2D projection. Never infer vertical extent from them.
   for(let i=0;i<hits.length;i++)if(hits[i]===3){
    const u=i%w+.5,v=Math.floor(i/w)+.5
    cells.push(left-sa*u-ca*v,.005,back-ca*u+sa*v)
   }
   obstacles.material.size=res*1.5
  }
  for(const [u,v] of props.path||[])line.push((u-x)*s-(v-y)*c,.025,-(u-x)*c-(v-y)*s)
 }
 positions(obstacles,cells)
 positions(guide,line)
 guide.computeLineDistances()
 render()
}
function updateBest(){
 if(!best)return
 const points=props.layers.trajectory||[]
 const [x,y,a]=props.pose||[]
 const c=Math.cos(a),s=Math.sin(a)
 const vertices=points.map(([u,v],i)=>new THREE.Vector3((u-x)*s-(v-y)*c,props.layers.heights?.[i]??.045,-(u-x)*c-(v-y)*s))
 best.geometry.dispose()
 best.visible=vertices.length>1&&Number.isFinite(a)
 best.geometry=best.visible?new THREE.TubeGeometry(new THREE.CatmullRomCurve3(vertices),vertices.length*2,.023,6,false):new THREE.BufferGeometry()
 render()
}
watchVisible(()=>props.layers.cloud?.data,updateCloud)
watchVisible(()=>props.layers.fan,updateFan)
watchVisible(()=>[props.layers.trajectory,props.pose],updateBest)
watchVisible(()=>[props.layers.grid,props.path,props.pose],updateMap)
onMounted(()=>{
 const el=canvas.value
 try{renderer=new THREE.WebGLRenderer({canvas:el,antialias:true})}
 catch{error.value='浏览器未启用 WebGL，二维图仍可使用';return}
 renderer.setPixelRatio(Math.min(2,devicePixelRatio))
 scene=new THREE.Scene()
 debug=scanScene(scene)
 if(props.visible)debug.cylinders(props.layers.cylinders)
 debug.toggle('inflated',false)
 camera=new THREE.PerspectiveCamera(56,1,.025,50)
 controls=new OrbitControls(camera,el)
 controls.enablePan=false
 controls.minDistance=.65
 controls.maxDistance=10
 controls.maxPolarAngle=Math.PI/2-.02
 controls.addEventListener('change',render)
 controls.addEventListener('end',rememberCamera)
 const grid=new THREE.GridHelper(6,12,0x39546f,0x22384e)
 grid.position.y=-.035
 scene.add(grid)
 cloud=new THREE.Points(new THREE.BufferGeometry(),new THREE.PointsMaterial({vertexColors:true,size:.072}))
 cloud.frustumCulled=false // Local cloud changes bounds every frame.
 obstacles=new THREE.Points(new THREE.BufferGeometry(),new THREE.PointsMaterial({color:0xff3049,transparent:true,opacity:.78,depthWrite:false}))
 guide=new THREE.Line(new THREE.BufferGeometry(),new THREE.LineDashedMaterial({color:0x80b7ff,dashSize:.11,gapSize:.06}))
 fan=new THREE.LineSegments(new THREE.BufferGeometry(),new THREE.LineBasicMaterial({vertexColors:true,depthTest:false,transparent:true,opacity:.92}))
 fan.renderOrder=2
 best=new THREE.Mesh(new THREE.BufferGeometry(),new THREE.MeshBasicMaterial({color:0xffffff,transparent:true,depthTest:false}))
 best.renderOrder=3
 const axes=new THREE.AxesHelper(.42)
 axes.setRotationFromMatrix(new THREE.Matrix4().makeBasis(new THREE.Vector3(0,0,-1),new THREE.Vector3(-1,0,0),new THREE.Vector3(0,1,0)))
 scene.add(cloud,fan,best,guide,obstacles,axes)
 const outline=new THREE.LineLoop(new THREE.BufferGeometry(),new THREE.LineBasicMaterial({color:0x9be7ff}))
 positions(outline,[-.306,0,-.485,.306,0,-.485,.306,0,.476,-.306,0,.476])
 const arrow=new THREE.Mesh(new THREE.ConeGeometry(.095,.29,3),new THREE.MeshBasicMaterial({color:0x92ecff}))
 arrow.rotation.x=-Math.PI/2
 arrow.position.y=.07
 scene.add(outline,arrow)
 watch(darkView,dark=>{
  renderer.setClearColor(viewBackground.value)
  guide.material.color.setHex(dark?0x80b7ff:0x2264c9)
  best.material.color.setHex(dark?0x40ffd1:0x008870)
  render()
 },{immediate:true})
 resize=new ResizeObserver(()=>{
  sizeDirty=true
  render()
 })
 resize.observe(el)
 let saved
 try{saved=JSON.parse(sessionStorage.getItem(cameraKey))}catch{}
 setView(saved)
 if(!props.visible)return
 updateCloud();updateFan();updateMap();updateBest()
 for(const key of ['occupied','inflated','attempts'])updateOverlay(key,props.layers[key])
})
onBeforeUnmount(()=>{
 if(drawFrame!==null)cancelAnimationFrame(drawFrame)
 resize?.disconnect()
 controls?.removeEventListener('end',rememberCamera)
 controls?.dispose()
 debug?.dispose()
 scene?.traverse(o=>{o.geometry?.dispose();o.material?.dispose()})
 renderer?.dispose()
})
</script>
<template>
 <section class="local-planner" aria-label="三维局部规划">
  <div class="plot">
   <canvas ref="canvas" :aria-label="scan?'三维点云与 SCAN 轨迹':planner==='MPPI'?'三维点云与 MPPI 候选轨迹':'三维点云与局部轨迹'" title="拖动旋转，滚轮缩放"/>
   <div v-if="error||(state?.connected&&!count&&!totals.occupied)" class="notice">{{error||(!pose?'等待定位':'等待三维点云')}}</div>
   <div class="legend">低 <i/> 高 <span>■ 障碍投影</span></div>
  </div>
  <footer v-if="count||totals.occupied||scan">
   <div v-if="scan" class="scan-switches">
    <button v-if="layers.cylinders" type="button" :aria-pressed="overlays.cylinders"
     :title="'半径 '+(layers.cylinders.radius*100).toFixed(1)+' cm，球心为实际查询点'"
     :class="{clear:layers.cylinders.hits.every(v=>v===0)}" @click="toggle('cylinders')">双圆柱 · 前{{collisionLabel(layers.cylinders.hits[0])}} / 后{{collisionLabel(layers.cylinders.hits[1])}}</button>
    <button v-for="(label,key) in {occupied:'占用',inflated:'膨胀',search:'A* 搜索',trials:'候选'}" :key="key"
     type="button" :class="key" :aria-pressed="overlays[key]" @click="toggle(key)">{{label}} {{totals[key]??(key==='search'?stats.nodes:stats.candidates)}}</button>
   </div>
   <div v-if="count">{{count.toLocaleString()}} 点<template v-if="scan&&layers.trajectory"> · B 样条</template><template v-else-if="samples"> · {{samples}} 条候选</template></div>
   <details><summary>图例</summary>
   <div v-if="scan&&layers.attempts?.length" class="trace-key">紫点 搜索 · 青线 绕行 {{stats.branches}} · 黄线 初始 · 绿线 候选 · 粉线 优化失败 {{stats.rejected}} · 白线 最终</div>
   <div v-else-if="samples"><em>低代价</em> → <strong>高代价</strong> · <b>碰撞</b> · 白线为最优轨迹</div>
   <div v-else>蓝虚线 全局路径 · 白线 局部轨迹 · 网格 0.5 m</div>
   </details>
  </footer>
 </section>
</template>
<style scoped>
.platform .local-planner{border:none;border-radius:0;position:relative;display:grid;grid-template-rows:minmax(0,1fr) auto;min-height:0;min-width:0;background:var(--view-bg);color:var(--view-ink);overflow:hidden}
footer{background:var(--view-bg);font-size:12px}
em{color:#66edb2;font-style:normal}
footer details{margin-left:auto}
footer summary{cursor:pointer}
footer details[open],.scan-switches{flex-basis:100%}
footer{display:flex;align-items:center;flex-wrap:wrap;padding:5px 12px;color:var(--view-muted);line-height:1.7;font-variant-numeric:tabular-nums}
.scan-switches{display:flex;gap:5px;flex-wrap:wrap;margin-bottom:4px}
.scan-switches button{color:#ff8096;border:1px solid currentColor;background:#112940;font:inherit;border-radius:5px;padding:1px 6px;cursor:pointer}
.scan-switches button.inflated{color:#ffb464}
.scan-switches button.search{color:#d3a1ff}
.scan-switches button.trials,.scan-switches button.clear{color:#72edb1}
.scan-switches button[aria-pressed=false]{opacity:.55;text-decoration:line-through}
.trace-key{font-size:11px}
footer b{color:#ff5ffb}strong{color:#ff7562}
.plot{position:relative;display:grid;place-items:center;min-height:0}
canvas{position:absolute;inset:0;width:100%;height:100%;cursor:grab}
.notice,.legend{position:absolute;pointer-events:none;background:var(--view-tool);color:var(--view-ink);font-size:12px;padding:6px 10px;border-radius:6px}
.notice{top:54px}
.legend{left:14px;bottom:14px;white-space:nowrap}
.legend span{margin-left:8px;color:#ff697b}
.legend i{display:inline-block;width:72px;height:5px;vertical-align:middle;background:linear-gradient(90deg,#416fff,cyan,lime,yellow,#ff3624)}
</style>
