import {createApp} from 'vue'
import Walk from './navigation/Walk.vue'

async function load(){
  const grid=JSON.parse(document.getElementById('grid').textContent)
  if(grid)return grid
  const response=await fetch(location.pathname.startsWith('/sensors/')?'/sensors/walk/data.json':'/walk/data.json')
  if(response.ok)return response.json()
}
load().then(map=>{
  if(map)createApp(Walk,{map}).mount('#app')
})
