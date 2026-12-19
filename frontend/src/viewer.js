import {createApp} from 'vue'
import Viewer from './mapping/Viewer.vue'

const embedded = JSON.parse(document.getElementById('map-data').textContent)
createApp(Viewer, {embedded}).mount(document.body)
