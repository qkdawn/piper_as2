"use strict";
if(window.walkMap) initPlanner(window.walkMap);
else document.querySelectorAll("input,button").forEach(el=>el.disabled=true);

function initPlanner(map){
  const $=id=>document.getElementById(id), canvas=$("map"), ctx=canvas.getContext("2d");
  const {width:w,height:h,resolution:r,pixels}=map, {body,angle,headings}=WalkPlan;
  const example=map.version==="94b751297c79c6004d5a79c9e0dd1e6f95382db7851933f02f64084edac89abb";
  let p, route, points, drag, view, full=!example, active, sample;
  $("version").textContent=map.version.slice(0,8)+" · "+r*100+" cm/格";
  function choose(key){
    active=key;
    for(const k of ["start","goal"]) $(k).setAttribute("aria-pressed",String(key===k));
  }
  function rebuild(){
    p=WalkPlan.create(map,+$("pad").value/100);
    $("margin").textContent=$("pad").value+" cm";
    $("stats").textContent=p.count.filter(Boolean).length+" 个可选中心 / "+pixels.filter(v=>v===254).length+" 个空闲格。未知和地图外禁止通行。";
    plan();
  }
  function reset(){
    sample=example;
    points={start:{i:example?7044:-1,a:null},goal:{i:example?9847:-1,a:null}};
    $("pad").value=3;
    choose(example?"goal":"start");
    rebuild();
  }
  function plan(){
    const {start,goal}=points;
    $("source").textContent=(sample?"示例起终点":"手动选点")+" · 无实时定位";
    let error="";
    for(const k of ["start","goal"]){
      const {i,a}=points[k], name=k==="start"?"起点":"终点";
      $(k).querySelector("output").textContent=i<0?"待选择":
        p.world(i).map(v=>v.toFixed(3)).join(", ")+" · "+(a===null?"自动":a*360/headings+"°");
      if(error) continue;
      if(i<0) error="请选择"+name;
      else if(pixels[i]!==254) error=name+(pixels[i]===127?"在未知区":"在障碍物上");
      else if(!p.count[i]) error=name+"在膨胀禁区，机体空间不足";
      else if(a!==null&&!p.fits(i,a)) error=name+"朝向受阻，请单击自动选朝向";
    }
    route=error?{path:[]}:p.search(start.i,goal.i,start.a,goal.a);
    const n=route.path.length;
    $("result").textContent=n?route.length.toFixed(2)+" m · "+n+" 个位姿 · "+
      route.path.filter((v,j)=>j&&route.path[j-1].i===v.i).length+" 步转向":error||"起终点不连通，未找到可行路径";
    $("result").className=n?"":"error";
    $("save").disabled=!n;
    $("step").disabled=n<2;
    $("step").max=Math.max(0,n-1);
    $("step").value=0;
    draw();
  }
  function draw(){
    document.querySelector(".legend").classList.toggle("plain",!$("inflate").checked);
    const W=canvas.clientWidth,H=canvas.clientHeight,d=devicePixelRatio;
    canvas.width=W*d;canvas.height=H*d;ctx.scale(d,d);
    const cx=full?w/2:46,cy=full?h/2:85;
    const s=full?Math.min((W-16)/w,(H-16)/h):Math.min(W/42,H/58);
    const ox=W/2-cx*s,oy=H/2+cy*s;
    view={ox,oy,s};
    $("zoom").textContent=full?"放大路径":"查看全图";
    $("zoom").disabled=!example;
    ctx.fillStyle="#edf1f5";ctx.fillRect(0,0,W,H);
    const screen=i=>[(i%w+.5)*s+ox,oy-(Math.floor(i/w)+.5)*s];
    for(let i=0;i<pixels.length;i++){
      const [x,y]=screen(i);
      ctx.fillStyle=pixels[i]===0?"#35475a":pixels[i]===127?"#d8dfe6":
        !$("inflate").checked?"#fff":p.count[i]?"#76d8c7":"#f3cf92";
      ctx.fillRect(Math.round(x-s/2),Math.round(y-s/2),Math.round(x+s/2)-Math.round(x-s/2),Math.round(y+s/2)-Math.round(y-s/2));
    }
    const path=route.path, j=+$("step").value, pose=path[j];
    $("pose").textContent=pose?(j+1)+" / "+path.length+" · "+pose.a*360/headings+"°":"—";
    if(pose){
      ctx.beginPath();
      for(const v of path) ctx.lineTo(...screen(v.i));
      ctx.lineJoin="round";
      for(const [color,width] of [["white",7],["#124ede",4]]){
        ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke();
      }
    }
    function outline(i,a){
      ctx.save();ctx.translate(...screen(i));ctx.rotate(-a*angle);
      const unit=s/r;
      ctx.strokeStyle="#09294b";ctx.lineWidth=2;
      for(const m of [0,p.pad]){
        if(m)ctx.setLineDash([4,3]);
        ctx.strokeRect(-(body.rear+m)*unit,-(body.halfWidth+m)*unit,
          (body.rear+body.front+2*m)*unit,2*(body.halfWidth+m)*unit);
      }
      ctx.setLineDash([]);ctx.beginPath();ctx.moveTo(.12*unit,0);ctx.lineTo(.3*unit,0);
      ctx.lineTo(.23*unit,-.05*unit);ctx.moveTo(.3*unit,0);ctx.lineTo(.23*unit,.05*unit);ctx.stroke();
      ctx.restore();
    }
    if($("shape").checked&&pose&&!drag) outline(pose.i,pose.a);
    if(drag&&drag.a!==null) outline(drag.i,drag.a);
    for(const [k,color,label] of [["start","#008265","起"],["goal","#c44714","终"]]){
      if(points[k].i<0)continue;
      const [x,y]=screen(points[k].i);
      ctx.beginPath();ctx.arc(x,y,11,0,Math.PI*2);ctx.fillStyle=color;ctx.fill();
      ctx.strokeStyle="white";ctx.lineWidth=2;ctx.stroke();
      ctx.fillStyle="white";ctx.textAlign="center";ctx.font="bold 12px sans-serif";ctx.fillText(label,x,y+4);
    }
    if(pose&&j&&j<path.length-1){
      ctx.beginPath();ctx.arc(...screen(pose.i),5,0,Math.PI*2);ctx.fillStyle="#09294b";ctx.fill();
    }
    ctx.fillStyle="#162b43dd";ctx.fillRect(10,H-45,Math.max(76,.25*s/r+22),35);
    ctx.fillStyle="white";ctx.fillRect(20,H-19,.25*s/r,2);ctx.font="12px sans-serif";ctx.textAlign="left";ctx.fillText("25 cm",20,H-25);
  }
  canvas.onpointerdown=e=>{
    if(!e.isPrimary||e.button!==0)return;
    const {ox,oy,s}=view, i=p.cell(Math.floor((e.offsetX-ox)/s),Math.floor((oy-e.offsetY)/s));
    if(i<0)return;
    canvas.setPointerCapture(e.pointerId);
    drag={i,a:null,x:e.clientX,y:e.clientY,id:e.pointerId};
  };
  canvas.onpointermove=e=>{
    if(drag?.id!==e.pointerId)return;
    const x=e.clientX-drag.x,y=drag.y-e.clientY;
    drag.a=Math.hypot(x,y)<8?null:(Math.round(Math.atan2(y,x)/angle)+headings)%headings;
    draw();
  };
  canvas.onpointercancel=()=>{drag=null;draw();};
  canvas.onpointerup=e=>{
    if(drag?.id!==e.pointerId)return;
    canvas.onpointermove(e);
    const {i,a}=drag;
    drag=null;sample=false;
    points[active]={i,a};
    if(active==="start"&&p.poses(i,a).length)choose("goal");
    plan();
  };
  for(const k of ["start","goal"])$(k).onclick=()=>choose(k);
  $("zoom").onclick=()=>{full=!full;draw();};
  $("pad").oninput=rebuild;
  for(const k of ["step","inflate","shape"])$(k).oninput=draw;
  $("reset").onclick=()=>{full=!example;reset();};
  $("save").onclick=()=>{
    if(!route.path.length)return;
    const data={offline_only:true,map_sha256:map.version,frame:"map",resolution:r,origin:map.origin,
      body_m:body,margin_m:p.pad,length_m:route.length,poses:route.path.map(({xy,yaw})=>({xy_m:xy,yaw_rad:yaw}))};
    const a=document.createElement("a");
    a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
    a.download="as2-offline-"+map.version.slice(0,8)+".json";a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  };
  reset();
  new ResizeObserver(draw).observe(canvas);
}
