// Use the same Three.js addon for the map and data-center thumbnails.
export async function positions(response){
  const buffer=await response.arrayBuffer()
  if(response.headers.get('content-type')!=='application/vnd.pointcloud.pcd')return new Float32Array(buffer)
  const {PCDLoader}=await import('three/addons/loaders/PCDLoader.js')
  const cloud=new PCDLoader().parse(buffer)
  const xyz=cloud.geometry.getAttribute('position')?.array
  cloud.geometry.dispose()
  cloud.material.dispose()
  if(!xyz?.length||!xyz.every(Number.isFinite))throw Error('地图缺少有效的 XYZ 坐标')
  return xyz
}
