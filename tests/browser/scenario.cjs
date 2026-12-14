const {chromium}=require('../../.cache/ui-test/node_modules/playwright-core')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const os=require('node:os')
const path=require('node:path')

// Tests only use their own loopback service. Each scenario explicitly opts into writes.
module.exports=async function scenario({port,post,viewport={width:1360,height:840}},run){
  const base='http://127.0.0.1:'+Number(port)
  const errors=[]
  const browser=await chromium.launch({
    executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',
    headless:true,
    // Only the CPU benchmark requires software rendering.
    args:process.argv.includes('--bench')?['--enable-unsafe-swiftshader','--use-angle=swiftshader']:[]
  })
  try{
    const page=await browser.newPage({viewport,serviceWorkers:'block'})
    page.setDefaultTimeout(15000)
    page.on('pageerror',e=>{errors.push(e.message);console.error(e.message)})
    await page.route('**/*',route=>{
      const req=route.request(),url=new URL(req.url())
      if(url.origin===base&&!url.pathname.startsWith('/live/')&&
          (req.method()==='GET'||(req.method()==='POST'&&url.pathname===post)))return route.continue()
      const msg='Unexpected request: '+req.method()+' '+url.pathname
      errors.push(msg)
      console.error(msg)
      return route.abort()
    })
    let folder
    async function capture(name){
      if(process.env.AS2_TEST_SCREENSHOTS!=='1')return
      if(!folder){
        folder=fs.mkdtempSync(path.join(os.tmpdir(),'as2-browser-'))
        console.log('Screenshots:',folder)
      }
      await page.screenshot({path:path.join(folder,name+'.png'),fullPage:true})
    }
    await run(page,base,capture)
    assert.deepEqual(errors,[])
  }finally{
    await browser.close()
  }
}
