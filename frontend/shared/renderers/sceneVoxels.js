// Render-only grid cell centers in map coordinates. Never modify the PCD.
export const cellSize = .065

export function sceneCloud() {
  const cells = new Set()
  let centers = new Float32Array(3072)
  function accumulate(points, height = 0) {
    for (let i = 0; i < points.length; i += 3) {
      const x = Math.floor(points[i] / cellSize)
      const y = Math.floor(points[i+1] / cellSize)
      const z = Math.floor((points[i+2] + height) / cellSize)
      if (!Number.isFinite(x+y+z)) continue
      const key = x+'/'+y+'/'+z
      if (cells.has(key)) continue
      const offset = cells.size * 3
      if (offset === centers.length) {
        const larger = new Float32Array(offset * 2)
        larger.set(centers)
        centers = larger
      }
      cells.add(key)
      centers[offset] = (x+.5)*cellSize
      centers[offset+1] = (y+.5)*cellSize
      centers[offset+2] = (z+.5)*cellSize
    }
  }
  let run, saved, last, history, height
  return (s, cumulative) => {
    const id = [s.scene,s.run,s.phase==='mapping'?'mapping':s.id].join('/')
    const frame = s.previewXYZ
    const reset = run !== id || saved !== s.cloud || height !== s.lidarHeight || history !== cumulative
    if (!reset && last === frame?.seq) return
    const append = !reset && cumulative && frame
    const previous = cells.size
    if (!append) {
      cells.clear()
      if (s.cloud) accumulate(s.cloud, s.lidarHeight ?? .342)
    }
    if (frame) {
      const raw = atob(frame.data)
      const bytes = new Uint8Array(raw.length)
      for (let i=0; i<raw.length; i++) bytes[i] = raw.charCodeAt(i)
      accumulate(new Float32Array(bytes.buffer))
    }
    run = id
    saved = s.cloud
    height = s.lidarHeight
    last = frame?.seq
    history = cumulative
    if (append && previous === cells.size) return
    return {xyz:centers.subarray(0, cells.size * 3), offset:append ? previous * 3 : 0}
  }
}
