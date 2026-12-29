<template>
  <div class="pg-view">
    <!-- 工具条：对应 viewer 的 #bar。会话级信息 + 格式/分类/窗口切换 + 操作按钮。 -->
    <div class="pg-bar">
      <div class="pg-row">
        <h3 class="pg-name" :title="titleText">{{ titleText }}</h3>
        <span class="pg-sub">{{ subtitle }}</span>
        <span v-if="scoreText" class="pg-pill" :class="scoreClass">{{ scoreText }}</span>
        <span v-if="level" class="pg-pill purple">等级 {{ level }}</span>
        <span v-if="isEvaluated" class="pg-pill note">评价版</span>
        <span v-if="statusText" class="pg-pill" :class="statusClass">{{ statusText }}</span>
      </div>
      <div class="pg-path" :title="sourcePath">{{ sourcePath }}</div>
      <div v-if="chips.length" class="pg-row pg-chips">
        <span v-for="(c, i) in chips" :key="i" class="pg-pill" :class="c.cls || ''">{{ c.text }}</span>
      </div>

      <div v-if="notice" class="pg-notice">{{ notice }}</div>

      <!-- 格式切换（Roller）：ACTF / SFT / 训练样本集 / 原始事件 / 分段 SFT -->
      <div v-if="!isPangu && formatList.length > 1" class="pg-toggle pg-formats">
        <button v-for="f in formatList" :key="f.key" :class="{ on: formatKey === f.key }"
          :title="f.path || f.paths?.join('\n')" @click="selectFormat(f.key)">{{ f.label }}</button>
      </div>

      <div class="pg-controls">
        <template v-if="isPangu">
          <select v-if="trackOptions.length > 2" v-model="track" class="pg-select">
            <option value="">全部分类 · {{ windows.length }}</option>
            <option v-for="t in trackOptions" :key="t.key" :value="t.key">
              {{ t.label }} · {{ t.count }}
            </option>
          </select>
          <select v-if="visibleWindows.length > 1" v-model.number="windowIdx" class="pg-select">
            <option v-for="(w, i) in visibleWindows" :key="w.id || i" :value="i">
              窗口 {{ w.index ?? '—' }} / {{ w.total ?? '—' }} · {{ trackLabel(w.track) }}
            </option>
          </select>
          <div v-if="hasPair" class="pg-toggle">
            <button :class="{ on: !evaluated }" @click="evaluated = false">原版</button>
            <button :class="{ on: evaluated }" @click="evaluated = true">评价版</button>
          </div>
        </template>

        <!-- 样本/分段下拉（训练样本集、分段 SFT） -->
        <select v-if="sampleOptions.length > 1" v-model.number="sampleIdx" class="pg-select">
          <option v-for="o in sampleOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
        </select>
        <template v-if="sampleOptions.length > 1 && (formatKey === 'segments' || isSampleFormat)">
          <button class="pg-nav" :disabled="sampleIdx <= 0" title="上一个" @click="sampleIdx -= 1">←</button>
          <button class="pg-nav" :disabled="sampleIdx >= sampleOptions.length - 1" title="下一个"
            @click="sampleIdx += 1">→</button>
        </template>

        <div class="pg-actions">
          <button class="pg-btn" @click="toggleExpandAll">{{ expandedAll ? '收起全部' : '展开全部' }}</button>
          <button v-if="hasThinking" class="pg-btn" @click="toggleThinking">
            {{ thinkingOpen ? '收起思考' : '展开思考' }}
          </button>
          <button v-if="targetStep != null" class="pg-btn" title="跳到第一条训练目标回复"
            @click="trajRef?.scrollToStep(targetStep)">跳到新回复</button>
          <button v-if="imageCount" class="pg-btn" :class="{ on: onlyImages }"
            @click="onlyImages = !onlyImages">
            {{ onlyImages ? '显示全部记录' : `只看含图记录 · ${imageCount}` }}
          </button>
        </div>

        <input v-model="query" class="pg-search" type="search" placeholder="搜索轨迹或调用 ID" />
        <span v-if="query.trim()" class="pg-hit">{{ hitCount }} 条命中</span>
      </div>
    </div>

    <div class="pg-body" v-loading="loading">
      <div v-if="error" class="pg-empty">
        <p>{{ error }}</p>
        <slot name="fallback" />
      </div>
      <div v-else-if="!session" class="pg-empty">
        <p>从左侧选择一个会话。</p>
      </div>
      <TrajBlocks v-else-if="blocks.length" ref="trajRef" :blocks="filteredBlocks"
        :resolve-image="imageSrc" :scroll="false" :search-text="query"
        :truncated-note="truncatedNote" :header="blockHeader" :key="blocksKey" />
      <div v-else-if="!loading" class="pg-empty">
        <p>{{ emptyHint }}</p>
      </div>
    </div>
  </div>
</template>

