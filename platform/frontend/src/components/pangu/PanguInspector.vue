<template>
  <div class="pg-ins">
    <div class="pg-ins-head">
      <span>执行详情</span>
      <button class="pg-ins-x" title="收起详情栏" @click="$emit('close')">×</button>
    </div>
    <nav class="pg-ins-tabs">
      <button v-for="t in TABS" :key="t.id" :class="{ on: tab === t.id }" @click="tab = t.id">
        {{ t.label }}
      </button>
    </nav>
    <div class="pg-ins-body">
      <!-- 概览：会话与当前窗口的元数据 + 评分依据 -->
      <template v-if="tab === 'overview'">
        <div v-for="row in overview" :key="row[0]" class="pg-ins-row">
          <span>{{ row[0] }}</span><span :title="String(row[1] ?? '')">{{ row[1] ?? '—' }}</span>
        </div>
        <div v-if="!overview.length" class="pg-ins-empty">暂无可展示的元数据。</div>
      </template>

      <!-- 系统提示词 / 工具：直接取窗口的 messages / tools（PanguML 才有） -->
      <template v-else-if="tab === 'system'">
        <pre v-if="systemPrompt" class="pg-ins-pre">{{ systemPrompt }}</pre>
        <div v-else class="pg-ins-empty">当前记录里没有系统提示词。</div>
      </template>
      <template v-else-if="tab === 'tools'">
        <pre v-if="toolsText" class="pg-ins-pre">{{ toolsText }}</pre>
        <div v-else class="pg-ins-empty">当前记录里没有工具定义。</div>
      </template>

      <!-- JSON：当前窗口 / ACTF 原文，格式化 + 高亮 -->
      <template v-else-if="tab === 'json'">
        <div v-if="jsonState && !jsonState.ok" class="pg-ins-warn">{{ jsonState.error }}</div>
        <pre class="pg-ins-pre pg-ins-json" v-html="jsonHtml" />
      </template>

      <!-- 分段差异：相邻 SFT 段的切分点与内容变化 -->
      <template v-else-if="tab === 'diff'">
        <div v-if="extraLoading" class="pg-ins-empty">正在加载分段…</div>
        <template v-else>
          <div v-if="!diff.ok" class="pg-ins-empty">{{ diff.note }}</div>
          <template v-else>
            <select v-if="segOptions.length > 1" v-model.number="diffIndex" class="pg-ins-select">
              <option v-for="o in segOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
            </select>
            <p class="pg-ins-sub">{{ diff.summary }}</p>
            <p v-if="diff.note" class="pg-ins-sub">{{ diff.note }}</p>
            <pre v-if="diff.boundaryEventId" class="pg-ins-pre">{{ diff.boundaryEventId }}</pre>
            <template v-for="d in diff.diffs" :key="d.label">
              <h4 class="pg-ins-h">{{ d.label }}</h4>
              <p class="pg-ins-sub">R{{ diffIndex }} · {{ d.before === null ? '此位置无记录' : d.beforeText.length + ' 字符' }}</p>
              <pre class="pg-ins-delta before">{{ d.beforeText }}</pre>
              <p class="pg-ins-sub">R{{ diffIndex + 1 }} · {{ d.after === null ? '此位置无记录' : d.afterText.length + ' 字符' }}</p>
              <pre class="pg-ins-delta after">{{ d.afterText }}</pre>
            </template>
          </template>
        </template>
      </template>

      <!-- 子助手树：从 ACTF 的委派调用与子助手事件还原 -->
      <template v-else-if="tab === 'agents'">
        <div v-if="delegations.length">
          <div v-for="(d, i) in delegations" :key="i" class="pg-ins-branch">
            <div class="pg-ins-row"><span>{{ d.label }}</span><span>{{ d.tool }}</span></div>
            <span class="pg-ins-pill" :class="d.status === '工具报错' ? 'error' : 'note'">{{ d.status }}</span>
            <span v-if="d.childId" class="pg-ins-id">{{ d.childId }}</span>
            <details v-if="d.args != null" class="pg-ins-fold">
              <summary>委派内容</summary><pre class="pg-ins-pre">{{ fmt(d.args) }}</pre>
            </details>
            <details v-if="d.result != null" class="pg-ins-fold">
              <summary>返回结果</summary><pre class="pg-ins-pre">{{ fmt(d.result) }}</pre>
            </details>
          </div>
        </div>
        <div v-else class="pg-ins-empty">在上述范围内未找到委派调用。</div>
      </template>

      <!-- 完整性检查：只核对已导入的会话 -->
      <template v-else-if="tab === 'checks'">
        <div v-for="c in checks" :key="c.title" class="pg-ins-check">
          <span>{{ c.title }}</span>
          <span class="pg-ins-pill" :class="c.state">{{ c.text }}</span>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
