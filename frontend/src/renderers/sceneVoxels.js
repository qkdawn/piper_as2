// Simulation display grid in map coordinates. Keep the registered PCD unchanged.
export const cellSize = .065
export const cellCenter = index => (index + .5) * cellSize
export const cellKey = (x, y, z) => x + 65536 * y + 4294967296 * z

export function mapCenters(points, lidarHeight) {
  const centers = new Float32Array(points.length)
  const seen = new Set()
  let n = 0
  for (let i = 0; i < points.length; i += 3) {
    const x = Math.floor(points[i] / cellSize)
    const y = Math.floor(points[i + 1] / cellSize)
    const z = Math.floor((points[i + 2] + lidarHeight) / cellSize)
    const key = cellKey(x, y, z)
    if (seen.has(key)) continue
    seen.add(key)
    centers[n++] = cellCenter(x)
    centers[n++] = cellCenter(y)
    centers[n++] = cellCenter(z)
  }
  return centers.subarray(0, n)
}