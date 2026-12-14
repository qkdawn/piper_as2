// Compile trusted templates locally. No browser compiler, eval, or network dependency.
const {readFileSync, writeFileSync} = require('node:fs')
const {join} = require('node:path')
const assets = join(__dirname, '../.cache/sensors/assets')
const {compile, parse} = require(join(assets, 'node_modules/@vue/compiler-dom'))
const html = name => readFileSync(join(__dirname, '../web', name+'.html'), 'utf8')
// Reuse embedded panels from the server's HTML, including nested templates.
function panel(file, id) {
  const queue = [...parse(html(file)).children]
  for (const node of queue) {
    if (node.props?.some(p => p.name === 'id' && p.value?.content === id))
      return node.children.map(child => child.loc.source).join('')
    if (node.children) queue.push(...node.children)
  }
  throw Error('Missing template '+file+'#'+id)
}

const templates = {
  navigation: html('lab/index'),
  physics: html('physics').replace('{twin}', html('twin-panel')),
  mapping: html('sensors/ui/mapping'),
  library: panel('sensors/ui/replay-views', 'libraryTemplate'),
  transport: panel('sensors/ui/replay-views', 'transportBar'),
  captureTask: panel('sensors/ui/capture', 'taskDesk'),
  overview: html('overview').replace('{twin}', html('twin-panel')),
  diagnostics: panel('webrtc','diagnostics').replace('{{32}}', '{32}'),
  driveHud: html('drive-hud'),
  liveAccess: html('live-access'),
  telemetry: panel('live','telemetry'),
}
function render(source) {
  const {code} = compile(source, {prefixIdentifiers:true, hoistStatic:true, cacheHandlers:true})
  return '(() => {\n' + code + '\n})()'
}
const output = Object.entries(templates).map(([name, source]) => name + ': ' + render(source))
writeFileSync(join(__dirname, '../.cache/views.js'), 'const AS2Views = {\n'+output.join(',\n')+'\n}\n')
writeFileSync(join(__dirname, '../.cache/walk.js'), 'const WalkView = '+render(html('walk/panel'))+';\n')
