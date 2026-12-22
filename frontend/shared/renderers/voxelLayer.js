import * as T from 'three'

export const voxelColors=['#437ab4','#50adcf','#52d4ca','#8ad8af','#c7df91','#f4da84','#f5af68','#eb7957']

// Limit the influence of isolated returns on the height colours only. All
// occupied cells, including the extremes, are still drawn at the wire resolution.
function heightRange(xyz,step){
  const count=xyz.length/3,n=Math.min(count,8192)
  const z=new Float32Array(n)
  for(let i=0;i<n;i++)z[i]=xyz[3*Math.floor(i*count/n)+2]
  z.sort()
  const trim=Math.floor(n*.01),low=z[trim],high=z[n-1-trim]
  return low<high?[low,high]:[low-step/2,high+step/2]
}

export function voxelLayer(scene){
  const geometry=new T.InstancedBufferGeometry().copy(new T.BoxGeometry())
  const cellSize={value:0},heights={value:new T.Vector2()},ceiling={value:Infinity}
  const material=new T.ShaderMaterial({
    uniforms:{cellSize,heights,ceiling,ramp:{value:voxelColors.map(c=>new T.Color(c))}},
    vertexShader:`
      attribute vec3 cellCenter;
      uniform float cellSize, ceiling;
      uniform vec2 heights;
      uniform vec3 ramp[8];
      varying vec2 faceUV;
      varying vec3 tint;
      void main(){
        // Slice by whole cells so the top of the last visible layer stays closed.
        if(cellCenter.z>ceiling){gl_Position=vec4(0.,0.,2.,1.);return;}
        vec3 p=cellCenter+position*cellSize;
        gl_Position=projectionMatrix*modelViewMatrix*vec4(p,1.);
        faceUV=uv;
        float h=7.*clamp((cellCenter.z-heights.x)/(heights.y-heights.x),0.,1.);
        int i=min(6,int(h));
        float light=.86+dot(normal,vec3(-.11,-.06,.145));
        tint=mix(ramp[i],ramp[i+1],h-float(i))*light*light;
      }`,
    fragmentShader:`
      varying vec2 faceUV;
      varying vec3 tint;
      void main(){
        // Fade the edge at subpixel sizes without leaving gaps between cubes.
        vec2 width=max(fwidth(faceUV),vec2(.0001));
        vec2 d=min(faceUV,1.-faceUV)/width;
        float line=1.-smoothstep(.05,1.04,min(d.x,d.y));
        float shade=1.-.59*line*(1.-smoothstep(.105,.50,max(width.x,width.y)));
        gl_FragColor=vec4(tint*shade*shade,1.);
        #include <colorspace_fragment>
      }`
  })
  const mesh=new T.Mesh(geometry,material)
  mesh.frustumCulled=false
  mesh.visible=false
  scene.add(mesh)
  function paint(xyz,step,offset=0){
    mesh.visible=step>0&&!!xyz?.length
    geometry.instanceCount=mesh.visible?xyz.length/3:0
    if(!mesh.visible)return
    let centers=geometry.getAttribute('cellCenter')
    if(!centers||centers.array.length<xyz.length){
      if(centers)geometry.dispose()
      const capacity=3*2**Math.ceil(Math.log2(geometry.instanceCount))
      centers=new T.InstancedBufferAttribute(new Float32Array(capacity),3)
      centers.setUsage(T.DynamicDrawUsage)
      centers.onUpload(()=>centers.clearUpdateRanges())
      geometry.setAttribute('cellCenter',centers)
      offset=0
    }
    centers.array.set(xyz.subarray(offset),offset)
    // Several scans can arrive before the next draw. Keep all pending components.
    const start=Math.min(offset,centers.updateRanges[0]?.start??offset)
    centers.clearUpdateRanges()
    centers.addUpdateRange(start,xyz.length-start)
    centers.needsUpdate=true
    cellSize.value=step
    heights.value.fromArray(heightRange(xyz,step))
  }
  return {paint,show(visible){mesh.visible=visible&&geometry.instanceCount>0},cut(z){ceiling.value=z??Infinity}}
}
