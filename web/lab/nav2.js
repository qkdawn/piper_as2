// Pure consumer of local ROS artifacts. Only a planning request leaves this view.
export function nav2(command){
  const el=id=>document.getElementById(id)
  const map=el('rosMap'),ctx=map.getContext('2d')
  let data,point,allowed=false,pending=false,lastId
  function update(active=allowed){
    allowed=active
    el('rosPlan').disabled=!active||!point||!data?.available||data.running
  }
  function paint(){
    const {grid:g,preview:p}=data
    const scale=5
    map.width=g.width*scale;map.height=g.height*scale
    const xy=([x,y])=>[(x-g.origin[0])/g.resolution*scale,map.height-(y-g.origin[1])/g.resolution*scale]
    const bytes=atob(g.pixels)
    for(let i=0;i<bytes.length;i++){
      ctx.fillStyle=({0:'#1d3654',205:'#b9cbde',254:'#f0f5fc'})[bytes.charCodeAt(i)]
      ctx.fillRect((i%g.width)*scale,Math.floor(i/g.width)*scale,scale,scale)
    }
    function mark(p,color,r){
      ctx.beginPath();ctx.arc(...xy(p),r,0,Math.PI*2);ctx.fillStyle=color;ctx.fill()
    }
    if(p){
      ctx.beginPath()
      for(const a of p.points_m)ctx.lineTo(...xy(a))
      ctx.strokeStyle='#2562db';ctx.lineWidth=5;ctx.stroke()
      mark(p.amcl,'#134abb',10)
      mark(p.goal,'#018569',10)
    }
    if(point)mark(point,'#db6c29',9)
    el('rosPoint').textContent=point?point.map(v=>v.toFixed(2)).join(', ')+' m':'点击空闲栅格选点'
  }
  async function refresh(){
    if(pending)return
    pending=true
    try{
      const response=await fetch('/api/lab/nav2',{signal:AbortSignal.timeout(3500)})
      data=await response.json()
      const plan=data.preview
      const result=plan?'上次成功 · NavFn '+plan.points_m.length+' 点 · AMCL 更新 '+plan.pose_updates+' 次':'暂无路径'
      el('rosStatus').textContent=data.running?'正在本机运行 AMCL 和 Nav2，冷启动需要几分钟。'+result:
        data.error?data.error+'　'+result:result
      map.hidden=!data.available
      if(data.available){
        const id=data.grid.id
        if(lastId!==id)point=null
        lastId=id
        paint()
      }
    }catch{
      data=null;map.hidden=true
      el('rosStatus').textContent='读取地图失败'
    }finally{pending=false;update()}
  }
  map.onclick=e=>{
    if(!data?.available||data.running)return
    const g=data.grid,r=map.getBoundingClientRect()
    const i=Math.floor(g.width*(e.clientX-r.left)/r.width)
    const j=Math.floor(g.height*(e.clientY-r.top)/r.height)
    if(atob(g.pixels).charCodeAt(j*g.width+i)!==254){
      point=null;update();el('rosPoint').textContent='请选择空闲栅格';return
    }
    point=[g.origin[0]+(i+.5)*g.resolution,g.origin[1]+(g.height-1-j+.5)*g.resolution]
    paint();update()
  }
  el('rosPlan').onclick=()=>{
    command('nav_preview',{map_id:data.grid.id,x:point[0],y:point[1],yaw:el('rosYaw').valueAsNumber})
    setTimeout(refresh,300)
  }
  refresh()
  setInterval(refresh,2500)
  return {update}
}
