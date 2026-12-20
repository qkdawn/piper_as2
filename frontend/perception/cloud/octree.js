// Reader for the uncoloured voxel I-frames produced by PCL OctreePointCloudCompression.
// The string bridge carries the native PCL stream, including its static range model.
export function octreeFrame(bytes){
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength)
  const u32=i=>view.getUint32(i,true), f64=i=>view.getFloat64(i,true)
  const count=Number(view.getBigUint64(27,true)),branches=Number(view.getBigUint64(100,true))
  const step=f64(35),origin=[f64(52),f64(60),f64(68)]
  // Reject P-frames, colour, point residuals and oversized allocations before decoding.
  if(String.fromCharCode(...bytes.subarray(0,20))!=='<PCL-OCT-COMPRESSED>'||
    bytes[24]!==1||bytes[25]!==1||bytes[26]!==0||!(step>0&&step<=4096)||
    count<1||count>1048576||branches<1||branches>1048576)return null
  const depth=Math.round(Math.log2((f64(76)-origin[0])/step))
  if(!(depth>0&&depth<=24)||!origin.every((lo,i)=>Number.isFinite(lo)&&
    Math.abs((f64(76+i*8)-lo)/step-2**depth)<.001))return null

  // PCL StaticRangeCoder, 257 cumulative uint32 frequencies after the 108-byte header.
  const freq=Uint32Array.from({length:257},(_,i)=>u32(108+4*i))
  const total=freq[256]
  if(freq[0]!==0||total>=65536||freq.some((n,i)=>i&&n<=freq[i-1]))return null
  let pos=1136,code=view.getUint32(pos),low=0,range=0xffffffff
  pos+=4
  function branch(){
    range=Math.floor(range/total)
    const target=Math.floor(((code-low)>>>0)/range)
    if(target>=total)throw Error('Invalid PCL range')
    let mask=0
    for(let bit=128;bit;bit>>=1)if(freq[mask+bit]<=target)mask+=bit
    low=(low+freq[mask]*range)>>>0
    range*=freq[mask+1]-freq[mask]
    while(true){
      if(((low^(low+range))>>>0)>=0x1000000){
        if(range>=0x10000)break
        range=(-low)&0xffff
      }
      code=((code<<8)|view.getUint8(pos++))>>>0
      low=(low<<8)>>>0
      range=(range<<8)>>>0
    }
    return mask
  }

  const xyz=new Float32Array(count*3)
  let nodes=0,j=0
  function visit(x,y,z,level){
    if(++nodes>branches)throw Error('PCL tree overflow')
    const mask=branch()
    if(!mask)throw Error('Empty PCL branch')
    for(let i=0;i<8;i++){
      if(!(mask&(1<<i)))continue
      const a=x*2+(i>>2),b=y*2+((i>>1)&1),c=z*2+(i&1)
      if(level>1)visit(a,b,c,level-1)
      else{
        if(j>=xyz.length)throw Error('PCL point overflow')
        xyz[j++]=origin[0]+(a+.5)*step
        xyz[j++]=origin[1]+(b+.5)*step
        xyz[j++]=origin[2]+(c+.5)*step
      }
    }
  }
  visit(0,0,0,depth)
  return pos===bytes.length&&nodes===branches&&j===xyz.length&&xyz.every(Number.isFinite)?{xyz,step}:null
}
