<script setup>
import {computed,inject,onMounted,ref,shallowRef,watch} from 'vue'
import {SvgIcon} from '../workspace.js'
import {loadPatrols,loadResult,removePatrol,savePatrol} from '../services/patrolStore.js'
import {stamp} from './library.js'
import PatrolTrack from './PatrolTrack.vue'

const {hash}=defineProps({hash:String})
const emit=defineEmits(['show','notify'])
const bench=inject('bench')
const tabs={routes:'巡检路线',points:'巡检点',results:'任务结果'}
const states={arrived:'已到达',completed:'已完成',blocked:'受阻',failed:'未完成',paused:'已暂停',cancelled:'已取消',interrupted:'已中断'}
const actions={arrive:'仅到达',wait:'停留 5 秒',snapshot:'地图快照',dwell:'Nav2 停留'}
const tab=computed(()=>Object.hasOwn(tabs,hash.split('/')[1])?hash.split('/')[1]:'routes')
const kind=computed(()=>tab.value.slice(0,-1))
const show=(page,id='')=>emit('show','#patrol/'+page+(id?'/'+id:''))
const query=ref(''),busy=ref(false),error=ref(''),dialog=ref(),edit=ref(''),name=ref(''),issue=ref('')
const store=shallowRef({points:[],routes:[],results:[]})
const rows=computed(()=>{
  const term=query.value.toLocaleLowerCase().trim()
  return store.value[tab.value].filter(({name,binding:b})=>
    [name,b.name,b.id,b.version].some(v=>v.toLocaleLowerCase().includes(term)))
    .sort((a,b)=>(b.updated||b.created)-(a.updated||a.created))
})
const item=computed(()=>hash.split('/')[2]?rows.value.find(r=>r.id===hash.split('/')[2]):rows.value[0])
const pointIndex=computed(()=>new Map(store.value.points.map(row=>[row.id,row])))
const stops=computed(()=>item.value?.stops?.map(s=>({...pointIndex.value.get(s.pointId),action:s.action}))||[])
const usedBy=computed(()=>kind.value==='point'&&item.value?
  store.value.routes.filter(r=>r.stops.some(s=>s.pointId===item.value.id)):[])
const link=computed(()=>{
  if(!item.value||kind.value==='result')return
  const b=item.value.binding,scene=b.kind==='scene'
  const url=new URL(scene?bench.links.lab:bench.links.plan+'/'+encodeURIComponent(b.id),location.href)
  url.searchParams.set(kind.value==='point'?'patrolPoint':'patrolRoute',item.value.id)
  return url.href
})
const xy=p=>p.x.toFixed(2)+' / '+p.y.toFixed(2)+' m'
const summary=row=>kind.value==='point'?xy(row):kind.value==='route'?row.stops.length+' 站 · '+row.loops+' 圈':
  states[row.status]+' · '+row.completed+' / '+row.total+' 站'
const mode=row=>row.binding.kind==='scene'?'仿真 · Nav2':row.environment==='sim'?'平面仿真':'真机界面 · 离线路径预览'
const result=shallowRef(null),trackError=ref('')
watch(tab,()=>{query.value=''})
watch(()=>hash,()=>dialog.value?.close())
watch(item,async (row,_,onCleanup)=>{
  trackError.value=''
  result.value=null
  if(!row||kind.value!=='result')return
  let current=true
  onCleanup(()=>{current=false})
  try{
    const response=await loadResult(row.id)
    if(current)result.value=response
  }catch(e){if(current)trackError.value=e.message}
})
async function refresh(){
  busy.value=true
  error.value=''
  try{store.value=await loadPatrols()}
  catch(e){error.value=e.message}
  finally{busy.value=false}
}
onMounted(refresh)
function prompt(action){
  edit.value=action
  name.value=item.value.name
  issue.value=''
  dialog.value.showModal()
}
async function submit(){
  if(busy.value||!item.value)return
  busy.value=true
  issue.value=''
  try{
    const remove=edit.value==='delete'
    const revision=store.value.revision
    store.value=remove?await removePatrol(kind.value,item.value.id,revision):
      await savePatrol(kind.value,{...item.value,name:name.value},revision)
    dialog.value.close()
    query.value=''
    if(remove)show(tab.value)
    emit('notify',remove?'已删除':'名称已保存')
  }catch(e){issue.value=e.message}
  finally{busy.value=false}
}
</script>

