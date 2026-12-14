import {tool} from '/workspace.js'
import {request} from './api.js'
import {node,btn,toast,props,bytes,el} from './library.js'
const send=data=>request('/resources',data)
const uuid=()=>crypto.randomUUID().replaceAll('-','')
function dialog(title,accept,run){
  const d=node('dialog',null,'ws-modal dcModal'),heading=node('div',null,'ws-heading'),body=node('div'),error=node('div',null,'error'),foot=node('div',null,'dcActions')
  const close=()=>d.close()
  heading.append(node('h2',title),tool('close','关闭',close))
  const ok=btn(accept,async()=>{
    ok.disabled=true
    try{await run(body);close()}catch(e){error.textContent=e.message;ok.disabled=false}
  },'dcPrimary')
  d.setAttribute('aria-label',title)
  if(run)foot.append(btn('取消',close),ok)
  d.append(heading,body,error,foot);document.body.append(d)
  d.onclose=()=>d.remove()
  d.showModal()
  return body
}
export function manage(refresh){
  const watching=new Set()
  const run=async data=>{
    const job=await send(data)
    if(job.id){watching.add(job.id);toast('任务已加入队列')}
    else await refresh()
  }
  document.addEventListener('resourceTasks',e=>{
    for(const j of e.detail)if(watching.has(j.id)&&!['处理中','等待'].includes(j.phase)){
      watching.delete(j.id)
      if(j.download){
        const a=node('a');a.href=j.download;a.download='';a.click()
      }else if(!el('libraryPanel').hidden)refresh()
      toast(j.error||j.title+' · '+j.phase)
    }
  })
  function action(op,rows){
    if(!rows.length)return
    const ids=rows.map(x=>x.id),r=rows[0],name=rows.length>1?rows.length+' 项资源':r.name
    if(op==='rename'){
      const input=node('input');input.value=name.replaceAll(':','-');input.maxLength=100;input.setAttribute('aria-label','显示名称')
      const body=dialog('重命名','保存',()=>run({op,ids,name:input.value}))
      body.append(input);input.select()
      input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)body.parentNode.querySelector('.dcPrimary').click()}
    }else if(op==='export'){
      const select=node('select')
      select.add(new Option('完整原始数据 · ZIP','raw'))
      if(rows.length===1){
        const formats={bag:{imu:'IMU · CSV',ply:'点云 · PLY',pcd:'点云 · PCD',quality:'质量报告 · JSON'},
          map:{...(r.hasGrid?{grid:'栅格 · '+r.format,metadata:'地图属性 · JSON'}:{}),
            ...(r.cloudFormat?{[r.cloudFormat]:'点云 · '+r.cloudFormat.toUpperCase()}:{})},
          sim:{track:'轨迹 · CSV',params:'实验参数 · JSON',stats:'运行指标 · JSON'}}
        for(const [key,title] of Object.entries(formats[r.type]))select.add(new Option(title,key))
      }
      const body=dialog('导出数据','导出',()=>run({op,ids,format:select.value}))
      body.append(node('b',name),select)
    }else{
      const verb={restore:'恢复',trash:'移入回收站',purge:'永久删除'}[op]
      const body=dialog(verb,verb,()=>run({op,ids,confirm:op==='purge'?ids:undefined}))
      body.append(node('p','确认'+verb+'「'+name+'」？'))
      if(op==='purge')body.append(node('b','将释放 '+bytes(rows.reduce((a,b)=>a+b.size,0))+'，此操作无法撤销。','error'))
      if(op==='trash'&&rows.some(r=>r.type==='bag'))body.append(node('span','关联的地图将继续保留。'))
    }
  }
  function storage(data){
    const input=node('input');input.value=data.path;input.setAttribute('aria-label','存储目录')
    const body=dialog('数据与存储','保存',()=>input.value===data.path?null:run({op:'configure',path:input.value}))
    const table=node('dl')
    props(table,{资源总量:bytes(data.used),当前磁盘可用:bytes(data.free),索引缓存:bytes(data.cache)})
    body.append(node('b','新资源存储目录'),input,table,btn('清理索引和导出缓存',async()=>{
      try{await run({op:'clear'});body.parentNode.close();toast('缓存已清理')}catch(e){toast(e.message)}
    }))
  }
  function importFiles(){
    const groups=new Map(),box=node('div',null,'dcDrop'),list=node('div'),keep=node('input')
    keep.type='checkbox'
    const label=node('label');label.append(keep,' 同名时保留两份')
    const body=dialog('导入数据','确认导入',async()=>{
      if(!groups.size)throw Error('请选择资源文件')
      for(const [name,files] of groups){
        const id=uuid()
        for(const file of files){
          box.textContent='正在复制 '+file.name
          const response=await fetch('/resources/upload?id='+id+'&name='+encodeURIComponent(file.name),{method:'POST',body:file})
          if(!response.ok)throw Error((await response.json()).error)
        }
        await run({op:'import',upload:id,name,keep:keep.checked})
      }
    })
    function add(files){
      for(const f of files){
        const name=f.name.endsWith('.zip')?f.name.slice(0,-4):f.webkitRelativePath?.split('/')[0]||(/\.(ply|pcd)$/i.test(f.name)&&files.length===1?f.name.slice(0,100):'本地导入')
        if(!groups.has(name))groups.set(name,[])
        groups.get(name).push(f)
      }
      list.replaceChildren()
      for(const [name,items] of groups){
        const row=node('div',null,'dcLine')
        row.append(node('span',name+' · '+items.length+' 个文件'),node('small',bytes(items.reduce((a,f)=>a+f.size,0))),
          tool('close','移除',()=>{groups.delete(name);row.remove()}))
        list.append(row)
      }
    }
    box.append(node('div','拖放录包、地图或仿真记录到这里'))
    for(const folder of [false,true]){
      const input=node('input');input.type='file';input.multiple=true;input.webkitdirectory=folder
      input.onchange=()=>add(input.files)
      box.append(btn(folder?'选择文件夹':'选择文件',()=>input.click()))
    }
    box.ondragover=e=>e.preventDefault()
    box.ondrop=e=>{e.preventDefault();add(e.dataTransfer.files)}
    body.append(box,list,label)
  }
  return {action,storage,importFiles}
}