// 会话轨迹右侧的「执行详情」栏。
// 移植自 viewer.html 的 inspector（一期只做 overview / system / tools / json；
// diff / agents / checks 三个分析 tab 需要 sft_segments 与 trace 的按需加载，放二期）。
import { ref, computed, watch } from 'vue'
import { formatJson, highlightJson } from '../../utils/artifacts'
import {
  PG_LABELS, checkSession, parseJsonl, segmentDiffs, segmentReason, subagentDelegations,
} from '../../utils/panguml'

const props = defineProps({
  session: { type: Object, default: null },
  // 当前窗口的原文（PanguML）或 ACTF/事件原文（Roller）
  rawText: { type: String, default: '' },
  window: { type: Object, default: null },
  loading: { type: Boolean, default: false },
  // 按需读文件（load(path) → Promise<{text}>），由 ArtifactWorkspace 提供
  loadFile: { type: Function, default: null },
})
defineEmits(['close'])

const TABS = [
  { id: 'overview', label: '概览' },
  { id: 'system', label: '系统提示词' },
  { id: 'tools', label: '工具' },
  { id: 'json', label: 'JSON' },
  { id: 'diff', label: '分段差异' },
  { id: 'agents', label: '子助手树' },
  { id: 'checks', label: '完整性检查' },
]
const tab = ref('overview')

const parsed = computed(() => {
  if (!props.rawText) return null
  try { return JSON.parse(props.rawText) } catch { return null }
})

const overview = computed(() => {
  const s = props.session
  if (!s) return []
  const rows = [['类型', s.kind === 'panguml' ? 'PanguML' : 'Roller'],
    ['目录', s.root], ['模型', s.model], ['框架', s.harness]]
  if (s.kind === 'panguml') {
    const w = props.window
    if (w) {
      rows.push(['窗口', `${w.index ?? '—'} / ${w.total ?? '—'}`],
        ['分类', PG_LABELS[w.track] || w.track || '—'],
        ['完成度', w.score ?? '—'])
    }
    const meta = parsed.value?.meta_info
    if (meta) {
      rows.push(['task_id', meta.task_id], ['session_id', meta.session_id],
        ['生成日期', meta.response_generate_time], ['轮次', meta.rounds])
      const unique = meta.unique_info || {}
      rows.push(['来源路径', unique.path])
      const evalResult = unique.eval_result
      if (evalResult?.level) rows.push(['评价等级', evalResult.level])
      const rubrics = (evalResult?.eval_rubrics_list || []).filter(Boolean)
      const last = rubrics[rubrics.length - 1]
      if (last?.completion != null) rows.push(['评审完成度', last.completion])
      if (last?.reason) rows.push(['评审依据', last.reason])
    }
  } else {
    const m = s.metrics || {}
    rows.push(['步骤', m.steps], ['工具调用', m.calls], ['思考步骤', m.thoughts],
      ['Tokens', m.tokens], ['缓存读取', m.cache], ['缓存写入', m.write],
      ['耗时 (s)', m.duration], ['评分', s.score], ['评分来源', s.scoreSource],
      ['评审轮次', s.evaluations?.length])
    if (m.reason) rows.push(['未生成样本原因', m.reason])
  }
  return rows.filter(r => r[1] != null && r[1] !== '')
})

const systemPrompt = computed(() => {
  const messages = parsed.value?.messages
  if (!Array.isArray(messages)) return ''
  const sys = messages.find(m => m?.role === 'system')
  return typeof sys?.content === 'string' ? sys.content : ''
})

const toolsText = computed(() => {
  const tools = parsed.value?.tools
  return Array.isArray(tools) && tools.length ? JSON.stringify(tools, null, 2) : ''
})