<template>
  <div id="patrolDesk">
    <div class="libraryFilters">
      <div class="patrolTabs" role="group" aria-label="巡检管理">
        <button v-for="(title,key) in tabs" :key="key" :data-kind="key" :aria-pressed="tab===key" @click="show(key)">
          {{ title }}<small>{{ store[key].length }}</small>
        </button>
      </div>
      <label class="librarySearch"><SvgIcon name="find"/><input type="search" v-model="query" placeholder="搜索名称、地图或版本" aria-label="搜索巡检数据"></label>
      <button class="ws-tool" title="刷新巡检数据" aria-label="刷新巡检数据" :disabled="busy" @click="refresh"><SvgIcon name="reset"/></button>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="patrolSplit">
      <div class="patrolList">
        <div class="patrolRow colHead">
          <span>名称</span><span>地图</span><span>{{kind==='point'?'X / Y':kind==='route'?'巡检安排':'执行结果'}}</span>
          <span>{{kind==='result'?'记录时间':'修改时间'}}</span>
        </div>
        <button v-for="row in rows" :key="row.id" class="patrolRow" :data-id="row.id"
                :aria-pressed="row===item" @click="show(tab,row.id)">
          <b :title="row.name"><SvgIcon :name="kind==='point'?'focus':kind==='route'?'trail':'tasks'"/>{{ row.name }}</b>
          <span :title="row.binding.name">{{ row.binding.name }}</span>
          <span>{{ summary(row) }}</span>
          <span>{{ stamp(row.updated||row.created) }}</span>
        </button>
        <div v-if="!rows.length" class="patrolEmpty">
          <template v-if="busy">正在加载…</template>
          <template v-else-if="query">没有匹配的巡检数据</template>
          <template v-else-if="!error">
            <SvgIcon name="trail" :size="34"/>
            <b>还没有{{tabs[tab]}}</b>
            <span>{{kind==='result'?'任务结束后可在这里复查进度和轨迹。':'前往导航巡检，在地图上选择位置后保存。'}}</span>
            <a :href="bench.links.map">前往导航巡检 <SvgIcon name="next" :size="13"/></a>
          </template>
        </div>
      </div>
      <aside v-if="item" class="patrolDetail">
        <div class="ws-heading">
          <h2>{{ item.name }}</h2>
          <button v-if="kind!=='result'" class="ws-tool" aria-label="重命名" :disabled="busy" @click="prompt('rename')"><SvgIcon name="edit"/></button>
          <button class="ws-tool warn" aria-label="删除" :title="usedBy.length?'请先从相关路线移除该点':'删除'"
                  :disabled="busy||!!usedBy.length" @click="prompt('delete')"><SvgIcon name="trash"/></button>
        </div>
        <template v-if="kind==='result'">
          <p v-if="trackError" role="alert">{{ trackError }}</p>
          <PatrolTrack v-else-if="result" :points="result.track" trace/>
          <dl>
            <dt>执行环境</dt><dd>{{ mode(item) }}</dd>
            <dt>执行进度</dt><dd>{{ summary(item) }}</dd>
            <template v-if="item.duration!=null"><dt>用时</dt><dd>{{ item.duration.toFixed(1) }} s</dd></template>
            <template v-if="item.message"><dt>备注</dt><dd>{{ item.message }}</dd></template>
          </dl>
        </template>
        <PatrolTrack v-if="kind==='route'" :points="stops.map(p=>[p.x,p.y])"/>
        <dl>
          <dt>{{item.binding.kind==='scene'?'仿真场景':'导航地图'}}</dt><dd>{{ item.binding.name }}</dd>
          <dt>地图版本</dt><dd :title="item.binding.version">{{ item.binding.version.slice(0,16) }}</dd>
          <dt>坐标系</dt><dd>{{ item.binding.frame }}</dd>
          <template v-if="kind==='point'">
            <dt>X / Y</dt><dd>{{ xy(item) }}</dd><dt>朝向</dt><dd>{{item.yaw===null?'沿入站方向':item.yaw+'°'}}</dd>
          </template>
        </dl>
        <template v-if="link">
          <a :href="link" class="dcPrimary" id="openPatrol">在{{item.binding.kind==='scene'?'仿真':''}}导航中打开</a>
          <p v-if="item.binding.kind==='scene'">请手动选择对应场景并核对地图版本。</p>
        </template>
        <template v-if="kind==='route'">
          <h3>到站动作 · {{ item.loops }} 圈</h3>
          <button v-for="(stop,i) in stops" :key="i" class="reference" @click="show('points',stop.id)">
            <span>{{i+1}}　{{stop.name}}</span><small>{{actions[stop.action]}}</small><SvgIcon name="next" :size="13"/>
          </button>
        </template>
        <template v-if="usedBy.length">
          <h3>引用路线 · {{ usedBy.length }}</h3>
          <button class="reference" v-for="r in usedBy" :key="r.id" @click="show('routes',r.id)">
            <span>{{r.name}}</span><SvgIcon name="next" :size="13"/>
          </button>
          <p>从所有路线移除此点后才能删除。</p>
        </template>
      </aside>
      <p v-else-if="rows.length&&!query&&!busy">所选记录已移除，请重新选择。</p>
    </div>
    <dialog ref="dialog" class="ws-modal dcModal" @cancel="busy&&$event.preventDefault()">
      <form @submit.prevent="submit" v-if="item">
        <h2>{{ edit==='delete'?'删除'+tabs[tab]:'重命名' }}</h2>
        <p v-if="edit==='delete'">永久删除「{{ item.name }}」？此操作无法撤销。{{kind==='route'?'巡检点和已记录的执行结果会保留。':''}}</p>
        <input v-else autofocus type="text" maxlength="80" v-model.trim="name" aria-label="新名称">
        <p role="alert" v-if="issue">{{ issue }}</p>
        <div class="dcActions">
          <button type="button" :disabled="busy" @click="dialog.close()">取消</button>
          <button type="submit" :class="edit==='delete'?'warn':'dcPrimary'" :disabled="busy||!name">
            {{ edit==='delete'?'永久删除':'保存' }}
          </button>
        </div>
      </form>
    </dialog>
  </div>
