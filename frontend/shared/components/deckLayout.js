// Keep a stable DOM node per sensor. Only the list of visible positions changes.
export const layouts = [
  ['single','单屏',1,''],
  ['horizontal','左右',2,'M12 4v16'],
  ['vertical','上下',2,'M3 12h18'],
  ['main','主辅',3,'M14 4v16m0-8h7'],
  ['grid','四宫格',4,'M12 4v16M3 12h18'],
  ['pip','画中画',2,'M12 12h6v5h-6z']
]

export const clamp=(n,min,max)=>Math.min(max,Math.max(min,n))
export function layoutFor(count,preferred){
  return layouts.find(([key,,size])=>key===preferred&&size===count)?.[0]
    ||layouts.find(([,,size])=>size===count)?.[0]
}
export function restoreDeck(views,preferred,saved){
  const ids=views.map(v=>v.id)
  const visible=[...new Set(Array.isArray(saved?.ids)?saved.ids.filter(id=>ids.includes(id)):[])]
  if(!visible.length)visible.push(...views.filter(v=>!v.hidden).map(v=>v.id))
  if(!visible.length)visible.push(ids[0])
  const value=(v,base,min=20,max=80)=>Number.isFinite(v)?clamp(v,min,max):base
  const layout=layoutFor(visible.length,saved?.layout||preferred)
  const size=value(saved?.size,36,25,70)
  return {ids:visible,layout,x:value(saved?.x,layout==='main'?60:50),y:value(saved?.y,50),
    size,left:value(saved?.left,98-size,0,100-size),top:value(saved?.top,98-size,0,100-size)}
}
export function changeLayout(state,layout,ids){
  const count=layouts.find(([key])=>key===layout)[2]
  state.ids=[...new Set([...state.ids,...ids])].slice(0,count)
  if(layout!==state.layout){
    state.layout=layout
    state.x=layout==='main'?60:50
    state.y=50
  }
}
export function replaceView(state,id,next){
  state.ids=state.ids.map(item=>item===id?next:item===next?id:item)
}

// Coordinates are percentages of the deck; dividers only cover split edges.
export function geometry({layout,x,y,left,top,size},narrow){
  const full=[0,0,100,100],panes=[],bars=[]
  if(layout==='single')panes.push(full)
  else if(layout==='pip')panes.push(full,[left,top,size,size])
  else if(layout==='vertical'){
    panes.push([0,0,100,y],[0,y,100,100-y])
    bars.push(['y',0,y,100])
  }else if(layout==='horizontal'){
    panes.push([0,0,x,100],[x,0,100-x,100])
    bars.push(['x',x,0,100])
  }else if(layout==='main'&&narrow){
    panes.push([0,0,100,y],[0,y,x,100-y],[x,y,100-x,100-y])
    bars.push(['y',0,y,100],['x',x,y,100-y])
  }else{
    const main=layout==='main'
    panes.push([0,0,x,main?100:y],[x,0,100-x,y])
    if(!main)panes.push([0,y,x,100-y])
    panes.push([x,y,100-x,100-y])
    bars.push(['x',x,0,100],['y',main?x:0,y,main?100-x:100])
  }
  return {panes,bars}
}
