<template>
  <div>
    <div class="header-row">
      <h2>配置模板管理</h2>
      <div style="display:flex;gap:8px;align-items:center">
        <el-radio-group v-model="filterMine" size="small" @change="loadTemplates">
          <el-radio-button :value="false">全部</el-radio-button>
          <el-radio-button :value="true">我创建的</el-radio-button>
        </el-radio-group>
        <el-radio-group v-model="filterKind" size="small" @change="loadTemplates">
          <el-radio-button value="">全部类型</el-radio-button>
          <el-radio-button value="agent">智能体</el-radio-button>
          <el-radio-button value="operator">算子</el-radio-button>
        </el-radio-group>
        <el-button type="primary" @click="openCreateDialog()">
          <el-icon><Plus /></el-icon> 新建模板
        </el-button>
      </div>
    </div>
    <div class="tip">配置模板是共享的：所有人都能查看和选用，创建者和管理员可以修改。模板里不保存任何 Key，Key 在启动任务时按节点填写。</div>

    <div class="glass-card" style="padding:0;overflow:hidden">
      <el-table :data="templates" v-loading="loading" stripe style="width:100%" border>
        <el-table-column prop="name" label="模板名称" min-width="160" />
        <el-table-column label="类型" width="110">
          <template #default="{row}">
            <el-tag v-if="row.kind === 'operator'" type="warning" size="small">算子 · {{ row.params.step_type || 'reformat' }}</el-tag>
            <el-tag v-else size="small">智能体</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="Harness" width="120">
          <template #default="{row}">
            <el-tag v-if="row.kind !== 'operator'" :style="harnessStore.tagStyle(row.harness_type)" size="small">{{ harnessStore.label(row.harness_type) }}</el-tag>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="摘要" min-width="260" show-overflow-tooltip>
          <template #default="{row}">{{ summary(row) }}</template>
        </el-table-column>
        <el-table-column prop="owner" label="创建者" width="110" />
        <el-table-column label="默认" width="70" align="center">
          <template #default="{row}">
            <el-tag v-if="row.is_default && row.owner === me" type="success" size="small">默认</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="更新时间" width="150">
          <template #default="{row}">{{ String(row.updated_at || '').replace('T', ' ').slice(0, 16) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="300" fixed="right">
          <template #default="{row}">
            <div style="display:flex;align-items:center;gap:4px">
              <el-button size="small" @click="openEditDialog(row)">{{ row.can_edit ? '编辑' : '查看' }}</el-button>
              <el-button size="small" @click="copyTemplate(row)">复制</el-button>
              <el-button size="small" type="success" v-if="row.kind !== 'operator' && row.owner === me && !row.is_default" @click="setDefault(row)">设默认</el-button>
              <el-button size="small" type="danger" v-if="row.can_edit" @click="deleteTemplate(row)">删除</el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="dialogVisible" :title="dialogTitle" width="760px" destroy-on-close>
      <el-form label-width="130px" :disabled="readonly">
        <el-form-item label="模板名称" required>
          <el-input v-model="name" placeholder="例如：claude-code rollout" />
        </el-form-item>
        <el-form-item label="模板类型">
          <el-radio-group v-model="kind" :disabled="readonly || isEditing" @change="onKindChange">
            <el-radio value="agent">智能体模板（rollout 节点）</el-radio>
            <el-radio value="operator">算子模板（reformat 等）</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="kind === 'operator'" label="步骤类型">
          <el-select v-model="params.step_type" :disabled="readonly || isEditing" style="width:220px">
            <el-option v-for="t in operatorTypes" :key="t.type" :label="`${t.label}（${t.type}）`" :value="t.type" />
          </el-select>
        </el-form-item>

        <el-tabs v-model="activeTab" style="margin-top:8px">
          <el-tab-pane label="Harness 配置" name="harness">
            <el-form-item label="模型 Base URL">
              <el-input v-model="form.model_base_url" :placeholder="['opencode','pi','codex','grok','taichu','codebuddy'].includes(form.harness_type) ? '例如：http://192.168.30.95:8084（自动补 /v1）' : '例如：http://192.168.30.95:8084'" />
            </el-form-item>
            <el-form-item label="Invite Code">
              <el-input v-model="form.invite_code" placeholder="pangu" />
            </el-form-item>
            <el-form-item v-if="['openclaw','opencode','pi','dsh','hermes','grok','jiuwenswarm-dev','jiuwenswarm-xiaoyi'].includes(form.harness_type)" label="API 类型">
              <el-select v-model="form.model_api_type" clearable style="width:100%">
                <el-option label="Anthropic Messages" value="anthropic-messages" />
                <el-option label="OpenAI Completions" value="openai-completions" />
              </el-select>
            </el-form-item>
            <el-form-item label="模型 ID">
              <el-input v-model="form.model_id" placeholder="例如：claude-opus-4-7-thinking" />
            </el-form-item>
          </el-tab-pane>

          <el-tab-pane label="用户模拟配置" name="agents">
            <div class="agent-tabs-header">
              <el-button size="small" text type="primary" @click="addAgent"><el-icon><Plus /></el-icon></el-button>
            </div>
            <el-tabs v-model="activeAgentTab" type="card" @tab-remove="removeAgentTab">
              <el-tab-pane v-for="(ag, idx) in agents" :key="idx" :label="ag.name || '未命名'" :name="String(idx)" :closable="idx !== 0">
                <el-form-item label="Agent 名称">
                  <el-input v-model="ag.name" placeholder="例如：user_simulator" />
                </el-form-item>
                <el-form-item label="Base URL">
                  <el-input v-model="ag.base_url" placeholder="例如：http://192.168.30.95:8084" />
                </el-form-item>
                <el-form-item label="API Key">
                  <div style="display:flex;gap:8px;width:100%">
                    <el-input v-model="ag.api_key" placeholder="留空则无" style="flex:1" show-password />
                    <el-button type="primary" @click="openKeyDialog(idx)">新建KEY</el-button>
                  </div>
                  <div v-if="ag.api_key" style="font-size:12px;color:#999;margin-top:4px">
                    {{ ag.api_key.length > 8 ? ag.api_key.slice(0, 4) + '****' + ag.api_key.slice(-4) : '' }}
                  </div>
                </el-form-item>
                <el-form-item label="API 类型">
                  <el-select v-model="ag.api" clearable style="width:100%">
                    <el-option label="OpenAI Completions" value="openai-completions" />
                    <el-option label="Anthropic Messages" value="anthropic-messages" />
                  </el-select>
                </el-form-item>
                <el-form-item label="模型 ID">
                  <el-input v-model="ag.model" placeholder="例如：gemini-3-flash-preview" />
                </el-form-item>
              </el-tab-pane>
            </el-tabs>
          </el-tab-pane>

          <el-tab-pane label="高级配置" name="advanced">
            <el-form-item label="镜像名称">
              <el-select v-model="form.image_name" filterable allow-create default-first-option
                placeholder="选择或输入镜像地址" style="width:100%" clearable>
                <el-option v-for="img in imageList" :key="img.id" :label="img.name" :value="img.address"
                  :style="img.remark ? 'height:auto;line-height:1.5;padding-top:6px;padding-bottom:6px' : ''">
                  <div>
                    <span>{{ img.name }}</span>
                    <span style="float:right;color:#999;font-size:12px">{{ img.address.length > 40 ? '...' + img.address.slice(-40) : img.address }}</span>
                  </div>
                  <div v-if="img.remark" style="color:#999;font-size:12px;line-height:1.3;white-space:normal">{{ img.remark }}</div>
                </el-option>
              </el-select>
            </el-form-item>
            <el-form-item label="代码仓">
              <el-select v-model="form.code_repo_id" placeholder="选择代码仓（可选）" style="width:100%" clearable>
                <el-option v-for="repo in codeRepoList" :key="repo.id" :label="`${repo.name} / ${repo.version}`" :value="repo.id" />
              </el-select>
            </el-form-item>
          </el-tab-pane>
        </el-tabs>
      </el-form>
      <div v-if="readonly" class="tip">这是 {{ editingOwner }} 创建的模板，只能查看。可以点「复制为我的模板」后修改。</div>
      <ParamTabs :key="formKey" :params="params" :mode="kind" :step-type="params.step_type || 'reformat'" :readonly="readonly" />
      <template #footer>
        <el-button @click="dialogVisible = false">{{ readonly ? '关闭' : '取消' }}</el-button>
        <el-button v-if="readonly" type="primary" @click="copyFromDialog">复制为我的模板</el-button>
        <el-button v-else type="primary" :loading="saving" @click="saveTemplate">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import api from '../api'
