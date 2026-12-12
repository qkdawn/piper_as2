// Uses only loopback and existing local test bags. Does not start a DDS participant.
const {chromium}=require('../.cache/ui-test/node_modules/playwright-core')
const assert=require('node:assert/strict')
const base='http://127.0.0.1:'+Number(process.argv[2]||8780)
async function test(){
  const browser=await chromium.launch({
    executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',
    headless:true,args:['--enable-unsafe-swiftshader','--use-angle=swiftshader']
  })
  try{
    const p=await browser.newPage({viewport:{width:1360,height:840}})
    p.setDefaultTimeout(15000)
    const errors=[]
    p.on('pageerror',e=>errors.push(e.message))
    await p.route('**/*',route=>{
      const r=route.request()
      if(new URL(r.url()).origin!==base||r.method()!=='GET'){
        errors.push(r.method()+' '+r.url())
        return route.abort()
      }
      return route.continue()
    })
    await p.goto(base+'/?replay=latest')
    await p.locator('#jump').waitFor()
    for(const [i,width] of [1360,390].entries()){
      await p.setViewportSize({width,height:840})
      if(i){
        const value=await p.locator('#bag option').nth(i).getAttribute('value')
        await Promise.all([p.waitForURL(base+'/?replay='+value),p.selectOption('#bag',value)])
      }
      await p.locator('#jump').click()
      assert.equal(await p.innerText('#play'),'播放')
      assert.match(await p.innerText('#continuity'),/不连续/)
      assert.match(await p.innerText('#scanTime'),/1400\./)
      await p.waitForFunction(()=>document.getElementById('scanTime').textContent.startsWith(
        '点云 #'+document.getElementById('cloud').dataset.frame+'　') &&
        document.getElementById('cloudInfo').textContent.includes('pts'))
      await p.evaluate(()=>window.scrollTo(0,0))
      await p.screenshot({path:'.cache/replay-'+width+'.png'})
      assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      console.log(width,await p.innerText('#coverage'),await p.innerText('#scanTime'))
    }
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
}
test().catch(e=>{console.error(e);process.exitCode=1})
