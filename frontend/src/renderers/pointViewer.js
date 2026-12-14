export function pointViewer(canvas) {
  const gl = canvas.getContext("webgl", { alpha: false });
  if (!gl) throw Error("WebGL 不可用");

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
  const trackBuffer = gl.createBuffer();
  let frame = -1, sliced = false, drawing;

  function draw() {
    drawing = undefined;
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
      if (frame >= 0) {
        gl.disable(gl.DEPTH_TEST);
        gl.bindBuffer(gl.ARRAY_BUFFER, trackBuffer);
        gl.vertexAttribPointer(position, 3, gl.FLOAT, false, 0, 0);
        gl.uniform4f(uniforms.color, .2, 1, .78, 1);
        gl.drawArrays(gl.LINE_STRIP, 0, frame+1);
        gl.uniform1f(uniforms.pixelScale, 10 * pixelRatio);
        gl.drawArrays(gl.POINTS, frame, 1);
        gl.enable(gl.DEPTH_TEST);
      }
    }
  }

  function scheduleDraw() {
    drawing ??= requestAnimationFrame(draw);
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
  function press(event) {
    if (!event.isPrimary || event.button !== 0) return;
    pointer = {id: event.pointerId, x: event.clientX, y: event.clientY};
    canvas.setPointerCapture(pointer.id);
  }
  function move(event) {
    if (event.pointerId !== pointer?.id) return;
    orbit(event.clientX - pointer.x, event.clientY - pointer.y);
    pointer.x = event.clientX;
    pointer.y = event.clientY;
  }
  function release() { pointer = undefined; }
  function wheel(event) {
    zoom(event.deltaY * (event.deltaMode === 1 ? 20 : 1));
  }
  function keydown(event) {
    const actions = {
      ArrowLeft: () => orbit(-30, 0), ArrowRight: () => orbit(30, 0),
      ArrowUp: () => orbit(0, -30), ArrowDown: () => orbit(0, 30),
      "+": () => zoom(-100), "=": () => zoom(-100), "-": () => zoom(100),
    };
    if (!Object.hasOwn(actions, event.key)) return;
    event.preventDefault();
    actions[event.key]();
  }

  function upload(points, poses) {
    pointCount = points.length / 3;
    gl.bindBuffer(gl.ARRAY_BUFFER, pointBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, points, poses ? gl.STATIC_DRAW : gl.DYNAMIC_DRAW);
    if (poses) {
      gl.bindBuffer(gl.ARRAY_BUFFER, trackBuffer);
      const path = poses.flatMap(p => p.map_T_sensor.slice(0,3).map(row => row[3]));
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(path), gl.STATIC_DRAW);
    }
    scheduleDraw();
  }

  function reset(local = false, top = false) {
    yaw = top ? -Math.PI/2 : .78;
    pitch = top ? Math.PI/2 : .55;
    distance = local ? 8 : 12;
    scheduleDraw();
  }

  function dispose() {
    cancelAnimationFrame(drawing);
    for (const buffer of [pointBuffer, guideBuffer, trackBuffer]) gl.deleteBuffer(buffer);
    gl.deleteProgram(program);
    gl.getExtension("WEBGL_lose_context")?.loseContext();
  }
  return {
    press, move, release, wheel, keydown, scheduleDraw, upload, reset, dispose,
    clear() { pointCount = 0; scheduleDraw(); },
    top() { yaw = -Math.PI/2; pitch = Math.PI/2; scheduleDraw(); },
    seek(index, slice) { frame = index; sliced = slice; scheduleDraw(); },
  };
}