<script setup>
// PanguML / Roller 会话的轨迹区。
//
// 渲染完全交给 TrajBlocks（同一套对话气泡、Markdown、折叠、分页上限），
// 这里只做三件事：选窗口/格式、把消息/步骤/事件转成块（utils/panguml.js）、
// 再叠一条会话级工具条与 R/P 对照时间线（对应 viewer 的 #bar + showTimeline）。
import { ref, computed, watch, onMounted, onBeforeUnmount, reactive, nextTick } from 'vue'
import TrajBlocks from '../TrajBlocks.vue'
import api from '../../api'
import {
  PG_LABELS, PG_TRACKS, TRAJ_NAMES, TRAJ_LABELS,
  attachToolResults, parseJsonl, segmentReason, segmentStepRanges,
  stepsToBlocks, eventsToBlocks, windowToBlocks,
} from '../../utils/panguml'

const props = defineProps({
  // { kind: 'panguml'|'sessions', ... }  来自 ArtifactWorkspace 的会话选中项
  session: { type: Object, default: null },
  // load(path, opts) → Promise<{ text, truncated }>：按需读取单个文件
  loadFile: { type: Function, required: true },
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
  instanceId: { type: String, default: '' },
  task: { type: String, default: '' },
  // 从时间线 P 窗跳到对端 PanguML 会话时，指定初始窗口 id
  focusWindowId: { type: String, default: '' },
})

const emit = defineEmits(['window-change', 'raw-change', 'open-tab', 'open-peer-window', 'open-format', 'timeline-change'])

const track = ref('')
const windowIdx = ref(0)
const evaluated = ref(false)
const query = ref('')
const lazy = ref({})          // path → { text, truncated, bad }
const lazyError = ref('')
const trajRef = ref(null)

const isPangu = computed(() => props.session?.kind === 'panguml')
const windows = computed(() => props.session?.pg || [])
const trackOptions = computed(() => {
  const seen = new Map()
  for (const w of windows.value) seen.set(w.track, (seen.get(w.track) || 0) + 1)
  return [...seen.entries()].map(([key, count]) => ({
    key, count, label: PG_LABELS[key] || PG_TRACKS[key] || key,
  }))
})

// 原版 / 评价版在同一 uuid 下各有 entries；按当前选择挑出要读的那一条。
const hasPair = computed(() => windows.value.some(w => new Set(w.entries.map(e => !!e.item.evaluated)).size > 1))
const visibleWindows = computed(() => (track.value
  ? windows.value.filter(w => w.track === track.value)
  : windows.value))
const activeWindow = computed(() => visibleWindows.value[windowIdx.value]
  || visibleWindows.value[0] || null)
const activeEntry = computed(() => {
  const w = activeWindow.value
  if (!w) return null
  return w.entries.find(e => !!e.item.evaluated === evaluated.value) || w.entries[0] || null
})
const isEvaluated = computed(() => !!activeEntry.value?.item?.evaluated)

// ── Roller 格式切换 ────────────────────────────────────────────────────────
const formatKey = ref('')
const sampleIdx = ref(0)
const formatList = computed(() => {
  const s = props.session
  if (!s || s.kind === 'panguml') return []
  const list = []
  for (const [i, name] of TRAJ_NAMES.entries()) {
    const f = s.available?.find(a => a.name === name)
    if (f) list.push({ key: name, label: TRAJ_LABELS[i], path: f.path })
  }
  if (s.segments?.length) {
    list.push({ key: 'segments', label: '分段 SFT', paths: s.segments.map(x => x.path) })
  }
  return list
})
const currentFormat = computed(() => formatList.value.find(f => f.key === formatKey.value) || null)
const isSampleFormat = computed(() => ['sft.jsonl', 'trace_sft.json', 'sft_segments.jsonl'].includes(formatKey.value))

const sourcePath = computed(() => {
  const s = props.session
  if (!s) return ''
  if (s.kind === 'panguml') {
    const entry = activeEntry.value
    return entry ? `${entry.item.path} · 第 ${entry.line} 行` : s.root
  }
  const f = currentFormat.value
  if (f?.key === 'segments') {
    const seg = s.segments?.[sampleIdx.value]
    return seg?.path || s.root
  }
  return f?.path || s.root
})

const titleText = computed(() => {
  const s = props.session
  if (!s) return '未选择会话'
  if (s.kind === 'sessions') return s.title || s.name || s.task || 'Roller 会话'
  return s.name || 'PanguML 会话'
})

const subtitle = computed(() => {
  const s = props.session
  if (!s) return ''
  if (s.kind === 'panguml') {
    return ['PanguML', s.model, s.harness, s.windows ? `${s.windows} 个窗口` : '']
      .filter(Boolean).join(' · ')
  }
  const m = s.metrics || {}
  return ['Roller', s.model, s.harness,
    m.steps != null ? `${m.steps} 步` : '', m.tokens != null ? `${m.tokens} tok` : '']
    .filter(Boolean).join(' · ')
})

