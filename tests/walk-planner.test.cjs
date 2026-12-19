const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const W=require("../frontend/src/navigation/planner.js");
const grid=()=>({width:41,height:41,origin:[-1.025,-1.025],resolution:.05,pixels:Array(41*41).fill(254)});
const center=20*41+20;

test("bounds, unknown and asymmetric body",()=>{
  const m=grid();
  m.pixels[center-8]=127;
  const p=W.create(m,0);
  assert(!p.fits(center,0));
  assert(p.fits(center,16));
  assert.equal(p.count[0],0);
  assert.throws(()=>W.create(m,-.01));
});

test("oriented motion in narrow passage, larger margin blocks it",()=>{
  const m=grid();
  m.pixels=m.pixels.map((_,i)=>Math.abs(i%41-20)<=4?254:0);
  const p=W.create(m,.03);
  assert(p.fits(center,8));
  assert(!p.fits(center,0));
  assert(Math.abs(p.search(center,center+41,8,8).length-.05)<1e-9);
  assert.equal(W.create(m,.05).count[center],0);
});

test("swept turn blocked even with clear endpoints",()=>{
  const m=grid();
  m.pixels[center-9+4*41]=0;
  const p=W.create(m,.03);
  assert(p.fits(center,0)&&p.fits(center,1));
  assert(!p.neighbors(center).some(([id])=>id===center+p.n));
});

test("unknown wall separates valid poses",()=>{
  const m=grid();
  for(let i=20;i<m.pixels.length;i+=41)m.pixels[i]=127;
  const p=W.create(m,.03);
  assert(p.count[center-10]&&p.count[center+10]);
  assert.deepEqual(p.search(center-10,center+10).path,[]);
});

const dir=".cache/as2-nav-walk/";
test("recorded grid and continuous path samples",{skip:!fs.existsSync(dir+"map.pgm")},t=>{
  const m=JSON.parse(fs.readFileSync(dir+"grid.json")),raw=fs.readFileSync(dir+"map.pgm");
  const hash=require("node:crypto").createHash("sha256").update(fs.readFileSync(dir+"map.yaml")).update(raw).digest("hex");
  if(!hash.startsWith("94b751297c79c600"))return t.skip("different recording");
  const {width:w,height:h,resolution:r}=m;
  const data=raw.slice(-w*h);
  m.pixels=Array.from(data,(_,i)=>data[(h-1-Math.floor(i/w))*w+i%w]);
  const p=W.create(m,.03),{path,length}=p.search(7044,9847);
  assert.equal(p.count.filter(Boolean).length,171);
  assert(Math.abs(length-1.462132)<1e-6);
  assert.equal(path.length,30);
  assert(!W.create(m,.05).search(7044,9847).path.length);
  // Independently sample the expanded rectangle at 1 cm intervals along each edge.
  for(let k=1;k<path.length;k++)for(let j=0;j<=20;j++){
    const a=path[k-1],b=path[k],f=j/20,theta=a.yaw+(b.yaw-a.yaw)*f;
    const [x,y]=a.xy.map((v,i)=>v+(b.xy[i]-v)*f-m.origin[i]);
    const c=Math.cos(theta),s=Math.sin(theta);
    for(let l=0;l<=78;l++)for(let q=0;q<=44;q++){
      const u=-.41+l*.775/78,v=-.22+q*.01;
      assert.equal(m.pixels[p.cell(Math.floor((x+c*u-s*v)/r),Math.floor((y+s*u+c*v)/r))],254);
    }
  }
});

test("follow a verified route, respect speeds and stop at goal",()=>{
  const p=W.create(grid(),.03),route=p.search(center,center+3*41+2,0,1);
  const sim=W.walkTracker(p,route.path);
  let s=sim.snapshot();
  for(let i=0;i<500&&!s.done;i++){
    const old=s;
    s=sim.tick(.02);
    assert(Math.hypot(s.xy[0]-old.xy[0],s.xy[1]-old.xy[1])<=.22*.02+1e-10);
    assert(Math.abs(s.yaw-old.yaw)<=.85*.02+1e-10);
  }
  assert(s.done);
  assert.deepEqual(s.xy,route.path.at(-1).xy);
  assert(Math.abs(s.distance-route.length)<1e-9);
  assert.deepEqual(sim.tick(.02),s);
});

test("shortest turn across zero and reject unverified jumps",()=>{
  const p=W.create(grid(),.03);
  const sim=W.walkTracker(p,[{i:center,a:31},{i:center,a:0}]);
  assert.throws(()=>sim.tick(.5));
  for(let i=0;i<30;i++)sim.tick(.02);
  assert(sim.snapshot().done);
  assert.equal(sim.snapshot().distance,0);
  assert.throws(()=>W.walkTracker(p,[{i:center,a:0},{i:center+3,a:0}]));
  assert.throws(()=>W.walkTracker(p,[]));
});
