// Orthographic projection onto a saved map. The camera only affects the drawing
// and picking. Neither artificial obstacle height nor the lens affects planning.
const yaw=.42
const tilt=.64
const rise=Math.sqrt(1-tilt*tilt)
const sin=Math.sin(yaw),cos=Math.cos(yaw)

export function gridView(map,width,height,center,zoom,space) {
  const sx=space?sin:0,cx=space?cos:1,sy=space?tilt:1
  const scale=zoom*Math.min(Math.max(1,width-28)/(cx*map.width+sx*map.height),
    Math.max(1,height-62)/(sy*(cx*map.height+sx*map.width)))
  const [u,v]=center
  const x=width/2,y=height/2
  function pixel(i,j) {
    return [x+scale*((i-u)*cx-(j-v)*sx),y-scale*sy*((i-u)*sx+(j-v)*cx)]
  }
  function floor(px,py) {
    const a=(px-x)/scale,b=(y-py)/scale/sy
    return [u+cx*a+sx*b,v-sx*a+cx*b]
  }
  const cell=i=>pixel(i%map.width+.5,Math.floor(i/map.width)+.5)
  const world=([x,y])=>pixel((x-map.origin[0])/map.resolution,(y-map.origin[1])/map.resolution)
  // Draw paths in world units, with a single transform for floor and overlays.
  function plane(ctx) {
    const [ox,oy]=pixel(0,0)
    ctx.transform(cx*scale,-sx*sy*scale,-sx*scale,-cx*sy*scale,ox,oy)
  }
  return {scale,cell,world,pixel,floor,plane,center}
}

// Cache the two camera-facing sides and top of each contiguous occupied area.
// Only saved obstacles get volume. Unknown space always remains flat.
export function gridWalls({width,height,resolution,pixels}) {
  const top=new Path2D(),south=new Path2D(),west=new Path2D()
  const h=.36*rise/(tilt*resolution),dx=sin*h,dy=cos*h
  function face(path,x,y,u,v){
    path.moveTo(x,y)
    path.lineTo(u,v)
    path.lineTo(u+dx,v+dy)
    path.lineTo(x+dx,y+dy)
    path.closePath()
  }
  for(let y=0;y<height;y++)for(let x=0;x<width;x++){
    const i=y*width+x
    if(pixels[i]!==0)continue
    if(!x||pixels[i-1]!==0)face(west,x,y,x,y+1)
    if(!y||pixels[i-width]!==0)face(south,x,y,x+1,y)
    top.rect(x+dx,y+dy,1,1)
  }
  return ctx=>{
    ctx.fillStyle='#56728e';ctx.fill(west)
    ctx.fillStyle='#7f9ab3';ctx.fill(south)
    ctx.fillStyle='#c5d9ec';ctx.fill(top)
  }
}