const statusText = computed(() => {
  const s = props.session
  if (!s || s.kind !== 'sessions' || !s.status) return ''
  return s.imported ? `导入 · ${s.status}` : s.status
})
const statusClass = computed(() => {
  const st = String(props.session?.status || '').toLowerCase()
  if (['failed', 'error', 'timeout'].includes(st)) return 'error'
  if (['completed', 'success', 'done'].includes(st)) return 'ok'
  return 'note'
})

const scoreText = computed(() => {
  const s = props.session
  if (!s) return ''
  const w = activeWindow.value
  const score = w?.score ?? s.score
  if (w?.linkedReview && !Number.isFinite(score)) {
    return `${w.linkedReview.scoreSource || '评审'} ${w.linkedReview.score}`
  }
  if (Number.isFinite(score)) return `${w?.score != null ? '完成度' : (s.scoreSource || '得分')} ${score}`
  return s.scoreSource || ''
})
const scoreClass = computed(() => {
  const s = props.session
  const score = activeWindow.value?.score ?? s?.score
  if (!Number.isFinite(score)) return 'note'
  return score > 0 ? 'ok' : 'error'
})

// 等级取当前窗口原文（不是整份文件）：不同窗口的 level 可能不同。
const windowData = computed(() => {
  const entry = activeEntry.value
  if (!entry || !isPangu.value) return null
  const text = lazy.value[entry.item.path]?.text
  if (text == null) return null
  try { return JSON.parse(text.slice(entry.start, entry.end)) } catch { return null }
})
const level = computed(() => windowData.value?.meta_info?.unique_info?.eval_result?.level || '')

// ── 样本/分段列表 ─────────────────────────────────────────────────────────
const parsedFile = computed(() => {
  const f = currentFormat.value
  if (!f || f.key === 'segments') return null
  const text = lazy.value[f.path]?.text
  if (text == null) return null
  return parseJsonl(text)
})
const samples = computed(() => parsedFile.value?.rows || [])
const sampleOptions = computed(() => {
  const s = props.session
  if (!s || s.kind === 'panguml') return []
  if (formatKey.value === 'segments') {
    return (s.segments || []).map((seg, i) => ({
      value: i, label: `分段 ${i + 1} / ${s.segments.length}${seg.boundary_source ? ` · ${segmentReason(seg)}` : ''}`,
    }))
  }
  if (isSampleFormat.value) {
    const list = samples.value
    if (list.length <= 1) return []
    return list.map((row, i) => {
      const user = Array.isArray(row?.messages) ? row.messages.find(m => m?.role === 'user') : null
      const raw = typeof user?.content === 'string' ? user.content
        : (Array.isArray(user?.content) ? user.content.map(p => p?.text).filter(Boolean).join(' ') : '')
      const desc = raw.replace(/\s+/g, ' ').slice(0, 40)
      return { value: i, label: `样本 ${i + 1}${desc ? ` · ${desc}` : ''}` }
    })
  }
  return []
})

// ── 块 ────────────────────────────────────────────────────────────────────
const textOf = path => lazy.value[path]?.text

const rawBlocks = computed(() => {
  const s = props.session
  if (!s) return []
  lazy.value               // 依赖：懒加载完成后重算
  if (s.kind === 'panguml') {
    const entry = activeEntry.value
    if (!entry) return []
    const text = textOf(entry.item.path)
    if (text == null) return []
    const line = text.slice(entry.start, entry.end)
    try {
      const data = JSON.parse(line)
      return windowToBlocks(data, {
        track: activeWindow.value?.track || '',
        targetStartIndex: data.target_start_index,
      })
    } catch { return [] }
  }
  const f = currentFormat.value
  if (!f) return []
  if (f.key === 'segments') {
    const seg = s.segments?.[sampleIdx.value]
    if (!seg) return []
    const text = textOf(seg.path)
    if (text == null) return []
    try {
      const data = JSON.parse(text)
      return windowToBlocks(data, { targetStartIndex: data.target_start_index })
    } catch { return [] }
  }
  const text = textOf(f.path)
  if (text == null) return []
  if (f.key === 'trace_actf.json') {
    try { return stepsToBlocks(JSON.parse(text)) } catch { return [] }
  }
  if (f.key === 'trace_sft.json') {
    try {
      const data = JSON.parse(text)
      return windowToBlocks(data, { targetStartIndex: data.target_start_index })
    } catch { return [] }
  }
  if (isSampleFormat.value) {
    const row = samples.value[sampleIdx.value]
    if (!row) return []
    return windowToBlocks(row, { targetStartIndex: row.target_start_index })
  }
  // trace.jsonl / subagents.jsonl：原始事件
  return eventsToBlocks(parseJsonl(text).rows)
})

// 工具结果按调用 ID 挂到对应调用下面（viewer showCalls 的口径）；
// 同 id 多次出现时不猜测归属。
const blocks = computed(() => attachToolResults(rawBlocks.value))

const imageCount = computed(() => blocks.value.filter(b => b.part_type === 'image').length)
const onlyImages = ref(false)

