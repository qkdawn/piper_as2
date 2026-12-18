// Derive the environment from the destination. A bookmarked page must never
// re-use a previous tab's control authority or silently open live capture.
export function workspaceRoute({name, path, query, hash}) {
  const simulation = name==='navigation'
  const env = simulation || (name==='data' && query.env==='sim') ? 'sim' : 'real'
  if (name==='driving' && hash==='#patrol') return {env,page:'patrol',active:'map'}
  if (simulation) {
    const physics = query.mode==='mujoco'
    const active = hash==='#capture' ? 'collect' : hash==='#nav' || path==='/lab' ? 'map' : 'operate'
    return {env, page:physics?'physics':'navigation', active:physics?'operate':active}
  }
  if (name==='data') {
    if (![query.replay].flat().some(Boolean)) return {env,page:'collect',active:'collect'}
    if (/^#map(?:\/|$)/.test(hash)) {
      const planning = /^#map\/plan(?:\/|$)/.test(hash)
      const building = /^#map\/(live|onboard|offline)(?:\/|$)/.test(hash)
      return {env,page:'map',active:planning?'map':building?'collect':'replay'}
    }
    return {env,page:'replay',active:'replay'}
  }
  return {env,page:name,active:'operate'}
}

export function workspaceLinks(env, standalone, mapId, site) {
  const base = standalone ? 'http://127.0.0.1:8765' : ''
  const sim = env==='sim'
  const data = standalone ? '/' : '/sensors/'
  const replay = data+'?replay=latest'+(sim?'&env=sim':'')
  const plan = replay+'#map/plan'
  const lab = base+'/simulation'
  return {
    operate:sim?lab:base+'/real',
    collect:sim?lab+'#capture':data,
    map:sim&&!site?lab+'#nav':plan+(mapId?'/'+encodeURIComponent(mapId):''),
    replay:replay+'#library', plan, lab:lab+'#nav',
    onboard:replay+'#map/onboard',offline:replay+'#map/offline',view:replay+'#map',
  }
}
