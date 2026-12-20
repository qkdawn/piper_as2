export function sceneResources(root){
  const resources=new Set()
  root.traverse(node=>{
    if(node.geometry)resources.add(node.geometry)
    for(const material of [node.material].flat()){
      if(!material)continue
      resources.add(material)
      for(const value of Object.values(material))if(value?.isTexture)resources.add(value)
    }
  })
  return resources
}
