// JSON only. Uploads and binary frame streams keep their own response handling.
export async function request(path,payload,signal,fallback='资源读取失败'){
  const options={signal,cache:'no-store'}
  if(payload)Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
  const res=await fetch(path,options)
  if(!res.ok)throw Error((await res.json().catch(()=>({}))).error||fallback)
  return res.json()
}

export async function cloud(path,signal){
  const res=await fetch(path,{signal,cache:'no-store'})
  if(!res.ok||res.status===204)throw Error((await res.json().catch(()=>({}))).error||'没有可用点云')
  return new Float32Array(await res.arrayBuffer())
}