// 图片块：后端压缩后 content 是 { __pangu_image__: {row,msg,block,mime,...} } 定位标记，
// 原图走 /pangu/image 按需取回（与网关 GatewayViewer 同一做法；<img src> 不走 axios
// 拦截器，不能直接把接口塞进 src，必须先取 blob 再换成本地 URL）。
const imageUrls = reactive(new Map())   // key → blob URL
const imageErrors = reactive(new Map())
const imageBlobUrls = []

function imageMarker (b) {
  const c = b?.content
  if (b?.part_type !== 'image' || !c || typeof c !== 'object') return null
  return c.__pangu_image__ || null
}

async function loadImage (b) {
  const marker = imageMarker(b)
  if (!marker) return
  const key = `${sourcePath.value}#${marker.row}:${marker.msg}:${marker.block}`
  if (imageUrls.has(key) || imageErrors.has(key)) return
  try {
    const blob = await api.get(`/artifacts/${props.instanceId}/pangu/image`, {
      params: {
        task: props.task, file: sourcePath.value.split(' · ')[0],
        row: marker.row ?? 0, msg: marker.msg ?? 0, block: marker.block ?? 0,
      },
      responseType: 'blob', silent: true,
    })
    const url = URL.createObjectURL(blob)
    imageBlobUrls.push(url)
    imageUrls.set(key, url)
  } catch (e) {
    let msg = e?.message || '加载失败'
    try {
      const d = e?.response?.data
      if (d instanceof Blob) msg = JSON.parse(await d.text())?.detail || msg
    } catch { /* 忽略解析失败 */ }
    imageErrors.set(key, msg)
  }
}

// 渲染时把带定位标记的图片块换成 blob URL（没有标记的 data: URL 原样保留）
function imageSrc (b) {
  const marker = imageMarker(b)
  if (!marker) return ''
  return imageUrls.get(`${sourcePath.value}#${marker.row}:${marker.msg}:${marker.block}`) || ''
}

const blocksKey = computed(() => [
  props.session?.root || '', sourcePath.value, formatKey.value, windowIdx.value,
  evaluated.value, sampleIdx.value,
].join('::'))

const filteredBlocks = computed(() => {
  if (!onlyImages.value) return blocks.value
  return blocks.value.filter(b => b.part_type === 'image'
    || (b.children || []).some(c => c.part_type === 'image'))
})

// ── 工具栏按钮状态 ─────────────────────────────────────────────────────────
const expandedAll = ref(false)
const thinkingOpen = ref(false)
const hasThinking = computed(() => blocks.value.some(b => b.part_type === 'thinking'
  || (b.badges || []).some(x => x.cls === 'purple')))

function toggleExpandAll () {
  expandedAll.value = !expandedAll.value
  if (expandedAll.value) {
    trajRef.value?.expandAllBlocks()
    trajRef.value?.expandAll()
  } else {
    trajRef.value?.collapseAll()
  }
}
function toggleThinking () {
  thinkingOpen.value = !thinkingOpen.value
  if (thinkingOpen.value) trajRef.value?.expandThinking()
  else trajRef.value?.collapseThinking()
}

// 跳到新回复：PanguML 窗口里第一条 weight !== 0 的助手消息；Roller 用 target_start_index。
const targetStep = computed(() => {
  const s = props.session
  if (!s) return null
  if (s.kind === 'panguml') {
    const messages = windowData.value?.messages
    if (!Array.isArray(messages)) return null
    const idx = messages.findIndex(m => m?.role === 'assistant' && m.weight !== 0)
    return idx > 0 ? idx + 1 : null
  }
  const f = currentFormat.value
  let data = null
  if (f?.key === 'segments') {
    const seg = s.segments?.[sampleIdx.value]
    const text = seg ? textOf(seg.path) : null
    try { data = text ? JSON.parse(text) : null } catch { data = null }
  } else if (isSampleFormat.value) {
    data = samples.value[sampleIdx.value] || null
  } else if (f?.key === 'trace_actf.json') {
    const text = textOf(f.path)
    try { data = text ? JSON.parse(text) : null } catch { data = null }
  }
  if (Number.isInteger(data?.target_start_index) && data.target_start_index >= 0) {
    return data.target_start_index + 1
  }
  return null
})

// ── 时间线：R 段 + P 窗对照 ────────────────────────────────────────────────
const segRanges = ref(null)   // 各分段对应的 ACTF 步区间 [[a,b], ...]

