import test from 'node:test'
import assert from 'node:assert/strict'
import {createRequire} from 'node:module'
import {useRtc} from '../frontend/src/stores/rtc.js'

const {createPinia} = createRequire(new URL('../frontend/package.json', import.meta.url))('pinia')

// Exercise the real store and handshake ordering, without opening any sockets.
test('remote negotiation waits for device selection and configures TURN before gathering ICE', async t => {
  const sent = []
  let socket, peer, select
  globalThis.window = new EventTarget()
  globalThis.location = new URL('http://127.0.0.1:8765/')
  globalThis.MediaStream = class { getTracks() { return [] } }
  globalThis.WebSocket = class {
    constructor() { socket = this }
    send(data) { sent.push(JSON.parse(data)) }
    receive(message) { return this.onmessage({data:JSON.stringify(message)}) }
    close() {}
  }
  globalThis.RTCPeerConnection = class {
    constructor() { peer = this }
    iceGatheringState = 'complete'
    createDataChannel() { return {} }
    addTransceiver() {}
    setConfiguration(config) { this.config = config }
    createOffer() { return {sdp:this.config.iceServers[0].urls} }
    setLocalDescription(value) { this.localDescription = value }
    close() {}
  }
  const rtc = useRtc(createPinia())
  t.after(() => { rtc.close(); rtc.$dispose() })
  const login = {mode:'STA-T', region:'cn', email:'test@example.org', password:'fake'}
  const result = rtc.connect({...login}, (devices, choose) => { select = () => choose(devices[0].sn) })
  await socket.onopen()
  await socket.receive({devices:[{sn:'AS200001'}]})
  assert.deepEqual(sent, [login])
  assert.equal(peer.localDescription, undefined)
  select()
  await socket.receive({iceServer:{urls:'turn:example.org', username:'user', credential:'temp'}})
  assert.deepEqual(sent.slice(1), [{serial:'AS200001'}, {sdp:'turn:example.org'}])
  assert.equal(rtc.connected, false)
  rtc.close()
  await assert.rejects(result, /连接已断开/)
  select()
  assert.equal(sent.length, 3)
})
