<script setup>
import {computed,ref,shallowRef,watch} from 'vue'
import {SvgIcon} from '../workspace.js'
import {fields} from './library.js'
import ResourcePreview from './ResourcePreview.vue'

const {item}=defineProps({item:Object})
const view=ref(),grid=shallowRef(),dimension=ref(item.hasGrid===false?3:2)
const track=ref(true),measure=ref(false),error=ref('')
watch(dimension,()=>{measure.value=false;error.value=''})
const details=computed(()=>{
  const g=grid.value,f=fields(item)
  return {地图名称:item.name,格式:item.format,建图方式:f['建图方式'],文件大小:f['文件大小'],创建时间:f['创建时间'],...(g&&{
    分辨率:g.resolution*100+' cm',地图尺寸:f['地图尺寸'],坐标系:'map',
    偏航角:+((g.yaw||0)*180/Math.PI).toFixed(3)+'°',原点:g.origin.map(n=>+n.toFixed(4)).join(' , ')+' m',来源录包:item.source
  })}
})
</script>

<template>
<div class="reviewTools">
  <div class="ws-switch" role="group" aria-label="地图视图">
    <button :disabled="item.hasGrid===false" :aria-pressed="dimension===2" @click="dimension=2">二维栅格</button>
    <button :disabled="!item.hasCloud" :aria-pressed="dimension===3" @click="dimension=3">三维点云</button>
  </div>
  <div class="mapReviewActions" role="group" aria-label="地图工具">
    <button v-if="dimension===2&&grid?.track?.length" :aria-pressed="track" @click="track=!track"><SvgIcon name="trail"/>轨迹</button>
    <button v-if="dimension===2" :aria-pressed="measure" @click="measure=!measure"><SvgIcon name="ruler"/>测距</button>
    <button title="重置视角" @click="view.reset()"><SvgIcon name="reset"/>复位</button>
    <a v-if="item.mode==='pcd'" :href="'./maps/export?id='+encodeURIComponent(item.id)" download>下载 PCD</a>
  </div>
</div>
<ResourcePreview ref="view" class="mapReview" :item="item" interactive :track="track" :measure="measure"
  :dimension="dimension" @grid="grid=$event" @error="error=$event"/>
<aside><h2>地图信息</h2><p v-if="error">{{ error }}</p>
  <dl><template v-for="(v,k) in details" :key="k"><dt>{{ k }}</dt><dd>{{ v??'—' }}</dd></template></dl>
</aside>
</template>