const timeline = computed(() => {
  const s = props.session
  if (!s) return { items: [], title: '', headline: '', columns: 0, canDiff: false }
  const roller = s.kind === 'sessions' ? s : s.peer
  const pg = s.kind === 'panguml' ? s : s.peer
  const parts = roller?.segments || []
  const pwindows = pg?.pg || []
  if (!parts.length && pwindows.length < 2 && !(pwindows[0]?.total > 1)) {
    return { items: [], title: '', headline: '', columns: 0, canDiff: false }
  }
  const native = parts.filter(x => x.boundary_source === 'native_boundary').length
  const changed = parts.filter(x => x.boundary_source === 'observed_context_change').length
  // Claude Code 的 PanguML 直接按原生压缩事件切窗，其他适配器复用 Roller 的分段。
  const starts = parts.flatMap((x, i) => !i || roller.harness !== 'claude-code'
    || x.boundary_source === 'native_boundary' ? [i] : [])
  const positions = new Map(pwindows.map((w, i) => [w.index, i]))
  const paired = parts.length > 0 && pwindows.length > 0 && positions.size === pwindows.length
    && pwindows.every(w => w.total === starts.length && Number.isInteger(w.index)
      && w.index >= 1 && w.index <= w.total
      && (w.boundary || null) === (parts[starts[w.index - 1]]?.boundary_event_id || null))
  const showRoller = parts.length > 0 && (s.kind !== 'panguml' || paired)

  const activeWin = s.kind === 'panguml' ? activeWindow.value : null
  const win = paired && activeWin ? activeWin.index - 1 : pwindows.indexOf(activeWin)
  const selectedSeg = s.kind === 'sessions' && formatKey.value === 'segments' ? sampleIdx.value : -1

  const items = []
  let headline = ''
  let columns = 0
  if (showRoller) {
    headline = `Roller ${parts.length} 段 · 压缩标记 ${native} · 变化 ${changed}`
    if (paired) headline += ` / PanguML ${pwindows.length} / ${starts.length} 窗`
    columns = parts.length
    const range = (i, j = i) => {
      if (!segRanges.value) return ''
      const a = segRanges.value[i][0]
      const b = segRanges.value[j][1]
      return ` · 步 ${a}${a === b ? '' : `–${b}`}`
    }
    // ACTF 全程入口
    const actf = roller?.available?.find(a => a.name === 'trace_actf.json')
    if (actf && roller.metrics?.steps) {
      items.push({
        key: 'actf-full',
        label: `ACTF 全程 ${roller.metrics.steps} 步`,
        cls: 'full',
        active: s.kind === 'sessions' && formatKey.value === 'trace_actf.json',
        linked: false,
        changed: false,
        gap: false,
        disabled: false,
        span: 0,
        title: '切到 ACTF 查看完整步骤',
        onClick: () => emit('open-format', 'trace_actf.json'),
      })
    }
    parts.forEach((p, i) => {
      const change = p.window_break || {}
      const linked = win >= 0 && i >= starts[win] && i < (starts[win + 1] ?? parts.length)
      const disabled = s.kind === 'panguml' && !paired
      items.push({
        key: `r${i}`,
        label: `R${i + 1}${range(i)}`,
        cls: 'r',
        active: selectedSeg === i,
        linked: linked && selectedSeg !== i,
        changed: !!p.window_break,
        gap: false,
        disabled,
        start: i,
        span: 1,
        title: `${p.path || ''}\n${segmentReason(p)}${change.message_index != null
          ? `，历史第 ${change.message_index + 1} 条消息` : ''}。点击查看该段`,
        onClick: () => {
          if (disabled) return
          if (s.kind === 'panguml') {
            // PanguML 视图没有分段格式：定位到包含该分段的 P 窗口
            let wi = 0
            for (let k = 0; k < starts.length; k++) if (starts[k] <= i) wi = k
            const w = pwindows[positions.get(wi + 1)]
            const vis = w ? visibleWindows.value.indexOf(w) : -1
            if (vis >= 0) windowIdx.value = vis
          } else {
            openSegment(i)
          }
        },
      })
    })
    if (paired || s.kind === 'panguml') {
      (paired ? starts : pwindows.map((_, i) => i)).forEach((_, i) => {
        const position = paired ? positions.get(i + 1) : i
        const w = pwindows[position]
        const a = starts[i]
        const b = (starts[i + 1] ?? parts.length) - 1
        const linked = paired && selectedSeg >= a && selectedSeg <= b
        items.push({
          key: `p${i}`,
          label: w ? `P${w.index ?? '?'}${showRoller && paired ? range(a, b) : ''}` : `P${i + 1} 未导入`,
          cls: 'p',
          active: s.kind === 'panguml' && i === win,
          linked: linked && !(s.kind === 'panguml' && i === win),
          changed: false,
          gap: !w,
          disabled: !w,
          start: paired ? a : i,
          span: paired ? b - a + 1 : 1,
          title: !w ? '当前文件中没有这个窗口' : paired
            ? `对应 Roller 第 ${a + 1}${a === b ? '' : `–${b + 1}`} 段`
            : (w.boundary ? '从原生压缩事件开始' : '查看窗口'),
          onClick: () => {
            if (!w) return
            if (s.kind === 'panguml') {
              const vis = visibleWindows.value.indexOf(w)
              if (vis >= 0) windowIdx.value = vis
            } else {
              emit('open-peer-window', w.id)
            }
          },
        })
      })
    }
  } else {
    headline = `PanguML 已导入 ${pwindows.length} / ${pwindows[0]?.total ?? '—'} 窗 · 窗口数不等于压缩次数`
    columns = pwindows.length
    pwindows.forEach((w, i) => {
      items.push({
        key: `p${i}`,
        label: `P${w.index ?? '?'}`,
        cls: 'p',
        active: w === activeWin,
        linked: false,
        changed: false,
        gap: !w.entries?.length,
        disabled: false,
        start: i,
        span: 1,
        title: `窗口 ${w.index ?? '—'} / ${w.total ?? '—'} · ${PG_LABELS[w.track] || w.track || ''}`,
        onClick: () => {
          const vis = visibleWindows.value.indexOf(w)
          if (vis >= 0) windowIdx.value = vis
        },
      })
    })
  }
  return {
    items,
    title: headline,
    headline,
    columns,
    canDiff: (roller?.segments?.length || 0) > 1,
  }
})