import { useHarnessStore } from '../stores/harness'
import ParamTabs from '../components/ParamTabs.vue'

const harnessStore = useHarnessStore()
const me = localStorage.getItem('username') || ''
const templates = ref([])
const loading = ref(false)
const filterMine = ref(false)
const filterKind = ref('')
const stepTypes = ref([])
const operatorTypes = computed(() => stepTypes.value.filter(t => (t.sandbox?.allowed || []).includes('reuse') && !t.harness_start))

const dialogVisible = ref(false)
const isEditing = ref(false)
const readonly = ref(false)
const saving = ref(false)
const name = ref('')
const kind = ref('agent')
const editingOwner = ref('')
const formKey = ref(0)
let editingId = null
let copyFrom = null   // 复制：源模板 id，后端按它把打码的 invite_code 换回原文
const params = ref({})

const dialogTitle = computed(() => (readonly.value ? '查看模板' : isEditing.value ? '编辑模板' : '新建模板'))

const keyDialogVisible = ref(false)
const keyGenerating = ref(false)
const keyForm = ref({ invite_code: 'pangu', name: '' })
let keyTargetAgentIdx = -1

function openKeyDialog(agentIdx) {
  keyTargetAgentIdx = agentIdx
  const ag = agents.value[agentIdx]
  keyForm.value.invite_code = form.value.invite_code || 'pangu'
  keyForm.value.name = `${ag.name || 'agent'}-${form.value.name || 'template'}`
  keyDialogVisible.value = true
}

