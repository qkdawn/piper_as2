"use strict";
// World coordinates in metres, +X forward at zero yaw, positive yaw CCW.
// Outward-rounded AS2 standing mesh bounds relative to base_link.
const WalkPlan = (() => {
  const {aStar} = typeof module==="undefined" ? globalThis.ngraphPath
    : require("../../.cache/sensors/assets/node_modules/ngraph.path");
  const body = {front:.335, rear:.380, halfWidth:.190};
  const headings = 32, angle = 2*Math.PI/headings;
  const directions = [[0,1],[0,-1],[1,0],[-1,0],[1,1],[-1,1],[1,-1],[-1,-1]];
  const wrap = h => (h+headings)%headings;

  // SAT for the Minkowski sum of a box and a straight translation against a grid cell.
  // The fifth axis (normal to translation) also handles diagonal corner grazing.
  function kernel(a, pad, r, dx=0, dy=0) {
    const c=Math.cos(a), s=Math.sin(a), off=(body.front-body.rear)/2;
    const L=(body.front+body.rear)/2+pad, W=body.halfWidth+pad;
    const axes=[[1,0],[0,1],[c,s],[-s,c]];
    if(dx||dy) axes.push([-dy,dx]);
    const tests=axes.map(([u,v])=>[u,v, L*Math.abs(c*u+s*v)+W*Math.abs(c*v-s*u)
      +r/2*(Math.abs(u)+Math.abs(v)+Math.abs(u*dx+v*dy))+1e-9]);
    const k=Math.ceil((Math.hypot(L,W)+Math.abs(off))/r)+2, out=[];
    for(let y=-k;y<=k;y++) for(let x=-k;x<=k;x++){
      const X=(x-dx/2)*r-off*c,Y=(y-dy/2)*r-off*s;
      if(tests.every(([u,v,d])=>Math.abs(X*u+Y*v)<=d)) out.push([x,y]);
    }
    // Checking the edge first prunes most blocked centres.
    return out.sort(([x,y],[u,v])=>u*u+v*v-x*x-y*y);
  }

  function rotation(h,pad,r) {
    // For each angular subinterval cover the furthest corner's arc at its midpoint.
    const steps=12, radius=Math.hypot(body.rear+pad,body.halfWidth+pad);
    const extra=radius*angle/(2*steps);
    const offsets=new Map();
    for(let i=0;i<steps;i++){
      for(const p of kernel((h+(i+.5)/steps)*angle,pad+extra,r)) offsets.set(p.join(),p);
    }
    return [...offsets.values()];
  }

  function create(map,pad) {
    const {width:w,height:h,resolution:r,origin,pixels}=map, n=w*h;
    if(!Number.isFinite(pad)||pad<0||pad>.15||!(r>=.025&&r<=.10)||
        !Number.isInteger(w)||!Number.isInteger(h)||w<1||h<1||n>100000||pixels.length!==n)
      throw Error('无效的地图或轮廓参数');
    const cell=(x,y)=>x<0||y<0||x>=w||y>=h?-1:y*w+x;
    const xy=i=>[i%w,Math.floor(i/w)];
    const world=i=>xy(i).map((v,j)=>origin[j]+(v+.5)*r);
    const contains=(x,y,offsets)=>{
      for(const [u,v] of offsets) if(pixels[cell(x+u,y+v)]!==254) return false;
      return true;
    };
    const permitted=new Uint8Array(n*headings), count=new Uint8Array(n);
    const candidates=[];
    for(let i=0;i<n;i++) if(pixels[i]===254) candidates.push(i);
    for(let a=0;a<headings;a++){
      const mask=kernel(a*angle,pad,r);
      for(const i of candidates){
        if(contains(i%w,Math.floor(i/w),mask)){permitted[a*n+i]=1;count[i]++;}
      }
    }
    const sweeps=new Map();
    function fits(i,a){return i>=0&&i<n&&a>=0&&a<headings&&!!permitted[a*n+i];}
    function poses(i,heading){
      if(heading!=null) return fits(i,heading)?[heading*n+i]:[];
      const out=[];
      for(let a=0;a<headings;a++) if(fits(i,a)) out.push(a*n+i);
      return out;
    }
    const edges = new Map();
    function neighbors(id) {
      if(edges.has(id)) return edges.get(id);
      const i=id%n, a=Math.floor(id/n), [x,y]=xy(i), moves=[];
      for(const [dx,dy] of directions){
        const j=cell(x+dx,y+dy);
        if(!fits(j,a)) continue;
        const key=[a,dx,dy].join();
        if(!sweeps.has(key)) sweeps.set(key,kernel(a*angle,pad,r,dx,dy));
        if(contains(x,y,sweeps.get(key))) moves.push([a*n+j,r*Math.hypot(dx,dy)]);
      }
      for(const da of [-1,1]){
        const b=wrap(a+da);
        if(!fits(i,b)) continue;
        const turn=da===1?a:b;
        if(!sweeps.has(turn)) sweeps.set(turn,rotation(turn,pad,r));
        if(contains(x,y,sweeps.get(turn))) moves.push([b*n+i,.30*angle]);
      }
      edges.set(id,moves);
      return moves;
    }
    function search(start,goal=null,from=null,to=null){
      const starts=poses(start,from), reached=new Uint8Array(n);
      if(!starts.length || (goal!==null&&!poses(goal,to).length)) return {path:[],reached};
      // Virtual endpoints allow any valid start/end heading without building a 3.2M-node graph.
      const source={id:-1}, sink={id:-2}, [gx,gy]=goal===null?[0,0]:xy(goal);
      const graph={
        getNode:id=>id===source.id?source:sink,
        forEachLinkedNode(id,visit){
          if(id===source.id) return starts.forEach(k=>visit({id:k},0));
          reached[id%n]=1;
          if(id%n===goal&&(to==null||Math.floor(id/n)===to)) return visit(sink,0);
          for(const [k,cost] of neighbors(id)) visit({id:k},cost);
        }
      };
      const nodes=aStar(graph,{
        distance:(_,__,cost)=>cost,
        heuristic:({id})=>id<0||goal===null?0:Math.hypot(gx-id%w,gy-Math.floor(id%n/w))*r
      }).find(source.id,sink.id);
      if(!nodes.length) return {path:[],reached};
      let length=0,cost=0;
      const path=nodes.slice(1,-1).reverse().map(({id},j,route)=>{
        const i=id%n,a=Math.floor(id/n);
        if(j){
          const prev=route[j-1].id;
          const step=neighbors(prev).find(([next])=>next===id)[1];
          cost+=step;
          if(prev%n!==i) length+=step;
        }
        return {i,a,xy:world(i),yaw:a*angle};
      });
      return {path,length,cost,reached};
    }
    return {count,cell,xy,world,poses,fits,neighbors,search,pad,n};
  }
  return {create,kernel,rotation,body,angle,headings};
})();
if(typeof module!=="undefined") module.exports=WalkPlan;

