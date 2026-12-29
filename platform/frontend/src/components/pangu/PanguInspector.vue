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

        <!-- 逐轮评审（Roller 的 evaluator_use.log，或 PanguML 评价副本里的评审） -->
        <template v-if="evaluations.length">
          <h4 class="pg-ins-h">{{ reviewHeading }}</h4>
          <details v-for="(entry, i) in evaluations" :key="i" class="pg-ins-fold">
            <summary>{{ evaluationTitle(entry, i) }}</summary>
            <div class="pg-ins-inset">
              <p class="pg-ins-sub">{{ entry.error || entry.evaluation?.reason || '' }}</p>
              <p v-for="(b, name) in entry.evaluation?.bucket_scores || {}" :key="name" class="pg-ins-sub">
                {{ name }}　{{ b?.passed }}/{{ b?.total }} 项通过
              </p>
              <details v-for="(c, j) in (entry.evaluation?.rubric_checks || [])" :key="j" class="pg-ins-fold">
                <summary>{{ rubricMark(c) }}{{ c.criterion || c.rubric_id || '评分项' }}</summary>
                <p class="pg-ins-sub">{{ c.evidence || '未提供证据' }}</p>
              </details>
              <details class="pg-ins-fold">
                <summary>评审原文</summary>
                <pre class="pg-ins-pre">{{ fmt(entry) }}</pre>
              </details>
            </div>
          </details>
        </template>

        <!-- 窗口元数据 -->
        <details v-if="windowMeta" class="pg-ins-fold">
          <summary>窗口元数据</summary>
          <pre class="pg-ins-pre">{{ fmt(windowMeta) }}</pre>
        </details>

        <!-- 目录转换统计（filter_stats.json） -->
        <details v-if="pgStats" class="pg-ins-fold">
          <summary>目录转换统计</summary>
          <div class="pg-ins-inset">
            <div v-for="row in statsRows" :key="row[0]" class="pg-ins-row">
              <span>{{ row[0] }}</span><span>{{ row[1] }}</span>
            </div>
            <details class="pg-ins-fold">
              <summary>filter_stats.json</summary>
              <pre class="pg-ins-pre">{{ fmt(pgStats) }}</pre>
            </details>
          </div>
        </details>

        <!-- 结果文件列表 -->
        <template v-if="resultFiles.length">
          <h4 class="pg-ins-h">结果文件</h4>
          <button v-for="f in resultFiles" :key="f.path" class="pg-ins-file"
            :class="{ on: f.path === activeFilePath }" :title="f.path" @click="$emit('open-file', f)">
            <span>{{ f.label }}</span><small>{{ sizeText(f.size) }}</small>
          </button>
        </template>

        <details v-if="session?.hive && Object.keys(session.hive).length" class="pg-ins-fold">
          <summary>Hive 轨迹统计</summary>
          <pre class="pg-ins-pre">{{ fmt(session.hive) }}</pre>
        </details>
        <details v-if="session?.info && Object.keys(session.info).length" class="pg-ins-fold">
          <summary>Roller 运行信息</summary>
          <pre class="pg-ins-pre">{{ fmt(session.info) }}</pre>
        </details>
      </template>

      <!-- 系统提示词 / 工具：直接取窗口的 messages / tools（PanguML 才有） -->
      <template v-else-if="tab === 'system'">
        <pre v-if="systemPrompt" class="pg-ins-pre">{{ systemPrompt }}</pre>
        <div v-else class="pg-ins-empty">当前记录里没有系统提示词。</div>
      </template>
      <template v-else-if="tab === 'tools'">
        <p v-if="tools.length" class="pg-ins-sub">工具定义 · {{ tools.length }}</p>
        <div v-else class="pg-ins-empty">当前记录里没有工具定义。</div>
        <details v-if="toolsCapture" class="pg-ins-fold">
          <summary>工具采集信息</summary>
          <pre class="pg-ins-pre">{{ fmt(toolsCapture) }}</pre>
        </details>
        <details v-for="(def, i) in tools" :key="i" class="pg-ins-fold">
          <summary>{{ toolName(def) }}</summary>
          <pre class="pg-ins-pre">{{ fmt(def) }}</pre>
        </details>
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
  PG_LABELS, checkSession, parseJsonl, pgReview, segmentDiffs, segmentReason, subagentDelegations,
} from '../../utils/panguml'