const jsonState = computed(() => (props.rawText ? formatJson(props.rawText) : null))
const jsonHtml = computed(() => (jsonState.value ? highlightJson(jsonState.value.text) : ''))

// ── 分析 tab 的按需加载 ────────────────────────────────────────────────────
// 分段差异要 sft_segments/*.json（按 info.json 的 trajectory.sft_segments 定位），
// 子助手树/完整性检查要 trace_actf.json + trace.jsonl。全部走 loadFile，按需取。
const extra = ref({})          // path → text
const extraLoading = ref(false)
const diffIndex = ref(1)

const info = computed(() => props.session?.info || {})
const parts = computed(() => (Array.isArray(info.value?.trajectory?.sft_segments)
  ? info.value.trajectory.sft_segments : []))

function fmt (v) {
  if (typeof v === 'string') return v
  try { return JSON.stringify(v, null, 2) } catch { return String(v) }
}

async function loadOnce (path) {
  if (!path || extra.value[path] != null) return extra.value[path]
  if (!props.loadFile) return null
  try {
    const res = await props.loadFile(path)
    extra.value = { ...extra.value, [path]: res?.text || '' }
    return extra.value[path]
  } catch { return null }
}

const segOptions = computed(() => parts.value.map((s, i) => ({
  value: i,
  label: `R${i} → R${i + 1} · ${segmentReason(s)}`,
})).slice(1))

const diff = computed(() => {
  if (tab.value && tab.value !== 'diff') return { ok: false, note: '' }
  const list = parts.value
  if (list.length < 2) {
    return { ok: false, note: '此会话没有分段 SFT（或只有一段），无法对比相邻分段。' }
  }
  const i = Math.min(Math.max(1, diffIndex.value), list.length - 1)
  const aText = extra.value[segPath(list[i - 1])]
  const bText = extra.value[segPath(list[i])]
  if (aText == null || bText == null) return { ok: false, note: '正在加载相邻分段…' }
  let a, b
  try { a = JSON.parse(aText); b = JSON.parse(bText) } catch {
    return { ok: false, note: '分段文件无法解析。' }
  }
  const meta = list[i]
  return segmentDiffs({ ...meta, index: i + 1 }, a, b)
})

function segPath (meta) {
  if (!meta?.path) return ''
  return (props.session?.infoDir || props.session?.root || '') + meta.path
}

const actfSteps = computed(() => {
  const text = extra.value[actfPath.value]
  if (!text) return []
  try { return JSON.parse(text)?.steps || [] } catch { return [] }
})
const actfPath = computed(() => (props.session?.files || [])
  .find(f => /(^|\/)trace_actf\.json$/i.test(f.path || ''))?.path || '')
const tracePath = computed(() => (props.session?.files || [])
  .find(f => /(^|\/)trace\.jsonl$/i.test(f.path || ''))?.path || '')

const delegations = computed(() => {
  if (tab.value !== 'agents') return []
  const steps = actfSteps.value
  const obs = steps.flatMap(s => Array.isArray(s.observation) ? s.observation : [])
  return subagentDelegations({ steps, observations: obs })
})

const checks = computed(() => {
  if (tab.value !== 'checks') return []
  let events = []
  const raw = extra.value[tracePath.value]
  if (raw) events = parseJsonl(raw).rows
  return checkSession({
    steps: actfSteps.value,
    events,
    panguml: props.session?.kind === 'panguml' ? props.session : null,
    roller: props.session?.kind === 'sessions' ? props.session : null,
  })
})

// 切到分析 tab 时按需读：diff 读两段，agents/checks 读 ACTF + trace.jsonl
watch([tab, () => props.session], async ([tab, session]) => {
  if (!session) return
  extra.value = {}
  if (!['diff', 'agents', 'checks'].includes(tab)) return
  extraLoading.value = true
  try {
    const paths = []
    if (tab === 'diff') {
      const list = parts.value
      if (list.length >= 2) {
        const i = Math.min(Math.max(1, diffIndex.value), list.length - 1)
        paths.push(segPath(list[i - 1]), segPath(list[i]))
      }
    } else {
      if (actfPath.value) paths.push(actfPath.value)
      if (tracePath.value) paths.push(tracePath.value)
    }
    await Promise.all(paths.map(loadOnce))
  } finally { extraLoading.value = false }
}, { immediate: true })

