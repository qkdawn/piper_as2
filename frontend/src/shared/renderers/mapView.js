// Both grid formats store rows from the bottom up. Only the camera uses
// the open floor bounds so isolated obstacle returns do not shrink the view. Picking and planning still operate on the full source map.
export function knownArea(width,height,res,origin,yaw,free){
  const c=Math.cos(yaw),s=Math.sin(yaw)
  let left=Infinity,right=-Infinity,bottom=Infinity,top=-Infinity
  function include(x,y){
    const u=x*c-y*s,v=x*s+y*c
    left=Math.min(left,u);right=Math.max(right,u)
    bottom=Math.min(bottom,v);top=Math.max(top,v)
  }
  for(let y=0;y<height;y++){
    const row=y*width
    let a=0,b=width-1
    while(a<width&&!free(row+a))a++
    if(a===width)continue
    while(b>a&&!free(row+b))b--
    include(a,y);include(a,y+1);include(b+1,y);include(b+1,y+1)
  }
  if(!Number.isFinite(left))return null
  return {cx:origin[0]+(left+right)*res/2,cy:origin[1]+(bottom+top)*res/2,
    width:(right-left)*res,height:(top-bottom)*res}
}

export function fitMap(w,h,area,mini=false){
  const side=mini?8:Math.max(24,w*.08)
  const tools=mini?8:Math.max(64,side)
  const vertical=mini?8:Math.max(60,h*.08)
  return {x:(w+side-tools)/2,y:h/2,
    scale:Math.min(Math.max(1,w-side-tools)/area.width,Math.max(1,h-2*vertical)/area.height)}
}