const props = defineProps({
  session: { type: Object, default: null },
  // 当前窗口的原文（PanguML）或 ACTF/事件原文（Roller）
  rawText: { type: String, default: '' },
  window: { type: Object, default: null },
  loading: { type: Boolean, default: false },
  // 按需读文件（load(path) → Promise<{text}>），由 ArtifactWorkspace 提供
  loadFile: { type: Function, default: null },
  activeFilePath: { type: String, default: '' },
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
// 由 ArtifactWorkspace 的「分段差异 ↗」等入口调用
function setTab (name) { if (TABS.some(t => t.id === name)) tab.value = name }
defineExpose({ setTab })

const parsed = computed(() => {
  if (!props.rawText) return null
  try { return JSON.parse(props.rawText) } catch { return null }
})

const overview = computed(() => {
  const s = props.session
  if (!s) return []
  const rows = []
  const add = (k, v) => {
    if (v == null || v === '') return
    rows.push([k, typeof v === 'number' ? String(v) : (typeof v === 'string' ? v : fmt(v))])
  }
  const meta = parsed.value?.meta_info
  const unique = meta?.unique_info
  if (s.kind === 'panguml') {
    const w = props.window
    add('任务', s.task)
    add('模型', meta?.teacher || s.model)
    add('格式', parsed.value && `PanguML ${parsed.value.version || ''}`)
    add('分类', PG_LABELS[w?.track] || w?.track)
    add('窗口', meta && `${meta.context_window} / ${meta.context_windows}`)
    const review = pgReview(parsed.value)
    add('Hive 完成度', Number.isFinite(review?.completion) ? review.completion
      : (w?.linkedReview?.score ?? (w?.track === 'truncated' ? '截断记录无独立评价' : '当前记录无评分')))
    add('评分来源', w?.linkedReview?.scoreSource)
    add('记录等级', unique?.eval_result?.level)
    add('对话轮数', meta?.rounds)
    add('助手回复', unique?.info?.assistant_num)
    add('工具结果', unique?.info?.tool_num)
    add('生成日期', meta?.response_generate_time)
    add('会话 ID', meta?.session_id)
    add('记录 UUID', unique?.uuid)
    add('当前路径', props.rawText ? '' : '')
  } else {
    const m = s.metrics || {}
    const usage = s.usage || {}
    const info = s.info || {}
    const timing = s.timing || {}
    add('任务', s.task || s.name)
    add('模型', s.model || '未提供')
    add(s.imported ? '导入状态' : '状态', s.status || '未提供')
    add('评测集', s.bench?.bench)
    add('分类', s.bench?.category)
    add('评分', Number.isFinite(s.score) ? s.score : (s.scoreSource || '未提供'))
    add('框架', s.harness || '未提供')
    add('评分来源', s.scoreSource)
    add('轨迹等级', info.sample_count > 1 ? null : s.hive?.task_level)
    add('首次评审完成度', info.sample_count > 1 ? null : s.hive?.best_completion)
    add('请求次数', usage.request_count)
    add('尝试次数', info.attempts?.length || undefined)
    add('总 token', usage.total_tokens ?? m.tokens)
    add('输入 token', usage.input_tokens ?? m.input)
    add('输出 token', usage.output_tokens ?? m.output)
    add('缓存读取', usage.cache_read_tokens ?? m.cache)
    add('缓存写入', usage.cache_write_tokens ?? m.write)
    add('执行耗时', secondsText(timing.elapsed_seconds ?? usage.elapsed_seconds ?? m.duration))
    add('开始时间', timing.started_at ?? m.start)
    add('结束时间', timing.finished_at ?? m.end)
    add('步骤数', m.steps)
    add('工具调用', m.calls)
    add('含思考的步骤', m.thoughts)
    add('ACTF', m.steps == null ? '未读取' : '可用')
    add('训练起点索引', parsed.value?.target_start_index)
    add('当前路径', props.activeFilePath)
  }
  return rows
})

const windowMeta = computed(() => parsed.value?.meta_info || null)
const pgStats = computed(() => props.session?.pgStats || null)
const statsRows = computed(() => {
  const data = pgStats.value
  if (!data) return []
  const summary = data.summary || {}
  const out = []
  for (const [name, count] of Object.entries({
    ...(summary.tracks || {}), 过滤: data.filter?.filtered, 转换错误: summary.conversion_errors,
  })) {
    if (count != null) out.push([name, count])
  }
  return out
})

const evaluations = computed(() => {
  const s = props.session
  if (!s) return []
  const w = props.window
  if (s.kind === 'panguml') {
    if (w?.linkedReview?.evaluations?.length) return w.linkedReview.evaluations
    const review = pgReview(parsed.value)
    return review ? [{ evaluation: review }] : []
  }
  return s.evaluations || []
})
const reviewHeading = computed(() => (props.session?.kind === 'panguml' ? 'Hive 任务评审' : 'Hive 逐轮评审'))
function evaluationTitle (entry, i) {
  const ev = entry?.evaluation || {}
  const score = entry?.error ? '评审失败' : (Number.isFinite(ev.completion) ? `${ev.completion} / 1` : '未评分')
  const prefix = props.session?.kind === 'panguml' ? '最近一次有效评价' : `第 ${entry?.turn ?? i + 1} 轮`
  return `${prefix} · ${score}`
}
function rubricMark (c) {
  if (c?.passed === 1 || c?.passed === true) return '✓ '
  if (c?.passed === 0 || c?.passed === false) return '✗ '
  return ''
}
function secondsText (v) {
  if (v == null || !Number.isFinite(Number(v))) return null
  const n = Number(v)
  return n >= 60 ? `${Math.floor(n / 60)} 分 ${(n % 60).toFixed(1)} 秒` : `${n.toFixed(2)} 秒`
}
const resultFiles = computed(() => {
  const s = props.session
  if (!s) return []
  const files = s.files || []
  return files
    .filter(f => /(^|\/)(?:[^/]+\.json|[^/]+\.jsonl|[^/]+\.log)$/i.test(f.path || '') || f.path)
    .map(f => ({
      path: f.path,
      name: f.name || f.path.split('/').pop(),
      label: f.name || f.path.split('/').pop(),
      size: f.size || 0,
      rel: f.rel || f.path,
    }))
})
function sizeText (n) {
  if (!n) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

const systemPrompt = computed(() => {
  const messages = parsed.value?.messages
  if (!Array.isArray(messages)) return ''
  const sys = messages.find(m => m?.role === 'system')
  return typeof sys?.content === 'string' ? sys.content : ''
})

const tools = computed(() => (Array.isArray(parsed.value?.tools) ? parsed.value.tools.filter(Boolean) : []))
const toolsCapture = computed(() => parsed.value?.tools_capture || null)
function toolName (def) {
  const t = def?.function || def?.custom || def || {}
  return t.name || def?.toolName || '工具调用'
}

const jsonState = computed(() => (props.rawText ? formatJson(props.rawText) : null))
const jsonHtml = computed(() => (jsonState.value ? highlightJson(jsonState.value.text) : ''))

// ── 分析 tab 的按需加载 ────────────────────────────────────────────────────
// 分段差异要 sft_segments/*.json（按 info.json 的 trajectory.sft_segments 定位），
// 子助手树/完整性检查要 trace_actf.json + trace.jsonl。全部走 loadFile，按需取。
const extra = ref({})          // path → text
const extraErrors = ref({})    // path → 读取失败原因
const extraLoading = ref(false)
const diffIndex = ref(1)

// Roller 会话的 segments 已由 parseRollerSession 拼好完整路径（infoDir + path）；
// PanguML 视图里 Roller 是 peer，同样取它的 segments。
const rollerSession = computed(() => {
  const s = props.session
  if (!s) return null
  return s.kind === 'sessions' ? s : (s.peer || null)
})
const parts = computed(() => (Array.isArray(rollerSession.value?.segments)
  ? rollerSession.value.segments : []))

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
    if (extraErrors.value[path]) {
      const { [path]: _, ...rest } = extraErrors.value
      extraErrors.value = rest
    }
    return extra.value[path]
  } catch (e) {
    const detail = e?.response?.data?.detail || e?.message || '读取失败'
    extraErrors.value = { ...extraErrors.value, [path]: detail }
    return null
  }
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
  const aPath = segPath(list[i - 1])
  const bPath = segPath(list[i])
  const aText = extra.value[aPath]
  const bText = extra.value[bPath]
  if (aText == null || bText == null) {
    const err = extraErrors.value[aPath] || extraErrors.value[bPath]
    if (err) return { ok: false, note: `分段读取失败：${err}` }
    return { ok: false, note: '正在加载相邻分段…' }
  }
  let a, b
  try { a = JSON.parse(aText); b = JSON.parse(bText) } catch {
    return { ok: false, note: '分段文件无法解析。' }
  }
  const meta = list[i]
  return segmentDiffs({ ...meta, index: i + 1 }, a, b)
})

function segPath (meta) {
  const p = meta?.path || ''
  if (!p) return ''
  if (p.startsWith('/')) return p
  // parseRollerSession 已把 infoDir 拼进 path；未拼时才补上
  const dir = rollerSession.value?.infoDir || rollerSession.value?.root || ''
  return (dir && !p.startsWith(dir)) ? dir + p : p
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
  extraErrors.value = {}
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
.pg-ins-inset { padding-left: 8px; }
.pg-ins-file { display: flex; justify-content: space-between; align-items: center; gap: 8px;
  width: 100%; text-align: left; font-size: 12px; padding: 4px 8px; margin-bottom: 4px;
  border: 1px solid #d7dee8; border-radius: 6px; background: #fff; color: #303b47; cursor: pointer; }
.pg-ins-file.on { border-color: #2f6feb; background: #eef4ff; }
.pg-ins-file small { color: #8a96a3; flex: none; }
</style>
