<template>
  <div class="pg-view">
    <!-- 工具条：对应 viewer 的 #bar 精简版。会话级信息 + 分类/窗口切换 + 搜索。 -->
    <div class="pg-bar">
      <div class="pg-row">
        <h3 class="pg-name" :title="session?.name">{{ session?.name || '未选择会话' }}</h3>
        <span class="pg-sub">{{ subtitle }}</span>
        <span v-if="scoreText" class="pg-pill" :class="scoreClass">{{ scoreText }}</span>
        <span v-if="level" class="pg-pill purple">等级 {{ level }}</span>
        <span v-if="isEvaluated" class="pg-pill note">评价版</span>
      </div>
      <div class="pg-path" :title="sourcePath">{{ sourcePath }}</div>

      <div v-if="timeline.items.length" class="pg-timeline" :title="timeline.title">
        <button v-for="it in timeline.items" :key="it.key" class="pg-tl-item"
          :class="{ on: it.active, changed: it.changed, gap: it.gap }" :disabled="it.disabled"
          :title="it.title" @click="it.onClick">{{ it.label }}</button>
      </div>

      <div v-if="notice" class="pg-notice">{{ notice }}</div>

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
        <label v-if="imageCount" class="pg-check">
          <input v-model="onlyImages" type="checkbox" /> 只看含图 · {{ imageCount }}
        </label>
        <input v-model="query" class="pg-search" type="search" placeholder="搜索轨迹或调用 ID" />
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
      <TrajBlocks v-else-if="blocks.length" :blocks="filteredBlocks"
        :resolve-image="imageSrc" :scroll="false"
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
// 这里只做三件事：选窗口、把消息/步骤/事件转成块（utils/panguml.js）、
// 再叠一条会话级工具条。所以不重复实现 viewer 的 renderSteps/detail 两个
// 大函数，也不引入它自己的样式体系。
import { ref, computed, watch, onMounted, onBeforeUnmount, reactive } from 'vue'
import TrajBlocks from '../TrajBlocks.vue'
import api from '../../api'
import {
  PG_LABELS, PG_TRACKS, TRAJ_NAMES,
  attachToolResults, parseJsonl, segmentReason, stepsToBlocks, eventsToBlocks, windowToBlocks,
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
})

const emit = defineEmits(['window-change'])

const track = ref('')
const windowIdx = ref(0)
const evaluated = ref(false)
const query = ref('')
const lazy = ref({})          // path → { text, truncated, bad }
const lazyError = ref('')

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

const sourcePath = computed(() => activeEntry.value?.item?.path || props.session?.root || '')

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
    try { return windowToBlocks(JSON.parse(line)) } catch { return [] }
  }
  // Roller：优先 ACTF（逐步），没有时退回原始事件
  const actf = s.available?.find(a => a.name === 'trace_actf.json')
  if (actf) {
    const text = textOf(actf.path)
    if (text == null) return []
    try { return stepsToBlocks(JSON.parse(text)) } catch { return [] }
  }
  const trace = s.available?.find(a => a.name === 'trace.jsonl' || a.name === 'subagents.jsonl')
  if (trace) {
    const text = textOf(trace.path)
    if (text == null) return []
    return eventsToBlocks(parseJsonl(text).rows)
  }
  return []
})

// 工具结果按调用 ID 挂到对应调用下面（viewer showCalls 的口径）；
// 同 id 多次出现时不猜测归属。
const blocks = computed(() => attachToolResults(rawBlocks.value))

const imageCount = computed(() => blocks.value.filter(b => b.part_type === 'image').length)
const onlyImages = ref(false)

// 图片块：后端压缩后 content 是 { __pangu_image__: {row,msg,block,mime,...} } 定位标记，
// 原图走 /pangu/image 按需取回（与网关 GatewayViewer 同一做法；<img src> 不走 axios
// 拦截器，不能直接把接口塞进 src，必须先取 blob 再换成本地 URL）。
const imageUrls = reactive(new Map())   // sha/key → blob URL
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
        task: props.task, file: sourcePath.value,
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

const blocksKey = computed(() => `${props.session?.root || ''}::${sourcePath.value}::${windowIdx.value}::${evaluated.value}`)

const filteredBlocks = computed(() => {
  const q = query.value.trim().toLowerCase()
  return blocks.value.filter(b => {
    if (onlyImages.value && b.part_type !== 'image' && !(b.children || []).some(c => c.part_type === 'image')) return false
    if (!q) return true
    return JSON.stringify(b).toLowerCase().includes(q)
  })
})

