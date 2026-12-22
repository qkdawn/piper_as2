import {previewFrame} from './pcd.js'

self.onmessage=({data})=>{
  const frame=previewFrame(data)
  self.postMessage(frame,frame?[frame.xyz.buffer]:[])
}