// Ideal planar kinematics with bounded proportional position/yaw feedback.
// Follow individual verified edges so the controller never cuts a corner.
function walkTracker(planner,path){
  if(!path.length)throw Error("没有路径");
  const states=path.map(({i,a})=>{
    if(!Number.isInteger(i)||!Number.isInteger(a)||!planner.fits(i,a))throw Error("无效位姿");
    return {xy:planner.world(i),yaw:a*WalkPlan.angle,id:a*planner.n+i};
  });
  for(let i=1;i<states.length;i++){
    if(!planner.neighbors(states[i-1].id).some(([id])=>id===states[i].id))
      throw Error("路径扫掠检查失败");
  }
  const wrap=a=>Math.atan2(Math.sin(a),Math.cos(a));
  let index=0,xy=states[0].xy.slice(),yaw=states[0].yaw,distance=0,phase=0,elapsed=0;
  function snapshot(){
    return {index,xy:xy.slice(),yaw,distance,phase,elapsed,done:index===states.length-1};
  }
  function tick(dt){
    if(!(dt>0&&dt<=.05))throw Error("无效步长");
    if(index===states.length-1)return snapshot();
    const target=states[index+1];
    const dx=target.xy[0]-xy[0],dy=target.xy[1]-xy[1],da=wrap(target.yaw-yaw);
    const d=Math.hypot(dx,dy),a=Math.abs(da);
    const step=Math.min(d,dt*Math.min(.22,12*d+.08));
    const turn=Math.min(a,dt*Math.min(.85,8*a+.15));
    if(d){xy[0]+=step*dx/d;xy[1]+=step*dy/d;}
    yaw=wrap(yaw+turn*Math.sign(da));
    elapsed+=dt;
    distance+=step;
    phase+=(step+.3*turn)*Math.PI*2/.28;
    if(step===d&&turn===a){
      xy=target.xy.slice();yaw=target.yaw;index++;
    }
    return snapshot();
  }
  return {snapshot,tick};
}
if(typeof module!=="undefined")module.exports.walkTracker=walkTracker;