</template>

<style scoped>
#patrolDesk{height:calc(100dvh - var(--bench-top,58px));background:white;color:var(--ink);display:flex;flex-direction:column}
.libraryFilters{min-height:55px}
.patrolTabs{display:flex;gap:22px;height:54px;margin-right:auto}
.patrolTabs button{background:none;border:0;border-radius:0;border-bottom:2px solid transparent;padding:1px 0;font-size:14px;color:var(--muted)}
.patrolTabs button[aria-pressed=true]{color:var(--brand);border-color:currentColor;font-weight:600}
.patrolTabs small{margin-left:6px;background:#eef3f9;border-radius:5px;padding:2px 5px}
.librarySearch{margin:0}
.patrolSplit{display:flex;min-height:0;flex:1}
.patrolList{flex:1;min-width:0;overflow:auto;container-type:inline-size}
.patrolRow{display:grid;width:100%;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr) minmax(130px,1fr) 150px;gap:14px;align-items:center;border:0;border-bottom:1px solid #ebf0f6;border-radius:0;padding:0 var(--pad);height:51px;background:white;text-align:left;color:var(--muted);font-size:13px}
.patrolRow b,.patrolRow span,.reference span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.patrolRow b{color:var(--ink);font-weight:500;font-size:14px}
.patrolRow svg{color:var(--brand);vertical-align:-3px;margin-right:9px}
.patrolRow:hover{background:#f6f9fd}
.patrolRow[aria-pressed=true]{background:#eaf2ff}
.colHead{height:38px;background:#f6f8fc;position:sticky;top:0}
@container (max-width:680px){.patrolRow{grid-template-columns:1fr 1fr minmax(125px,1fr)}.patrolRow span:last-child{display:none}}
@container (max-width:480px){.patrolRow{grid-template-columns:1fr}.patrolRow span:nth-child(n+2){display:none}}
.patrolEmpty{height:85%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;color:var(--muted)}
.patrolEmpty b{font-size:16px;color:var(--ink)}
.patrolEmpty a{display:flex;align-items:center;color:var(--brand)}
.patrolDetail{width:clamp(300px,30vw,410px);border-left:1px solid var(--edge);padding:var(--pad);overflow:auto;flex:none}
.patrolDetail .ws-heading{margin-bottom:14px;gap:6px}
.patrolDetail h2{font-size:16px;flex:1;overflow-wrap:anywhere}
.patrolDetail h3{font-size:14px;margin:22px 0 5px}
.patrolDetail dl{display:grid;grid-template-columns:auto 1fr;gap:10px 14px;padding-top:14px;border-top:1px solid var(--edge);font-size:13px}
.patrolDetail dd{overflow-wrap:anywhere}
#openPatrol{display:block;padding:8px;text-align:center}
.reference{display:flex;align-items:center;gap:6px;padding:9px 0;background:white;border:0;border-radius:0;border-bottom:1px solid #edf1f6;color:var(--brand);width:100%}
.reference span{text-align:left;flex:1}
.reference small,p{color:var(--muted);font-size:13px}
@media(max-height:820px){
  .patrolDetail{padding-block:13px}
  .patrolDetail .ws-heading{margin-bottom:10px}
  .patrolDetail dl{margin:10px 0;padding-top:10px;row-gap:7px}
  .patrolDetail h3{margin-top:14px}
  .reference{padding-block:7px}
}
p[role=alert]{color:#bc3025}
</style>
