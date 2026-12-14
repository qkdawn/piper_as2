// Browser-side observer for an already running data center. No recording unless explicitly requested.
const {chromium}=require('../../.cache/ui-test/node_modules/playwright-core')
const fs=require('node:fs')
const args=process.argv.slice(2)
const recording=args.includes('--short-record')
const duration=Number(args.find(a=>/^\d+$/.test(a))||310)
;(async()=>{
 const b=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless:true,args:['--enable-unsafe-swiftshader','--use-angle=swiftshader']})
 const log=[],errors=[]
 let started=false
 const p=await b.newPage()
 try{
  p.on('pageerror',e=>errors.push(e.message))
  await p.goto('http://127.0.0.1:8780/')
  await p.waitForFunction(()=>document.getElementById('link').classList.contains('live'))
  const start=Date.now()
  if(recording){
   await p.locator('#record').click({timeout:5000})
   started=true
  }
  do{
   await p.waitForTimeout(1000)
   if(started&&Date.now()-start>=3500){await p.locator('#finish').click({timeout:3000});started=false}
   const entry=await p.evaluate(async()=>{
     const a=await (await fetch('/state')).json()
     return {timestamp:Date.now(),status:a.status,source:a.source,cpu:a.cpu,rss:a.memory,rx:a.net,queue:a.overflow,
      display:document.querySelector('#cloudInfo').innerText,record:a.record?.written,drops:a.record?.dropped,
      metrics:a.rows.filter(r=>r.selected).map(({topic,frames,hz,mbps,max_gap_ms,p95_ms,p99_ms,errors})=>
       ({topic,frames,hz,mbps,max_gap_ms,p95_ms,p99_ms,errors}))}
   })
   log.push(entry)
  }while(Date.now()-start<duration*1000)
 }finally{
  if(started&&await p.locator('#finish').isEnabled())await p.locator('#finish').click()
  fs.writeFileSync('.cache/sensors/page-'+Date.now()+'.json',JSON.stringify({errors,log}))
  await b.close()
 }
})().catch(e=>{console.error(e);process.exitCode=1})