watch(diffIndex, async (i) => {
  if (tab.value !== 'diff') return
  const list = parts.value
  if (list.length < 2) return
  const k = Math.min(Math.max(1, i), list.length - 1)
  await Promise.all([loadOnce(segPath(list[k - 1])), loadOnce(segPath(list[k]))])
})
</script>

<style scoped>
.pg-ins { display: flex; flex-direction: column; min-height: 0; height: 100%;
  border-left: 1px solid #edf0f5; background: #fff; }
.pg-ins-head { display: flex; align-items: center; justify-content: space-between;
  padding: 10px 12px 6px; font-size: 13px; font-weight: 600; color: #1f2d3d; }
.pg-ins-x { border: 0; background: transparent; font-size: 16px; line-height: 1;
  color: #a4b1c1; cursor: pointer; }
.pg-ins-tabs { display: flex; gap: 4px; padding: 0 10px 6px; flex-wrap: wrap;
  border-bottom: 1px solid #edf0f5; }
.pg-ins-tabs button { border: 1px solid #d7dee8; background: #fff; color: #55606d;
  font-size: 12px; padding: 3px 9px; border-radius: 6px; cursor: pointer; }
.pg-ins-tabs button.on { background: #2f6feb; border-color: #2f6feb; color: #fff; }
.pg-ins-body { flex: 1; min-height: 0; overflow: auto; padding: 8px 12px 12px; }
.pg-ins-row { display: flex; gap: 10px; padding: 4px 0; font-size: 12px;
  border-bottom: 1px dashed #f0f3f7; }
.pg-ins-row > span:first-child { width: 92px; flex: none; color: #8a96a3; }
.pg-ins-row > span:last-child { color: #303b47; word-break: break-all; }
.pg-ins-pre { margin: 0; font: 11px/1.65 Consolas, monospace; white-space: pre-wrap;
  overflow-wrap: anywhere; color: #303b47; }
.pg-ins-json :deep(.j-key) { color: #6848c5; }
.pg-ins-empty { color: #8a96a3; font-size: 12px; padding: 20px 4px; text-align: center; }
.pg-ins-warn { background: #fff8e6; color: #8a6d1f; font-size: 12px;
  padding: 5px 8px; border-radius: 6px; margin-bottom: 6px; }
.pg-ins-select { width: 100%; font-size: 12px; padding: 4px 8px; margin-bottom: 8px;
  border: 1px solid #d7dee8; border-radius: 6px; background: #fff; }
.pg-ins-sub { font-size: 12px; color: #7a8794; margin: 6px 0; }
.pg-ins-h { font-size: 12px; font-weight: 600; color: #303b47; margin: 10px 0 4px; }
.pg-ins-delta { margin: 0 0 6px; font: 11px/1.6 Consolas, monospace; white-space: pre-wrap;
  overflow-wrap: anywhere; padding: 6px 8px; border-radius: 6px; max-height: 240px; overflow: auto; }
.pg-ins-delta.before { background: #fdecea; color: #7a2f29; }
.pg-ins-delta.after { background: #e7f6ee; color: #0b4f3a; }
.pg-ins-branch { border-left: 2px solid #d7dee8; padding: 4px 0 6px 8px; margin-bottom: 8px; }
.pg-ins-pill { font-size: 11px; padding: 1px 7px; border-radius: 9px; background: #eef2f7; color: #55606d; }
.pg-ins-pill.ok { background: #e7f6ee; color: #0b795a; }
.pg-ins-pill.error { background: #fdecea; color: #b13c33; }
.pg-ins-pill.note { background: #f2f4f7; color: #7a8794; }
.pg-ins-pill.blue { background: #e8f0fe; color: #1a56b0; }
.pg-ins-id { display: block; font: 11px Consolas, monospace; color: #7a8794; margin-top: 2px; word-break: break-all; }
.pg-ins-fold { margin-top: 4px; font-size: 12px; }
.pg-ins-fold summary { cursor: pointer; color: #55606d; }
.pg-ins-check { display: flex; justify-content: space-between; gap: 8px; padding: 4px 0;
  font-size: 12px; border-bottom: 1px dashed #f0f3f7; }
</style>