// 各分段文件读取后算步区间（viewer showTimeline 的 ranges 口径）
watch([() => props.session, () => lazy.value], async () => {
  const s = props.session
  const roller = s?.kind === 'sessions' ? s : s?.peer
  const segs = roller?.segments || []
  if (segs.length < 1) { segRanges.value = null; return }
  const parsed = []
  for (const seg of segs) {
    const text = textOf(seg.path)
    if (text == null) { segRanges.value = null; return }
    try { parsed.push(JSON.parse(text)) } catch { segRanges.value = null; return }
  }
  segRanges.value = segmentStepRanges(parsed)
})

// ── 切换与懒加载 ──────────────────────────────────────────────────────────
async function ensure (path, opts) {
  if (!path) return null
  if (lazy.value[path]) return lazy.value[path]
  try {
    const res = await props.loadFile(path, opts)
    lazy.value = {
      ...lazy.value,
      [path]: { text: res.text || '', truncated: !!res.truncated, bad: res.bad || 0 },
    }
    return lazy.value[path]
  } catch (e) {
    lazyError.value = e?.response?.data?.detail || e?.message || '读取失败'
    return null
  }
}

async function selectFormat (key) {
  if (formatKey.value === key) return
  formatKey.value = key
  sampleIdx.value = 0
  query.value = ''
  await ensureFormat(key, 0)
}

async function ensureFormat (key, index) {
  const s = props.session
  if (!s || s.kind === 'panguml') return
  if (key === 'segments') {
    await ensure(s.segments?.[index]?.path)
    return
  }
  const f = formatList.value.find(x => x.key === key)
  if (f?.path) await ensure(f.path)
}

async function openSegment (i) {
  formatKey.value = 'segments'
  sampleIdx.value = i
  await ensure(props.session?.segments?.[i]?.path)
}

// 切换样本/分段时按需读对应文件
watch(sampleIdx, async () => {
  if (isPangu.value) return
  if (formatKey.value === 'segments') {
    await ensure(props.session?.segments?.[sampleIdx.value]?.path)
  }
})

const blockHeader = computed(() => {
  const w = activeWindow.value
  if (isPangu.value && w) {
    return `窗口 ${w.index ?? '—'} / ${w.total ?? '—'} · ${PG_LABELS[w.track] || w.track || ''}`
  }
  return ''
})

const truncatedNote = computed(() => {
  if (isPangu.value) {
    const entry = activeEntry.value
    const info = entry ? lazy.value[entry.item.path] : null
    return info?.truncated ? '文件过大，仅解析了尾部部分窗口；完整内容请下载原文件。' : ''
  }
  const f = currentFormat.value
  const path = f?.key === 'segments' ? props.session?.segments?.[sampleIdx.value]?.path : f?.path
  const info = path ? lazy.value[path] : null
  if (info?.truncated) return '文件过大，仅解析了尾部部分内容；完整内容请下载原文件。'
  if (info?.bad) return `跳过 ${info.bad} 条无法解析的记录。`
  return ''
})

const notice = computed(() => {
  const s = props.session
  const parts = [lazyError.value, s?.readError]
  if (isPangu.value && activeWindow.value) {
    if (activeWindow.value.track === 'l1') parts.push('l1 表示窗口末条回复未完，与评分等级无关。')
    if (activeWindow.value.track === 'truncated') {
      parts.push('此窗口含未完成的回复、被截断的工具结果或网关提示等异常，单独保留供核查，不生成评价副本。')
    }
    if (activeWindow.value.track === 'rules') parts.push('该记录命中过滤规则，未进入分类文件。')
  }
  if (s?.kind === 'sessions') {
    const conversion = s.info?.runtime?.trajectory_conversion
    const segmented = (s.segments?.length || 0) > 0
    const reason = !segmented && (conversion?.target === 'sft' && conversion.error || s.metrics?.reason)
    if (reason) parts.push(`未生成训练样本，记录原因为 ${typeof reason === 'string' ? reason : JSON.stringify(reason)}`)
    if (segmented && formatKey.value === 'sft.jsonl' && !samples.value.length) {
      parts.push('该会话按上下文窗口导出，请切换到「分段 SFT」。')
    }
  }
  if (s?.kind === 'sessions' && s.graderError) parts.push(`评分错误：${s.graderError}`)
  return parts.filter(Boolean).join('　')
})

