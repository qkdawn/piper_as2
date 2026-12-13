"use strict";

const canvas = document.querySelector("#cloud");
const statusLabel = document.querySelector("#status");
const notice = document.querySelector("#notice");
const stats = document.querySelector("#stats");
const topic = document.querySelector("#topic");
const reset = document.querySelector("#reset");

const statuses = {
  waiting: ["等待点云", "尚未收到机械狗点云，请检查有线连接和 DDS 发现地址"],
  live: ["实时接收", ""],
  stale: ["点云已中断", "已超过 2 秒未收到新帧"],
  offline: ["网页服务失联", "正在重连本地服务"],
  error: ["浏览器无法绘制", "请启用 WebGL 后刷新"],
};

function showStatus(state) {
  const [label, detail] = statuses[state];
  if (statusLabel.dataset.state !== state) statusLabel.textContent = label;
  statusLabel.dataset.state = state;
  notice.textContent = detail;
  notice.hidden = !detail;
}

async function readLocalMap(buffer, meta) {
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


function start() {
  const gl = canvas.getContext("webgl", { alpha: false });
  if (!gl) {
    showStatus("error");
    reset.disabled = true;
    return;
  }

  const program = gl.createProgram();
  function addShader(type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(shader));
    gl.attachShader(program, shader);
    gl.deleteShader(shader);
  }
  addShader(gl.VERTEX_SHADER, `
    attribute vec3 position;
    uniform vec3 right, up, toward;
    uniform float distance, aspect, pixelScale, ceiling;
    uniform vec4 color;
    varying vec3 tint;
    void main() {
      float depth = distance - dot(toward, position);
      gl_Position = vec4(1.6 * dot(right, position) / aspect,
                         1.6 * dot(up, position), depth - 0.15, depth);
      if (color.a == 0.0 && position.z > ceiling) gl_Position = vec4(2.,2.,2.,1.);
      gl_PointSize = pixelScale;
      tint = color.a > 0.0 ? color.rgb :
        mix(vec3(0.31, 0.70, 0.92), vec3(1.0, 0.82, 0.54),
            smoothstep(-0.25, 2.5, position.z));
    }
  `);
  addShader(gl.FRAGMENT_SHADER, `
    precision mediump float;
    varying vec3 tint;
    void main() { gl_FragColor = vec4(tint, 1.0); }
  `);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  gl.enable(gl.DEPTH_TEST);
  const position = gl.getAttribLocation(program, "position");
  gl.enableVertexAttribArray(position);
  const uniforms = Object.fromEntries(
    ["right", "up", "toward", "distance", "aspect", "pixelScale", "color", "ceiling"]
      .map(name => [name, gl.getUniformLocation(program, name)]),
  );

  const grid = [];
  for (let n = -10; n <= 10; n++) grid.push(n, -10, 0, n, 10, 0, -10, n, 0, 10, n, 0);
  const gridSize = grid.length / 3;
  grid.push(0, 0, 0, 2, 0, 0, 0, 0, 0, 0, 2, 0, 0, 0, 0, 0, 0, 2);
  const guideBuffer = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, guideBuffer);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(grid), gl.STATIC_DRAW);
  const pointBuffer = gl.createBuffer();
  let yaw = 0.78;
  let pitch = 0.55;
  let distance = 12;
  let pointCount = 0;
  let drawing = false;

  function draw() {
    drawing = false;
    const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
    const width = Math.max(1, Math.round(canvas.clientWidth * pixelRatio));
    const height = Math.max(1, Math.round(canvas.clientHeight * pixelRatio));
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    gl.viewport(0, 0, width, height);
    gl.clearColor(0.07, 0.105, 0.17, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    const cy = Math.cos(yaw), sy = Math.sin(yaw);
    const cp = Math.cos(pitch), sp = Math.sin(pitch);
    gl.uniform3f(uniforms.right, -sy, cy, 0);
    gl.uniform3f(uniforms.up, -cy * sp, -sy * sp, cp);
    gl.uniform3f(uniforms.toward, cy * cp, sy * cp, sp);
    gl.uniform1f(uniforms.distance, distance);
    gl.uniform1f(uniforms.ceiling, sliced ? 1.2 : 1e6);
    gl.uniform1f(uniforms.aspect, width / height);
    gl.uniform1f(uniforms.pixelScale, 2 * pixelRatio);
    gl.bindBuffer(gl.ARRAY_BUFFER, guideBuffer);
    gl.vertexAttribPointer(position, 3, gl.FLOAT, false, 0, 0);
    const axes = [[0.95, 0.41, 0.43], [0.36, 0.86, 0.56], [0.35, 0.67, 1]];
    axes.forEach(([r, g, b], i) => {
      gl.uniform4f(uniforms.color, r, g, b, 1);
      gl.drawArrays(gl.LINES, gridSize + 2 * i, 2);
    });
    gl.uniform4f(uniforms.color, 0.17, 0.23, 0.33, 1);
    gl.drawArrays(gl.LINES, 0, gridSize);

    if (pointCount) {
      gl.bindBuffer(gl.ARRAY_BUFFER, pointBuffer);
      gl.vertexAttribPointer(position, 3, gl.FLOAT, false, 0, 0);
      gl.uniform4f(uniforms.color, 0, 0, 0, 0);
      gl.drawArrays(gl.POINTS, 0, pointCount);
      if (poses) {
        gl.disable(gl.DEPTH_TEST);
        gl.bindBuffer(gl.ARRAY_BUFFER, trackBuffer);
        gl.vertexAttribPointer(position, 3, gl.FLOAT, false, 0, 0);
        gl.uniform4f(uniforms.color, .2, 1, .78, 1);
        gl.drawArrays(gl.LINE_STRIP, 0, Number(slider.value)+1);
        gl.uniform1f(uniforms.pixelScale, 10 * pixelRatio);
        gl.drawArrays(gl.POINTS, Number(slider.value), 1);
        gl.enable(gl.DEPTH_TEST);
      }
    }
  }

  function scheduleDraw() {
    if (!drawing) requestAnimationFrame(draw);
    drawing = true;
  }

  function orbit(dx, dy) {
    yaw -= dx * 0.008;
    pitch = Math.max(-1.52, Math.min(1.52, pitch + dy * 0.008));
    scheduleDraw();
  }

  function zoom(delta) {
    distance = Math.max(0.6, Math.min(160, distance * Math.exp(delta * 0.0015)));
    scheduleDraw();
  }

  let pointer;
  canvas.addEventListener("pointerdown", event => {
    if (!event.isPrimary || event.button !== 0) return;
    pointer = {id: event.pointerId, x: event.clientX, y: event.clientY};
    canvas.setPointerCapture(pointer.id);
  });
  canvas.addEventListener("pointermove", event => {
    if (event.pointerId !== pointer?.id) return;
    orbit(event.clientX - pointer.x, event.clientY - pointer.y);
    pointer.x = event.clientX;
    pointer.y = event.clientY;
  });
  canvas.addEventListener("lostpointercapture", () => { pointer = undefined; });
  canvas.addEventListener("wheel", event => {
    event.preventDefault();
    zoom(event.deltaY * (event.deltaMode === 1 ? 20 : 1));
  }, { passive: false });
  canvas.addEventListener("keydown", event => {
    const actions = {
      ArrowLeft: () => orbit(-30, 0), ArrowRight: () => orbit(30, 0),
      ArrowUp: () => orbit(0, -30), ArrowDown: () => orbit(0, 30),
      "+": () => zoom(-100), "=": () => zoom(-100), "-": () => zoom(100),
    };
    if (!Object.hasOwn(actions, event.key)) return;
    event.preventDefault();
    actions[event.key]();
  });
  reset.addEventListener("click", () => {
    yaw = 0.78;
    pitch = 0.55;
    distance = poses && !lio ? 8 : 12;
    scheduleDraw();
  });
  new ResizeObserver(scheduleDraw).observe(canvas);

  const byId = id => document.getElementById(id);
  const slider = byId("frame"), play = byId("play"), warning = byId("warning");
  const trackBuffer = gl.createBuffer();
  let poses = null, timer, pollTimer, selection = 0, lio = false, sliced = false;
  function slice(enabled) {
    sliced = enabled;
    byId("slice").textContent = sliced ? "显示顶面" : "隐藏顶面";
    scheduleDraw();
  }
  byId("slice").onclick = () => slice(!sliced);
  function pause() {
    clearTimeout(timer);
    play.textContent = "播放";
  }
  function seek(index) {
    slider.value = index;
    const p = poses[index];
    const [x,y,z] = p.map_T_sensor.map(row => row[3]*1000);
    const t = (p.stamp_ns-poses[0].stamp_ns)/1e9;
    byId("progress").textContent = (index+1)+" / "+poses.length+" 帧 · "+t.toFixed(2)+" s";
    const stage = p.stage === "map" ? "建图" : "定位";
    const quality = lio && p.stage === "map" ? "FAST-LIO · 机体估计位姿" : p.rmse_m === null ? "参考原点" :
      "残差 "+(p.rmse_m*1000).toFixed(2)+" mm · 重叠率 "+(p.overlap*100).toFixed(2)+"%";
    byId("metrics").textContent = stage+" · "+quality+" ｜ XYZ ("+
      [x,y,z].map(v => v.toFixed(2)).join(", ")+") mm";
    scheduleDraw();
  }
  function advance(i) {
    seek(i);
    if (i+1 === poses.length) return pause();
    play.textContent = "暂停";
    timer = setTimeout(() => advance(i+1), (poses[i+1].stamp_ns-poses[i].stamp_ns)/1e6);
  }
  slider.oninput = () => { pause(); seek(Number(slider.value)); };
  play.onclick = () => {
    if (play.textContent === "暂停") return pause();
    advance(Number(slider.value) === poses.length-1 ? 0 : Number(slider.value));
  };
  byId("top").onclick = () => { yaw = -Math.PI/2; pitch = Math.PI/2; scheduleDraw(); };
  byId("return").onclick = () => location.reload();
  byId("load").onclick = () => {
    warning.hidden = false;
    warning.textContent = "请同时选择同一目录中的 map.ply 和 trajectory.json";
    byId("files").click();
  };
  async function openMap(files) {
    const request = ++selection;
    try {
      const map = files.find(f => f.name === "map.ply");
      const trajectory = files.find(f => f.name === "trajectory.json");
      if (files.length !== 2 || !map || !trajectory) throw Error("请同时选择 map.ply 和 trajectory.json");
      if (map.size > 64*1024**2 || trajectory.size > 16*1024**2) throw Error("地图或轨迹超过浏览器预览上限");
      const local = await readLocalMap(await map.arrayBuffer(), JSON.parse(await trajectory.text()));
      if (request !== selection) return;
      clearTimeout(pollTimer);
      pause();
      poses = local.poses;
      lio = local.lio;
      pointCount = local.points.length/3;
      gl.bindBuffer(gl.ARRAY_BUFFER, pointBuffer);
      gl.bufferData(gl.ARRAY_BUFFER, local.points, gl.STATIC_DRAW);
      gl.bindBuffer(gl.ARRAY_BUFFER, trackBuffer);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(poses.flatMap(p =>
        p.map_T_sensor.slice(0,3).map(row => row[3]))), gl.STATIC_DRAW);
      statusLabel.dataset.state = "map";
      statusLabel.textContent = "离线地图 · 未标定";
      notice.hidden = warning.hidden = true;
      byId("replay").hidden = false;
      byId("return").hidden = Boolean(window.embeddedMap);
      slider.max = poses.length-1;
      topic.textContent = lio ? "青色轨迹为机体估计位置 · 未验证闭环" : "青色标记为雷达位置 · 轨迹按真实比例显示";
      if (local.lio && poses.at(-1).stage === "localize") {
        topic.textContent = "移动段建图 · 停稳后逐帧匹配冻结地图 · 未验证闭环";
        stats.textContent = pointCount.toLocaleString()+" 点 · FAST-LIO + ICP";
      } else {
        stats.textContent = pointCount.toLocaleString()+(lio ? " 点 · FAST-LIO" : " 点 · 局部 ICP");
      }
      distance = lio ? 12 : 8;
      byId("slice").hidden = !lio;
      slice(lio);
      if (lio) { yaw = -Math.PI/2; pitch = Math.PI/2; }
      seek(lio ? poses.length-1 : 0);
    } catch (error) {
      if (request !== selection) return;
      warning.hidden = false;
      warning.textContent = error instanceof SyntaxError ? "轨迹 JSON 无法解析" : error.message;
    }
  }
  byId("files").onchange = event => {
    openMap(Array.from(event.target.files));
    event.target.value = "";
  };
  if (window.embeddedMap) {
    const {ply, json} = window.embeddedMap;
    openMap([new File([Uint8Array.from(atob(ply), c => c.charCodeAt(0))], "map.ply"),
             new File([Uint8Array.from(atob(json), c => c.charCodeAt(0))], "trajectory.json")]);
    return;
  }

  let tag;
  async function poll() {
    try {
      const response = await fetch("/cloud", {
        cache: "no-store",
        headers: tag ? { "If-None-Match": tag } : {},
        signal: AbortSignal.timeout(2500),
      });
      if (poses) return;
      if (!response.ok && response.status !== 304) throw Error(response.status);
      topic.textContent = decodeURIComponent(response.headers.get("X-Cloud-Topic") || "");
      const state = response.headers.get("X-Cloud-State");
      if (response.status === 200) {
        const points = new Float32Array(await response.arrayBuffer());
        if (poses) return;
        if (points.length % 3 !== 0) throw Error("点云帧长度错误");
        pointCount = points.length / 3;
        gl.bindBuffer(gl.ARRAY_BUFFER, pointBuffer);
        gl.bufferData(gl.ARRAY_BUFFER, points, gl.DYNAMIC_DRAW);
        const sequence = response.headers.get("X-Cloud-Sequence");
        const frame = decodeURIComponent(response.headers.get("X-Cloud-Frame") || "");
        stats.textContent = [frame, `${pointCount.toLocaleString()} 点`, `第 ${sequence} 帧`].filter(Boolean).join(" ／ ");
        tag = response.headers.get("ETag");
        scheduleDraw();
      } else if (response.status === 204) {
        tag = undefined;
        stats.textContent = "";
        if (pointCount) {
          pointCount = 0;
          scheduleDraw();
        }
      }
      if (state) showStatus(state);
    } catch {
      if (poses) return;
      tag = undefined;
      pointCount = 0;
      stats.textContent = "";
      scheduleDraw();
      showStatus("offline");
    } finally {
      if (!poses) pollTimer = setTimeout(poll, 75);
    }
  }
  showStatus("waiting");
  poll();
}

try {
  start();
} catch (error) {
  console.error(error);
  showStatus("error");
  reset.disabled = true;
}
