// Copyright (c) 2011-2020, Markus Schütz. See ../../entries/public/Potree-LICENSE.txt.
// Adapted from Potree b58a590ed6f1d2d19378f381149539b57f88416f:
// src/materials/shaders/{pointcloud.vs,pointcloud.fs,edl.fs} and viewer/HQSplatRenderer.
// EDL originally by Christian Boucheny (CloudCompare). Native XYZ has no
// visibleNodes tree. Use projected spacing and read depth directly on WebGL2.
import * as T from 'three'
import {FullScreenQuad} from 'three/addons/postprocessing/Pass.js'

const depthGLSL=`
  uniform sampler2D surface;
  uniform vec2 nearFar;
  uniform bool ortho;
  float distanceAt(vec2 uv){
    float z=texture2D(surface,uv).x;
    float n=nearFar.x, f=nearFar.y;
    return ortho ? mix(n,f,z) : n*f/mix(f,n,z);
  }
`

export function splatMaterial(){
  return new T.ShaderMaterial({
    vertexColors:true,
    uniforms:{spacing:{value:0},pixelRatio:{value:1},resolution:{value:new T.Vector2()},
      ceiling:{value:Infinity},weighted:{value:false},surface:{value:null},
      nearFar:{value:new T.Vector2()},ortho:{value:false}},
    vertexShader:`
      uniform float spacing, pixelRatio, ceiling;
      uniform vec2 resolution;
      varying vec3 tint;
      varying float depth;
      void main(){
        vec4 p=modelViewMatrix*vec4(position,1.);
        gl_Position=projectionMatrix*p;
        if(position.z>ceiling)gl_Position=vec4(0.,0.,2.,1.);
        float projFactor=.5*resolution.y*projectionMatrix[1][1]/gl_Position.w;
        gl_PointSize=clamp(spacing*projFactor,2.2*pixelRatio,12.*pixelRatio);
        tint=color;
        depth=-p.z;
      }`,
    fragmentShader:`
      ${depthGLSL}
      uniform vec2 resolution;
      uniform bool weighted;
      uniform float spacing;
      varying vec3 tint;
      varying float depth;
      void main(){
        float r=2.*length(gl_PointCoord-.5);
        if(r>1.)discard;
        float weight=1.;
        if(weighted){
          if(depth>distanceAt(gl_FragCoord.xy/resolution)+spacing*.5)discard;
          weight=pow(max(0.,1.-r),1.5);
        }
        gl_FragColor=vec4(tint*weight,weight);
        #include <colorspace_fragment>
      }`
  })
}

// Keep the nearest depth separate from accumulated colour. Never mix a
// hidden wall into the foreground, or shade the grid and mission overlays.
export function cloudPass(renderer,scene,points){
  const size=new T.Vector2()
  const nearest={minFilter:T.NearestFilter,magFilter:T.NearestFilter}
  const target=new T.WebGLRenderTarget(1,1,{...nearest,depthTexture:new T.DepthTexture(1,1)})
  const sums=renderer.extensions.has('EXT_color_buffer_float')?
    new T.WebGLRenderTarget(1,1,{...nearest,type:T.HalfFloatType,depthBuffer:false}):null
  const mat=points.material,u=mat.uniforms
  const post=new T.ShaderMaterial({
    uniforms:{...u,base:{value:target.texture},sums:{value:null},surface:{value:target.depthTexture},
      blendSplats:{value:false},edl:{value:true}},
    vertexShader:`
      varying vec2 vUv;
      void main(){vUv=uv;gl_Position=vec4(position.xy,0.,1.);}`,
    fragmentShader:`
      ${depthGLSL}
      varying vec2 vUv;
      uniform sampler2D base,sums;
      uniform bool blendSplats,edl;
      uniform vec2 resolution;
      uniform float pixelRatio;
      float response(float depth,float radius){
        vec2 uvRadius=radius*pixelRatio/resolution;
        float sum=0.;
        for(int i=0;i<8;i++){
          float a=float(i)*.7853981634;
          vec2 p=vUv+uvRadius*vec2(cos(a),sin(a));
          float neighbourDepth=log2(distanceAt(p));
          sum+=max(0.,depth-neighbourDepth);
        }
        return sum/8.;
      }
      void main(){
        float z=texture2D(surface,vUv).x;
        if(z>=1.)discard;
        vec3 color=texture2D(base,vUv).rgb;
        if(blendSplats){
          vec4 c=texture2D(sums,vUv);
          if(c.a>0.)color=c.rgb/c.a;
        }
        if(edl){
          float depth=log2(distanceAt(vUv));
          float res=.75*response(depth,1.)+.25*response(depth,3.);
          color*=max(.12,exp(-res*300.*.65));
        }
        gl_FragColor=vec4(color,1.);
        gl_FragDepth=z;
        #include <colorspace_fragment>
      }`
  })
  const quad=new FullScreenQuad(post)
  function draw(camera,enhanced){
    renderer.getDrawingBufferSize(size)
    target.setSize(size.x,size.y)
    u.resolution.value.copy(size)
    u.pixelRatio.value=renderer.getPixelRatio()
    u.nearFar.value.set(camera.near,camera.far)
    u.ortho.value=!!camera.isOrthographicCamera
    renderer.setRenderTarget(target)
    renderer.render(scene,camera)
    const blend=!!(enhanced&&sums&&points.visible)
    if(blend){
      sums.setSize(size.x,size.y)
      renderer.setRenderTarget(sums)
      const color=renderer.getClearColor(new T.Color()),alpha=renderer.getClearAlpha()
      renderer.setClearColor(0,0)
      u.weighted.value=true
      u.surface.value=target.depthTexture
      mat.blending=T.AdditiveBlending
      mat.transparent=mat.premultipliedAlpha=true
      renderer.render(scene,camera)
      mat.transparent=mat.premultipliedAlpha=false
      mat.blending=T.NormalBlending
      u.weighted.value=false
      u.surface.value=null
      renderer.setClearColor(color,alpha)
    }
    post.uniforms.edl.value=enhanced
    post.uniforms.blendSplats.value=blend
    post.uniforms.sums.value=blend?sums.texture:null
    renderer.setRenderTarget(null)
    quad.render(renderer)
  }
  return {draw,dispose(){
    target.dispose()
    sums?.dispose()
    post.dispose()
    quad.dispose()
  }}
}
