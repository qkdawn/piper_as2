// Render-only VoxelGrid centroids in map coordinates. Never modify the PCD.
export const cellSize = .065

export function accumulate(cells, points, height = 0) {
  for (let i = 0; i < points.length; i += 3) {
    const x = points[i], y = points[i+1], z = points[i+2] + height
    if (!Number.isFinite(x+y+z)) continue
    const key = [x,y,z].map(v => Math.floor(v / cellSize)).join('/')
    const cell = cells.get(key)
    if (cell) {
      cell[0] += x
      cell[1] += y
      cell[2] += z
      cell[3]++
    } else cells.set(key, [x,y,z,1])
  }
}

export function centroids(cells) {
  const xyz = new Float32Array(3*cells.size)
  let i = 0
  for (const [x,y,z,count] of cells.values()) {
    xyz[i++] = x/count
    xyz[i++] = y/count
    xyz[i++] = z/count
  }
  return xyz
}

export function sceneCloud() {
  const cells = new Map()
  let run, saved, last, history, height
  return (s, cumulative) => {
    const id = [s.scene,s.run,s.phase==='mapping'?'mapping':s.id].join('/')
    const frame = s.previewXYZ
    const reset = run !== id || saved !== s.cloud || height !== s.lidarHeight || history !== cumulative
    if (!reset && last === frame?.seq) return
    if (reset || !cumulative || !frame) {
      cells.clear()
      if (s.cloud) accumulate(cells, s.cloud, s.lidarHeight ?? .342)
    }
    if (frame) {
      const bytes = Uint8Array.from(atob(frame.data), c => c.charCodeAt(0))
      accumulate(cells, new Float32Array(bytes.buffer))
    }
    run = id
    saved = s.cloud
    height = s.lidarHeight
    last = frame?.seq
    history = cumulative
    return centroids(cells)
  }
}
