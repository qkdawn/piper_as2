import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

const js = readFileSync(new URL("../script/pointcloud/viewer.js", import.meta.url), "utf8");
import {PLYLoader} from "../.cache/sensors/assets/node_modules/three/examples/jsm/loaders/PLYLoader.js";
const parse = runInNewContext(js.slice(0, js.indexOf("function start(")) + "\nreadLocalMap",
  {document: {querySelector: () => null}, crypto, TextEncoder});
const read = (buf, meta) => parse(buf, meta, "ply", bytes =>
  new PLYLoader().parse(bytes).getAttribute("position").array);
async function fixture() {
  const header = new TextEncoder().encode("ply\nformat binary_little_endian 1.0\nelement vertex 1\n" +
    "property float x\nproperty float y\nproperty float z\nend_header\n");
  const bytes = new Uint8Array(header.length+12);
  bytes.set(header);
  const map_sha256 = Buffer.from(await crypto.subtle.digest("SHA-256", bytes)).toString("hex");
  const poses = [1,2].map(stamp_ns => ({stamp_ns, stage:"localize", rmse_m:.01, overlap:.98,
    map_T_sensor:[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]}));
  return [bytes.buffer, {method:"local_3d_icp", map_points:1, map_scans:0, localized:2, map_sha256, poses}];
}
test("local reference can contain only localization frames", async () => {
  const [buf, meta] = await fixture();
  assert.equal((await read(buf, meta)).points.length, 3);
  await assert.rejects(read(buf.slice(1), meta), /格式/);
  new Uint8Array(buf)[buf.byteLength-1] = 1;
  await assert.rejects(read(buf, meta), /校验/);
});
test("reject duplicate device times and invalid poses", async () => {
  const [buf, meta] = await fixture();
  meta.poses[1].stamp_ns = 1;
  await assert.rejects(read(buf, meta), /设备时间/);
  meta.poses[1].stamp_ns = 2;
  meta.poses[1].map_T_sensor[1][3] = NaN;
  await assert.rejects(read(buf, meta), /定位帧/);
});
test("FAST-LIO mapping frames need no invented ICP residual", async () => {
  const [buf, meta] = await fixture();
  Object.assign(meta,{method:"fast_lio",map_scans:2,localized:0});
  meta.poses.forEach(p=>Object.assign(p,{stage:"map",rmse_m:null,overlap:null}));
  assert.equal((await read(buf, meta)).lio, true);
  meta.poses[1].stage = "localize";
  await assert.rejects(read(buf,meta),/定位帧/);
});
test("hybrid replay separates mapping poses and localized scans", async () => {
  const [buf,meta] = await fixture();
  Object.assign(meta,{method:"fast_lio_icp",map_scans:1,localized:1});
  Object.assign(meta.poses[0],{stage:"map",rmse_m:null,overlap:null});
  assert.equal((await read(buf,meta)).lio,true);
  meta.poses[1].rmse_m = null;
  await assert.rejects(read(buf,meta), /定位帧/);
});