// 时间线：分段/窗口对照条（viewer showTimeline 的简化版）。
// 只展示当前会话的窗口或分段，点击切换；没有分段信息时不显示。
const timeline = computed(() => {
  const s = props.session
  if (!s) return { items: [], title: '' }
  if (s.kind === 'panguml') {
    const list = s.pg || []
    if (list.length < 2) return { items: [], title: '' }
    const active = activeWindow.value
    return {
      title: `PanguML 已导入 ${list.length} / ${list[0]?.total ?? '—'} 窗 · 窗口数不等于压缩次数`,
      items: list.map((w, i) => ({
        key: w.id || i,
        label: `P${w.index ?? i + 1}`,
        active: w === active,
        changed: false,
        gap: !w.entries?.length,
        disabled: false,
        title: `窗口 ${w.index ?? '—'} / ${w.total ?? '—'} · ${PG_LABELS[w.track] || w.track || ''}`,
        onClick: () => {
          const vis = visibleWindows.value.indexOf(w)
          if (vis >= 0) windowIdx.value = vis
        },
      })),
    }
  }
  const parts = s.info?.trajectory?.sft_segments
  if (!Array.isArray(parts) || parts.length < 2) return { items: [], title: '' }
  return {
    title: `Roller ${parts.length} 段 · 点击查看该段`,
    items: parts.map((p, i) => ({
      key: i,
      label: `R${i + 1}`,
      active: false,
      changed: !!p.window_break,
      gap: false,
      disabled: true,
      title: segmentReason(p),
      onClick: () => {},
    })),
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
  const entry = activeEntry.value
  const info = entry ? lazy.value[entry.item.path] : null
  return info?.truncated ? '文件过大，仅解析了尾部部分窗口；完整内容请下载原文件。' : ''
})

const notice = computed(() => {
  const s = props.session
  const parts = [
    lazyError.value,
    s?.readError,
    isPangu.value && activeWindow.value && activeWindow.value.track === 'l1'
      ? '末条仍在调用工具或缺少正文，属 l1 分类。' : '',
  ]
  return parts.filter(Boolean).join('　')
})

const emptyHint = computed(() => {
  if (lazyError.value) return lazyError.value
  if (!isPangu.value && props.session) return '该会话没有可展示的轨迹文件（需要 trace_actf.json 或 trace.jsonl）。'
  if (isPangu.value && !windows.value.length) return '这个目录只有过滤统计，没有可用的训练窗口。'
  return '这个窗口没有可展示的消息。'
})

// ── 懒加载 ────────────────────────────────────────────────────────────────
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

// 当前窗口所在的 converted*.jsonl 必须有全文才能切行（后端 limit 已到 2M 上限）。
watch(() => props.session, async (s) => {
  lazy.value = {}
  lazyError.value = ''
  track.value = ''
  windowIdx.value = 0
  evaluated.value = false
  query.value = ''
  if (!s) return
  if (s.kind === 'panguml') {
    const paths = new Set(s.pg.flatMap(w => w.entries.map(e => e.item.path)))
    await Promise.all([...paths].map(p => ensure(p)))
    // 同一窗口可能既有原版也有评价版：默认看原版（没有原版时才看评价版）
    evaluated.value = !s.pg.some(w => w.entries.some(e => !e.item.evaluated))
  } else {
    for (const name of TRAJ_NAMES) {
      const f = s.available?.find(a => a.name === name)
      if (f) await ensure(f.path)
    }
  }
}, { immediate: true })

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

function trackLabel (t) { return PG_LABELS[t] || t || '窗口' }

onMounted(() => {
  if (activeWindow.value) emit('window-change', activeWindow.value, activeEntry.value)
})
onBeforeUnmount(() => {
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
.pg-pill { font-size: 11px; padding: 1px 7px; border-radius: 9px; background: #eef2f7; color: #55606d; }
.pg-pill.ok { background: #e7f6ee; color: #0b795a; }
.pg-pill.error { background: #fdecea; color: #b13c33; }
.pg-pill.note { background: #f2f4f7; color: #7a8794; }
.pg-pill.purple { background: #f1edff; color: #6848c5; }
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
.pg-search { flex: 1; min-width: 160px; font-size: 12px; padding: 4px 8px;
  border-radius: 6px; border: 1px solid #d7dee8; }
.pg-check { display: flex; align-items: center; gap: 4px; font-size: 12px; color: #55606d; }
.pg-timeline { display: flex; gap: 4px; overflow-x: auto; padding: 6px 0 2px; }
.pg-tl-item { flex: none; font-size: 11px; padding: 2px 8px; border-radius: 6px;
  border: 1px solid #d7dee8; background: #fff; color: #55606d; cursor: pointer; }
.pg-tl-item.changed { border-color: #e6a23c; color: #8a6d1f; background: #fff8e6; }
.pg-tl-item.on { background: #2f6feb; border-color: #2f6feb; color: #fff; }
.pg-tl-item:disabled { cursor: default; opacity: .7; }
.pg-tl-item.gap { opacity: .4; }
.pg-body { flex: 1; min-height: 0; overflow: auto; padding: 10px 14px 16px; }
.pg-empty { color: #8a96a3; font-size: 13px; padding: 32px 8px; text-align: center; }
</style>
