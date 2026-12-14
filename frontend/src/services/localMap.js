export async function readLocalMap(buffer, meta) {
  const n = meta.map_points;
  const header = new TextEncoder().encode("ply\nformat binary_little_endian 1.0\nelement vertex " +
    n + "\nproperty float x\nproperty float y\nproperty float z\nend_header\n");
  const hybrid = meta.method === "fast_lio_icp";
  const lio = meta.method === "fast_lio" || hybrid;
  if ((!lio && meta.method !== "local_3d_icp") || !Number.isSafeInteger(n) || n < 1 ||
      buffer.byteLength !== header.length + 12*n ||
      !header.every((v,i) => v === new Uint8Array(buffer,0,header.length)[i])) {
    throw Error("地图格式不支持，请选择 AS2 导出的二进制 PLY");
  }
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", buffer));
  if (Array.from(hash, b => b.toString(16).padStart(2,"0")).join("") !== meta.map_sha256)
    throw Error("地图与轨迹校验不符，请选择同一目录中的两个文件");
  const points = new Float32Array(buffer.slice(header.length));
  const poses = meta.poses;
  if (!points.every(Number.isFinite) || !Array.isArray(poses) || !poses.length ||
      !Number.isInteger(meta.map_scans) || meta.map_scans < 0 ||
      (lio && !hybrid ? meta.map_scans !== poses.length : meta.map_scans >= poses.length) ||
      (hybrid && !meta.map_scans) ||
      meta.localized !== poses.length-meta.map_scans) throw Error("地图或轨迹计数无效");
  poses.forEach((p,i) => {
    const m = p.map_T_sensor;
    if (!Array.isArray(m) || m.length !== 4 ||
        !m.every(row => Array.isArray(row) && row.length === 4 && row.every(Number.isFinite)) ||
        !Number.isSafeInteger(p.stamp_ns) || (i && p.stamp_ns <= poses[i-1].stamp_ns) ||
        p.stage !== (i < meta.map_scans ? "map" : "localize") ||
        !((lio || i === 0) && p.stage === "map" && p.rmse_m === null && p.overlap === null ||
          Number.isFinite(p.rmse_m) && p.rmse_m >= 0 && Number.isFinite(p.overlap) && p.overlap >= 0 && p.overlap <= 1))
      throw Error("定位帧或设备时间无效");
  });
  return {points, poses, lio};
}