const emptyHint = computed(() => {
  if (lazyError.value) return lazyError.value
  if (!isPangu.value && props.session) {
    const f = currentFormat.value
    if (!f) return '该会话没有可展示的轨迹文件（需要 trace_actf.json 或 trace.jsonl）。'
    return `当前文件（${f.label}）没有可展示的记录。`
  }
  if (isPangu.value && !windows.value.length) return '这个目录只有过滤统计，没有可用的训练窗口。'
  return '这个窗口没有可展示的消息。'
})

// 搜索：输入后自动展开/定位到第一条命中（TrajBlocks 负责高亮）
const hitCount = computed(() => trajRef.value?.hitCount ?? 0)
let searchTimer = null
watch(query, () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    if (!query.value.trim()) return
    nextTick(() => trajRef.value?.scrollToHit())
  }, 250)
})

// 顶部 chips（viewer showData 的 chips 口径）
const chips = computed(() => {
  const s = props.session
  if (!s) return []
  const out = []
  const add = (text, cls) => { if (text != null && text !== '') out.push({ text: String(text), cls }) }
  if (isPangu.value) {
    const w = activeWindow.value
    if (w) {
      if (windows.value.length === 1) add(PG_LABELS[w.track] || w.track, 'blue')
      const masked = (windowData.value?.messages || []).filter(m => m?.role === 'assistant' && m.weight === 0).length
      if (masked) add(`${masked} 条历史回复`)
    }
    if (Number.isInteger(windowData.value?.target_start_index)) {
      add(`训练从第 ${windowData.value.target_start_index + 1} 条消息开始`, 'ok')
    }
    if (windowData.value) {
      const msgs = (windowData.value.messages || []).filter(m => m?.role)
      add(`${msgs.length} 条消息`)
    }
  } else {
    const m = s.metrics || {}
    const usage = s.usage || {}
    const f = currentFormat.value
    if (f) {
      const row = isSampleFormat.value ? samples.value[sampleIdx.value] : null
      if (f.key === 'trace_actf.json' && m.steps != null) {
        add(`${m.steps} 步`)
        if (m.calls != null) add(`${m.calls} 次工具调用`)
        add(usage.input_tokens ?? m.input, 'note')
        add(usage.output_tokens ?? m.output, 'note')
      } else if (row) {
        add(`${(row.messages || []).length} 条消息`)
        if (Number.isInteger(row.target_start_index)) {
          add(`训练从第 ${row.target_start_index + 1} 条消息开始`, 'ok')
        }
      } else if (f.key === 'segments') {
        add(`分段 ${sampleIdx.value + 1} / ${s.segments.length}`)
      }
    }
    if (s.bench?.bench) add([s.bench.bench, s.bench.category].filter(Boolean).join(' · '), 'note')
  }
  return out
})

// ── 生命周期 ──────────────────────────────────────────────────────────────
watch(() => props.session, async (s) => {
  lazy.value = {}
  lazyError.value = ''
  track.value = ''
  windowIdx.value = 0
  evaluated.value = false
  query.value = ''
  formatKey.value = ''
  sampleIdx.value = 0
  expandedAll.value = false
  thinkingOpen.value = false
  onlyImages.value = false
  segRanges.value = null
  if (!s) return
  if (s.kind === 'panguml') {
    const paths = new Set(s.pg.flatMap(w => w.entries.map(e => e.item.path)))
    await Promise.all([...paths].map(p => ensure(p)))
    // 同一窗口可能既有原版也有评价版：默认看原版（没有原版时才看评价版）
    evaluated.value = !s.pg.some(w => w.entries.some(e => !e.item.evaluated))
    if (props.focusWindowId) {
      const idx = visibleWindows.value.findIndex(w => w.id === props.focusWindowId)
      if (idx >= 0) windowIdx.value = idx
    }
  } else {
    // Roller：默认 ACTF，没有时取第一个可用格式
    const list = formatList.value
    const first = list.find(f => f.key === 'trace_actf.json') || list[0]
    if (first) {
      formatKey.value = first.key
      await ensureFormat(first.key, 0)
    }
  }
}, { immediate: true })

watch(() => props.focusWindowId, (id) => {
  if (!id || !isPangu.value) return
  const idx = visibleWindows.value.findIndex(w => w.id === id)
  if (idx >= 0) windowIdx.value = idx
})

watch([blocks], () => {
  for (const b of blocks.value) {
    if (imageMarker(b)) loadImage(b)
    for (const c of b.children || []) if (imageMarker(c)) loadImage(c)
  }
}, { immediate: true })
watch([track, windowIdx, evaluated], () => {
  emit('window-change', activeWindow.value, activeEntry.value)
})
watch(track, () => { windowIdx.value = 0 })