async function generateApiKey() {
  keyGenerating.value = true
  try {
    const baseUrl = agents.value[keyTargetAgentIdx]?.base_url || form.value.model_base_url
    const params = {
      invite_code: keyForm.value.invite_code,
      name: keyForm.value.name,
    }
    if (baseUrl) params.base_url = baseUrl
    const res = await api.post('/generate-api-key', null, { params })
    agents.value[keyTargetAgentIdx].api_key = res.api_key
    agents.value[keyTargetAgentIdx].api_key_name = res.key_name || keyForm.value.name
    ElMessage.success(`API Key 已生成: ${res.api_key.slice(0, 4)}****${res.api_key.slice(-4)}`)
    keyDialogVisible.value = false
  } catch {
  } finally {
    keyGenerating.value = false
  }
}

const defaultForm = () => ({
  name: '默认配置',
  harness_type: 'openclaw',
  model_base_url: '',
  invite_code: 'pangu',
  model_api_type: '',
  model_id: '',
  image_name: '',
  code_repo_id: null,
})
const form = ref(defaultForm())
const agents = ref([{ name: 'user_simulator', model: '', provider: '', base_url: '', api_key: '', api_key_name: '', api: '', invite_code: '' }])
function harnessColor(type) { return harnessStore.color(type) }
function harnessTagStyle(type) { return harnessStore.tagStyle(type) }
function harnessLabel(type) { return harnessStore.label(type) }

function addAgent() {
  agents.value.push({ name: '', model: '', provider: '', base_url: '', api_key: '', api_key_name: '', api: '', invite_code: '' })
  activeAgentTab.value = String(agents.value.length - 1)
}

