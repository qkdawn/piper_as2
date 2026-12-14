// Dashboards started before the navigation API was added still serve this module.
if (location.hash === '#map') {
  location.replace('http://127.0.0.1:8780/?replay=latest#map')
} else if (document.getElementById('power')) {
  await import('/nav/app.js')
} else {
  location.replace('http://127.0.0.1:8766/')
}
