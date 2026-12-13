// Dashboards started before the navigation API was added still serve this module.
if (document.getElementById('power')) {
  await import('/nav/app.js')
} else {
  location.replace('http://127.0.0.1:8766/')
}
