// Dashboards started before the navigation API was added still serve this module.
if (document.getElementById('power')) {
  const link = document.createElement('a')
  link.href = document.querySelector('script[data-walk]')?.dataset.walk || 'http://127.0.0.1:8772/walk'
  link.textContent = '真实地图·离线规划'
  const modes = document.querySelector('.simModes') || document.querySelector('.toolbar')
  if (modes) modes.insertBefore(link, modes.querySelector('.spacer'))
  await import('/nav/app.js')
} else {
  location.replace('http://127.0.0.1:8766/')
}