function removeAgentTab(tabName) {
  const idx = parseInt(tabName)
  if (idx === 0) return
  agents.value.splice(idx, 1)
  if (parseInt(activeAgentTab.value) >= agents.value.length) {
    activeAgentTab.value = String(agents.value.length - 1)
  }
  return parts.join(' · ') || '（全部用缺省值）'
}

async function loadTemplates() {
  loading.value = true
  try {
    templates.value = await api.get('/config-templates', { params: { mine: filterMine.value, kind: filterKind.value } })
  } finally {
    loading.value = false
  }
}

function resetForm({ id = null, n = '', k = 'agent', p = {}, edit = false, ro = false, owner = '', from = null } = {}) {
  editingId = id
  copyFrom = from
  name.value = n
  kind.value = k
  isEditing.value = edit
  readonly.value = ro
  editingOwner.value = owner
  params.value = JSON.parse(JSON.stringify(p))
  if (k === 'operator' && !params.value.step_type) params.value.step_type = 'reformat'
  formKey.value += 1
  dialogVisible.value = true
}

function onKindChange() {
  // 两类模板字段不同，切换时清空
  params.value = kind.value === 'operator' ? { step_type: 'reformat' } : {}
  formKey.value += 1
}

function openCreateDialog() {
  isEditing.value = false
  editingId = null
  form.value = defaultForm()
  agents.value = [{ name: 'user_simulator', model: '', provider: '', base_url: '', api_key: '', api_key_name: '', api: '', invite_code: '' }]
  activeTab.value = 'harness'
  activeAgentTab.value = '0'
  dialogVisible.value = true
}
function openEditDialog(row) {
  isEditing.value = true
  editingId = row.id
  form.value = {
    name: row.name,
    harness_type: row.harness_type,
    model_base_url: row.model_base_url || '',
    invite_code: row.invite_code || 'pangu',
    model_api_type: row.model_api_type || '',
    model_id: row.model_id || '',
    image_name: row.image_name || '',
    code_repo_id: row.code_repo_id || null,
  }
  try {
    const parsed = JSON.parse(row.agents_json || '[]')
    agents.value = parsed.length ? parsed : [{ name: 'user_simulator', model: '', provider: '', base_url: '', api_key: '', api: '', invite_code: '' }]
  } catch {
    agents.value = [{ name: 'user_simulator', model: '', provider: '', base_url: '', api_key: '', api_key_name: '', api: '', invite_code: '' }]
  }
  activeTab.value = 'harness'
  activeAgentTab.value = '0'
  dialogVisible.value = true
}

async function saveTemplate() {
  if (!name.value.trim()) {
    ElMessage.warning('请输入模板名称')
    return
  }
  saving.value = true
  try {
    const payload = { name: name.value.trim(), params: JSON.parse(JSON.stringify(params.value)) }
    if (isEditing.value) {
      await api.put(`/config-templates/${editingId}`, payload)
      ElMessage.success('模板已更新')
    } else {
      await api.post('/config-templates', { ...payload, kind: kind.value, copy_from: copyFrom })
      ElMessage.success('模板已创建')
    }
    dialogVisible.value = false
    loadTemplates()
  } finally {
    saving.value = false
  }
}

async function setDefault(row) {
  await api.put(`/config-templates/${row.id}/set-default`)
  ElMessage.success('已设为默认模板（新建任务页自动带入）')
  loadTemplates()
}

async function deleteTemplate(row) {
  await ElMessageBox.confirm(`确认删除模板「${row.name}」？引用它的流水线节点会失效。`, '提示', { type: 'warning' })
  await api.delete(`/config-templates/${row.id}`)
  ElMessage.success('已删除')
  loadTemplates()
}

onMounted(() => {
  harnessStore.load()
  loadTemplates()
  api.get('/pipeline-templates/step-types').then(r => { stepTypes.value = r }).catch(() => {})
})
</script>

<style scoped>
.header-row { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
h2 { color: var(--text-primary); font-size: 24px; font-weight: 700; }
.tip { font-size: 12px; color: #999; margin: 0 0 12px; }
.muted { color: #bbb; }
</style>
