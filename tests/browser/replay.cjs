const scenario=require('./scenario.cjs')
const assert=require('node:assert/strict')

scenario({port:process.argv[2]||8780},async(p,base,capture)=>{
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
      await capture('replay-'+width)
      assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      console.log(width,await p.innerText('#coverage'),await p.innerText('#scanTime'))
    }
  console.log('PASS replay')
}).catch(e=>{console.error(e);process.exitCode=1})
