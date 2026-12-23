<script setup>
import {computed, ref} from 'vue'
import DialogHeading from '../shared/components/DialogHeading.vue'

defineOptions({inheritAttrs:false})
const dialog = ref(), config = ref(), identity = ref(''), publicKey = ref('')
const busy = ref(''), error = ref(''), message = ref('')
const status = computed(() => {
  const data = config.value
  if(!data)return busy.value ? '读取中…' : '状态未知'
  if(!data.configured)return '未配置'
  return data.valid && data.present ? '已配置' : '待核对'
})
async function request(action){
  busy.value = action
  error.value = message.value = ''
  try {
    const payload = {action}
    if(action==='create')Object.assign(payload,{identity:identity.value,public:publicKey.value.trim().split(/\s+/).slice(0,2).join(' ')})
    if(action==='change')Object.assign(payload,{identity:identity.value,previous:config.value.identity})
    const response = await fetch('/api/orin/ssh',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)})
    const data = await response.json()
    if(!response.ok){
      error.value = response.status===404 ? '当前工作台缺少 SSH 设置接口，请重启本机工作台' : data.detail || data.error || '无法读取 SSH 设置'
      return
    }
    config.value = data
    identity.value = data.configured ? data.identity : data.keys.includes('id_ed25519_as2_edu')?'id_ed25519_as2_edu':''
    if(action==='test') message.value = '有线 SSH 登录成功 · unitree'
    if(action==='pair') message.value = '有线登录和配对已确认。连接 AS2 后可在机载管理查看无线连接状态。'
    if(['change','create'].includes(action) && data.valid)message.value = '已保存到本机，尚未验证登录'
  } catch {
    error.value = '无法访问本机工作台，请检查服务后重试'
  } finally {
    busy.value = ''
  }
}
function refresh(){
  if(busy.value)return
  config.value = null
  request('status')
}
defineExpose({refresh})
function open(){
  publicKey.value = ''
  dialog.value.showModal()
  refresh()
}
</script>

<template>
  <button v-bind="$attrs" type="button" aria-haspopup="dialog" @click="open"><slot :status="status">机载 SSH 设置</slot></button>
  <Teleport to="body">
    <dialog class="ws-modal ssh-setup" ref="dialog" aria-label="机载 SSH 设置" @keydown.stop
      @cancel="busy && $event.preventDefault()">
      <DialogHeading title="机载 SSH 设置" :busy="!!busy" @close="dialog.close()"/>
      <form @submit.prevent="request(config?.configured?'change':'create')">
        <template v-if="config">
          <div class="line"><strong>默认设备 · Orin</strong><span>本机别名 as2-edu</span></div>
          <div class="address"><code>{{config.user}}@{{config.host}}:{{config.port}}</code></div>
          <template v-if="config.configured">
            <div v-if="!config.editable" class="line">登录密钥 <code>{{config.identity || '未指定'}}</code></div>
            <p v-if="!config.valid" class="warn">目标与项目默认的 unitree@192.168.123.18:22 不符，请核对本机配置。</p>
            <p v-else-if="!config.present" class="warn">未找到首选密钥文件，请检查 SSH 代理或本机密钥路径。</p>
            <p v-if="!config.editable">自定义 OpenSSH 配置，请编辑 <code>~/.ssh/config</code> 后刷新。</p>
          </template>
          <template v-if="!config.configured || config.editable">
            <label>本机登录密钥
              <select v-model="identity" required :disabled="!!busy" @change="message=error=''">
                <option value="" disabled>选择 ~/.ssh 下的密钥对</option>
                <option v-if="config.identity && !config.keys.includes(config.identity)" disabled :value="config.identity">{{config.identity}}</option>
                <option v-for="name in config.keys" :key="name">{{name}}</option>
              </select>
            </label>
            <details :open="!config.keys.length">
              <summary>如何准备登录密钥？</summary>
              <p>在 PowerShell 生成个人密钥，已有密钥可跳过。请勿覆盖原文件。生成后刷新列表。</p>
              <code>New-Item -ItemType Directory -Force "$HOME/.ssh"<br>ssh-keygen -t ed25519 -f "$HOME/.ssh/id_ed25519_as2_edu"</code>
              <p>请管理员将你的 .pub 公钥加入 Orin 的 unitree 账号。带口令的密钥需先在本机 SSH 代理中解锁。</p>
            </details>
          </template>
          <template v-if="!config.configured">
            <label>机载主机公钥
              <input v-model="publicKey" required pattern="ssh-ed25519\s+.*" placeholder="ssh-ed25519 AAAA…" autocomplete="off" spellcheck="false" :disabled="!!busy">
            </label>
            <p>向管理员索取已核验的 Orin 主机公钥（ssh_host_ed25519_key.pub）。保存将向本机 ~/.ssh/config 添加别名并记录主机身份。</p>
          </template>
        <div class="line pairing">
          <div>无线 SSH <span>{{config.paired?'本机已有配对文件':'本机未配对'}}</span></div>
          <button v-if="config.valid" type="button" class="ws-action"
            :disabled="!!busy || (config.editable && identity!==config.identity)" @click="request('pair')">
            {{busy==='pair'?'核对中…':config.paired?'通过网线核对':'通过网线配对'}}
          </button>
        </div>
        <p v-if="!config.valid">先配置个人登录密钥，再通过网线配对默认设备。</p>
        <p v-else-if="config.editable && identity!==config.identity">请先保存登录密钥。</p>
        <p v-else-if="!config.paired">用网线直连默认设备，使用已授权的个人密钥登录一次。配对后可通过 AS2 无线连接访问机载电脑。</p>
        <p v-if="!config.deviceConfigured">使用局域网或热点访问前，请在本机 .env 配置默认设备地址和 AES 密钥。</p>
        </template>
        <div role="status" :class="{warn:error}">{{error || message || (busy==='status'?'读取本机配置…':'')}}</div>
        <footer>
          <button type="button" class="ws-action" :disabled="!!busy" @click="request('status')">刷新配置</button>
          <button v-if="config?.configured && identity!==config.identity" class="ws-action primary" :disabled="!!busy">保存登录密钥</button>
          <button v-else-if="config?.configured" type="button" class="ws-action primary" :disabled="!!busy || !config.valid" @click="request('test')">{{busy==='test'?'登录中…':'测试有线登录'}}</button>
          <button v-else-if="config" class="ws-action primary" :disabled="!!busy || !identity || !publicKey.trim()">{{busy==='create'?'保存中…':'保存到本机'}}</button>
        </footer>
      </form>
    </dialog>
  </Teleport>
</template>

<style scoped>
.ssh-setup{width:454px;box-sizing:border-box}
form,label{display:grid;gap:12px}
label{gap:6px}
.line,footer{display:flex;align-items:center;justify-content:space-between;gap:10px}
.address{background:var(--tint);border-radius:8px;padding:12px}
code{font-size:13px;overflow-wrap:anywhere;user-select:text}
p,span,summary,[role=status]{margin:0;color:var(--muted);font-size:13px}
summary{cursor:pointer;color:var(--brand)}
details p{margin:6px 0}
select,input{box-sizing:border-box;width:100%;height:36px;padding:0 9px;background:var(--field);color:inherit;border:1px solid var(--edge);border-radius:7px;font:inherit}
.pairing{padding-top:14px;border-top:1px solid var(--edge)}
.warn{color:var(--danger)}
[role=status]:empty{display:none}
footer{justify-content:flex-end;margin-top:6px}
</style>