// Roller 当前格式/样本的原文交给详情栏 JSON tab
watch([formatKey, sampleIdx, () => lazy.value], () => {
  if (isPangu.value || !props.session) return
  const f = currentFormat.value
  let text = ''
  let path = ''
  if (f?.key === 'segments') {
    const seg = props.session.segments?.[sampleIdx.value]
    path = seg?.path || ''
    text = path ? (lazy.value[path]?.text || '') : ''
  } else if (f?.path) {
    path = f.path
    if (isSampleFormat.value) {
      const row = samples.value[sampleIdx.value]
      text = row ? JSON.stringify(row, null, 2) : ''
    } else {
      text = lazy.value[path]?.text || ''
    }
  }
  emit('raw-change', { path, text })
})

function trackLabel (t) { return PG_LABELS[t] || t || '窗口' }

// 时间线已移到左侧文件导航栏：由父组件渲染，这里只提供数据和点击回调
function timelineClick (key) {
  const it = timeline.value.items.find(x => x.key === key)
  if (it && !it.disabled) it.onClick()
}
watch(timeline, (tl) => { emit('timeline-change', tl) }, { immediate: true, deep: true })

// 给 ArtifactWorkspace / 详情栏调用的联动方法
function setWindowIndex (i) { windowIdx.value = i }
function visibleWindowsFor () { return visibleWindows.value }
defineExpose({ selectFormat, openSegment, setWindowIndex, visibleWindowsFor, timelineClick })

onMounted(() => {
  if (activeWindow.value) emit('window-change', activeWindow.value, activeEntry.value)
})
onBeforeUnmount(() => {
  clearTimeout(searchTimer)
  for (const u of imageBlobUrls) URL.revokeObjectURL(u)
  imageBlobUrls.length = 0
})
</script>

<style scoped>
.pg-view { display: flex; flex-direction: column; min-height: 0; height: 100%; }
.pg-bar { padding: 10px 14px 8px; border-bottom: 1px solid #edf0f5; background: #fbfcfe; }
.pg-row { display: flex; align-items: center; gap: 8px; min-width: 0; flex-wrap: wrap; }
.pg-name { font-size: 14px; font-weight: 600; color: #1f2d3d; margin: 0; }
.pg-sub { font-size: 12px; color: #7a8794; }
.pg-path { font: 11px/1.5 Consolas, monospace; color: #a4b1c1; margin-top: 2px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pg-chips { margin-top: 4px; }
.pg-pill { font-size: 11px; padding: 1px 7px; border-radius: 9px; background: #eef2f7; color: #55606d; }
.pg-pill.ok { background: #e7f6ee; color: #0b795a; }
.pg-pill.error { background: #fdecea; color: #b13c33; }
.pg-pill.note { background: #f2f4f7; color: #7a8794; }
.pg-pill.purple { background: #f1edff; color: #6848c5; }
.pg-pill.blue { background: #e8f0fe; color: #1a56b0; }
.pg-notice { margin-top: 6px; padding: 6px 9px; border-radius: 6px;
  background: #fff8e6; color: #8a6d1f; font-size: 12px; }
.pg-controls { display: flex; align-items: center; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
.pg-select {
  max-width: 260px; font-size: 12px; padding: 4px 8px; border-radius: 6px;
  border: 1px solid #d7dee8; background: #fff; color: #303b47;
}
.pg-toggle { display: flex; border: 1px solid #d7dee8; border-radius: 6px; overflow: hidden; }
.pg-toggle button { border: 0; background: #fff; font-size: 12px; padding: 4px 10px; cursor: pointer; color: #55606d; }
.pg-toggle button.on { background: #2f6feb; color: #fff; }
.pg-formats { margin-top: 8px; width: fit-content; }
.pg-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.pg-btn { font-size: 12px; padding: 3px 9px; border-radius: 6px; border: 1px solid #d7dee8;
  background: #fff; color: #55606d; cursor: pointer; }
.pg-btn.on { background: #2f6feb; border-color: #2f6feb; color: #fff; }
.pg-nav { font-size: 12px; padding: 3px 8px; border-radius: 6px; border: 1px solid #d7dee8;
  background: #fff; color: #55606d; cursor: pointer; }
.pg-nav:disabled { opacity: .4; cursor: default; }
.pg-search { flex: 1; min-width: 160px; font-size: 12px; padding: 4px 8px;
  border-radius: 6px; border: 1px solid #d7dee8; }
.pg-hit { font-size: 11px; color: #8a6d1f; }
.pg-check { display: flex; align-items: center; gap: 4px; font-size: 12px; color: #55606d; }
.pg-body { flex: 1; min-height: 0; overflow: auto; padding: 10px 14px 16px; }
.pg-empty { color: #8a96a3; font-size: 13px; padding: 32px 8px; text-align: center; }
</style>
