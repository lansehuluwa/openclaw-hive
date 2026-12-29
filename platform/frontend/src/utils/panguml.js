// PanguML / Roller 交付物的解析规则。
//
// 逻辑移植自本地查看器 ~/openclaw-task/traj/viewer.html（函数对应关系：
//   panguSessions      → parsePanguSession
//   addFiles(roller 段) → parseRollerSession
//   pgReview / metrics / seconds / sum / names / pgName / pgLabels / pgTracks
// 原样保留其判定口径，便于对照上游更新）。
//
// 与 viewer 的差别只有输入输出：
//   1. 输入不是 File，而是 { path, name, text }（文本已由 /artifacts/content 取回）；
//      窗口切分仍按行位置记录 start/end，只是改成在字符串上切。
//   2. 输出是纯数据（会话/窗口/summary），**不含 DOM**；渲染统一交给 TrajBlocks，
//      本模块只负责把消息/步骤/事件转成它认识的块结构。
// 这样 .vue 之外也能被 node 直接 import，进 platform/test/test_panguml_js.py。
'use strict'

const array = x => (Array.isArray(x) ? x : [])
const object = x => x !== null && typeof x === 'object' && !Array.isArray(x)
export const str = v => (typeof v === 'string' ? v : '')

// ── 常量（与 viewer 一致） ─────────────────────────────────────────────────
export const PG_NAME = /^converted(?:_(fold|l1|truncated))?(_with_eval)?\.jsonl$/i
export const PG_LABELS = {
  main: 'main · 普通',
  fold: 'fold · 分段',
  l1: 'l1 · 末条未完',
  truncated: 'truncated · 截断',
  rules: '已过滤',
}
export const PG_TRACKS = {
  main: '普通会话',
  fold: '拆分后的上下文窗口',
  l1: '已有实质回答，末条仍在调用工具或缺少正文',
  truncated: '截断或需单独核查的记录',
}
// Roller / 旧格式的会话文件，顺序即展示优先级。
export const TRAJ_NAMES = [
  'trace_actf.json', 'trace_sft.json', 'sft.jsonl',
  'trace.jsonl', 'sft_segments.jsonl', 'subagents.jsonl',
]
export const TRAJ_LABELS = ['ACTF', 'SFT', '训练样本集', '原始事件', '分段 SFT', '子助手事件']
export const FILE_HELP = new Map([
  ['filter_stats.json', ['各分类有多少条记录', '核对过滤规则和转换错误']],
  ['trace.jsonl', ['发生了什么', '追溯、调试']],
  ['subagents.jsonl', ['子助手独立记录了什么', '按子会话查看原始事件']],
  ['trace_actf.json', ['怎么完成的', '可视化、轨迹分析']],
  ['trace_sft.json', ['模型应该怎么回答', '单样本训练与检查']],
  ['sft.jsonl', ['有哪些可用训练样本', '批量训练']],
  ['sft_segments.jsonl', ['每段上下文里模型实际看到了什么', '按窗口查看输入和训练目标']],
  ['info.json', ['这份样本的基本信息', '样本管理']],
  ['traj_stats_result.json', ['任务执行质量如何', 'Hive 质量统计']],
])

// 首屏要预读的文件：没有它们就打不开任何会话。
// sft.jsonl / trace_sft.json / subagents.jsonl / sft_segments/*.json / trace.jsonl 全文
// 都按需加载（见 ArtifactWorkspace 的 ensureSessionFile）。
const CORE_RE = /^(converted(?:_(fold|l1|truncated))?(_with_eval)?\.jsonl|filter_stats\.json|info\.json|traj_stats_result\.json|evaluator_use\.log|trace_actf\.json)$/i
export function isCoreFile(name) {
  return CORE_RE.test(String(name || ''))
}

// 后端 /pangu/file 接受的 converted*.jsonl（PanguML 窗口文件走压缩+按行续拉，
// 不再走 /content 的 2M 字符分页，避免长窗口行被切半报「第 1 行无法读取」）。
export function isPanguJsonl (rel) {
  const r = String(rel || '').replace(/\\/g, '/')
  return /(^|\/)logs\/panguml\/(?:rules\/[^/]+\/)?converted(?:_(?:fold|l1|truncated))?(?:_with_eval)?\.jsonl$/i.test(r)
    || PG_NAME.test(r.slice(r.lastIndexOf('/') + 1))
}

// 分段 SFT 单文件（sft_segments/<n>.json）：单个 JSON 对象，含图片时同样会超
// /content 的 2M 字符上限，改走 /pangu/file 的压缩读取。
export function isPanguSegment (rel) {
  return /(^|\/)sft_segments\/\d+\.json$/i.test(String(rel || '').replace(/\\/g, '/'))
}

// ── 路径判定 ───────────────────────────────────────────────────────────────
// PanguML 文件按**目录**归组：converted*.jsonl 与普通 jsonl 同扩展名，
// 只能靠路径里的 logs/panguml 或 rules/ 子目录识别。rules/<name>/ 归到同一根，
// 否则一个会话的普通窗口和过滤清单会被拆成两个条目。
export function pangumlRootOf(rel) {
  const r = String(rel || '').replace(/\\/g, '/')
  const m = r.match(/^(.*?(?:^|\/)logs\/panguml\/)/i)
  if (m) return m[1]
  // 兜底：路径里没有 logs/panguml 时，converted*.jsonl 所在目录就是根。
  const dir = r.slice(0, r.lastIndexOf('/') + 1)
  const name = r.slice(r.lastIndexOf('/') + 1)
  if (PG_NAME.test(name) || name.toLowerCase() === 'filter_stats.json') {
    return dir.replace(/(^|\/)rules\/[^/]+\/$/i, '$1')
  }
  return null
}

// Roller / 旧格式交付物：logs/roller/ 或旧交付物的 logs/ 本身。
export function sessionRootOf(rel) {
  const r = String(rel || '').replace(/\\/g, '/')
  const name = r.slice(r.lastIndexOf('/') + 1)
  // sft_segments/<n>.json 也属于会话：分段差异 tab 要按需读它们
  const isSegment = /(^|\/)sft_segments\/\d+\.json$/i.test(r)
  if (!isSegment && !TRAJ_NAMES.includes(name) && name.toLowerCase() !== 'info.json'
      && name.toLowerCase() !== 'evaluator_use.log'
      && name.toLowerCase() !== 'traj_stats_result.json') return null
  const m = r.match(/^(.*?(?:^|\/)logs\/roller\/)/i)
  if (m) return m[1]
  // 旧交付物的 logs/：info.json / evaluator_use.log / traj_stats_result.json
  // 直接落在 logs/ 下，其它格式文件各自可能还在子目录里。
  const g = r.match(/^(.*?(?:^|\/)logs\/)/i)
  return g ? g[1] : null
}

const baseName = rel => String(rel || '').slice(String(rel || '').lastIndexOf('/') + 1)

// ── 小工具（viewer 原样） ─────────────────────────────────────────────────
const readJSON = f => JSON.parse(String(f.text || '').replace(/^\uFEFF/, ''))

function seconds (data) {
  const ms = Date.parse(data?.finished_at) - Date.parse(data?.started_at)
  if (ms >= 0) return ms / 1000
}
// 未记录的计数不按 0 处理。只对同一份 ACTF 汇总。
function sum (values) {
  if (values.length && values.every(Number.isFinite)) return values.reduce((a, b) => a + b, 0)
}

export function metrics (data) {
  const steps = array(data?.steps).filter(object)
  const total = key => sum(steps.map(r => r.metric?.[key] ?? r.metric?.[`${key}_len`]))
  const input = total('prompt_tokens_len')
  const output = total('completion_tokens_len')
  return {
    steps: steps.length,
    input,
    output,
    tokens: sum([input, output]),
    cache: total('cache_read_tokens'),
    write: total('cache_write_tokens'),
    duration: seconds(data),
    start: data?.started_at,
    end: data?.finished_at,
    calls: steps.reduce((n, r) => n + array(r.assistant_content?.tool_calls ?? r.tools).length, 0),
    thoughts: steps.filter(r => r.assistant_content?.reasoning_content).length,
    reason: data?.sft_unavailable_reason,
  }
}

// 评价副本里同时有摘要和完整评审。level 也可能由转换器推断，不能拿它当完成度。
export function pgReview (data) {
  const unique = data?.meta_info?.unique_info
  const summary = array(unique?.eval_info).find(object)
  const list = array(unique?.eval_result?.eval_rubrics_list).filter(object)
  const full = list[list.length - 1]
  if (summary || full) return { ...summary, ...full }
}

// ── PanguML 会话解析 ──────────────────────────────────────────────────────
// 一个分类文件可以包含多个任务；同一任务的原版与评价版共享 unique_info.uuid，
// 所以窗口按 uuid（无则 context_window）跨分类合并，而不是按文件/行号。
//
// files: [{ path, name, text }]，必须已包含该根目录下的所有 converted*/filter_stats。
// 返回 { sessions: [...], stats, errors }
export function parsePanguSession (root, files) {
  const sessions = new Map()
  const errors = []
  let stats
  for (const item of files) {
    const name = baseName(item.path).toLowerCase()
    try {
      if (name === 'filter_stats.json') {
        stats = readJSON(item)
        continue
      }
      const match = PG_NAME.exec(name)
      if (!match) continue
      item.track = String(item.path).slice(root.length).startsWith('rules/') ? 'rules' : (match[1] || 'main')
      item.evaluated = !!match[2]
      const text = String(item.text || '').replace(/^\uFEFF/, '')
      let start = 0
      let line = 1
      while (start <= text.length) {
        let end = text.indexOf('\n', start)
        if (end < 0) end = text.length
        const row = text.slice(start, end)
        if (row.trim()) {
          let data
          try { data = JSON.parse(row) } catch { data = undefined }
          const meta = data?.meta_info
          if (!object(meta) || !Array.isArray(data.messages)) {
            errors.push(`${item.path} 第 ${line} 行`)
          } else {
            const key = JSON.stringify([meta.task_id, meta.session_id])
            if (!sessions.has(key)) sessions.set(key, { meta, windows: new Map() })
            const session = sessions.get(key)
            const id = meta.unique_info?.uuid || meta.context_window || `${item.path}#${line}`
            if (!session.windows.has(id)) {
              session.windows.set(id, {
                id,
                index: meta.context_window,
                total: meta.context_windows,
                track: item.track,
                boundary: meta.unique_info?.compact_segment?.start_compact_uuid,
                entries: [],
                results: new Set(array(data.messages).filter(m => m?.role === 'tool').map(resultId)),
              })
            }
            const slot = session.windows.get(id)
            const score = pgReview(data)?.completion
            if (Number.isFinite(score)) slot.score = score
            slot.entries.push({ item, line, start, end })
          }
        }
        if (end >= text.length) break
        start = end + 1
        line += 1
      }
    } catch { errors.push(item.path) }
  }

  if (!sessions.size) sessions.set('', { meta: {}, windows: new Map() })
  const out = []
  for (const { meta, windows } of sessions.values()) {
    const pg = [...windows.values()].sort((a, b) => (a.index ?? 0) - (b.index ?? 0))
    const scores = new Set(pg.map(w => w.score).filter(Number.isFinite))
    const task = str(meta.task_id)
    out.push({
      kind: 'panguml',
      root,
      files,
      pg,
      pgFiles: files,
      pgStats: stats,
      session: meta.session_id,
      task,
      name: task || root.split('/').filter(Boolean).at(-2) || baseName(files[0]?.path || ''),
      model: str(meta.teacher),
      harness: str(meta.harness),
      windows: pg.length,
      score: scores.size === 1 ? [...scores][0] : undefined,
      scoreSource: scores.size === 1 ? '完成度' : '',
      readError: errors.length ? `无法读取 ${errors.slice(0, 3).join('、')}，已跳过。` : '',
    })
  }
  return { sessions: out, stats, errors }
}

function resultId (r) {
  return r?.toolCallId ?? r?.tool_call_id
}

// ── Roller / 旧格式会话解析 ────────────────────────────────────────────────
// files: [{ path, name, text }]。除核心文件外只用来取摘要，
// 没有正文的文件（sft/sft_segments/subagents）在界面上按需加载。
export function parseRollerSession (root, files) {
  const byName = new Map(files.map(f => [baseName(f.path).toLowerCase(), f]))
  const errors = []
  const json = (file) => {
    if (!file) return null
    try { return readJSON(file) } catch { errors.push(file.path); return null }
  }
  const infoFile = byName.get('info.json')
  const infoDir = infoFile ? infoFile.path.slice(0, infoFile.path.lastIndexOf('/') + 1) : root
  const info = json(infoFile) || {}
  const hive = json(byName.get('traj_stats_result.json')) || {}

  let metricsResult = {}
  const actf = byName.get('trace_actf.json')
  if (actf) {
    const data = json(actf)
    if (data) metricsResult = metrics(data)
  }

  let evaluations = []
  const evalLog = byName.get('evaluator_use.log')
  if (evalLog) {
    for (const line of String(evalLog.text || '').split(/\r?\n/)) {
      if (!line.trim()) continue
      try {
        const entry = JSON.parse(line)
        if (Number.isInteger(entry?.turn) && (object(entry.evaluation) || entry.error)) evaluations.push(entry)
      } catch { errors.push(evalLog.path) }
    }
  }

  const available = []
  for (const [i, name] of TRAJ_NAMES.entries()) {
    if (byName.has(name)) available.push({ path: byName.get(name).path, label: TRAJ_LABELS[i], name })
  }
  // 分段 SFT：info.json 的 trajectory.sft_segments 列出每段文件（相对 info 目录），
  // 没列时退回目录里的 sft_segments/<n>.json。
  const segMeta = array(info.trajectory?.sft_segments).filter(object)
  let segments = segMeta.map((m, i) => ({
    ...m,
    index: i + 1,
    path: infoDir + str(m.path),
  })).filter(m => m.path)
  if (!segments.length) {
    segments = files
      .filter(f => /(^|\/)sft_segments\/\d+\.json$/i.test(f.path))
      .sort((a, b) => a.path.localeCompare(b.path, undefined, { numeric: true }))
      .map((f, i) => ({ index: i + 1, path: f.path }))
  }
  const segmentsAvailable = segments.length > 0

  // 评分：优先 info.json 的 bench，其次评审日志里唯一一组一致的有效评分，
  // 最后才是 traj_stats_result 的首次评审完成度（与 viewer 同口径）。
  let score
  let scoreSource = ''
  const bench = info.runtime?.bench
  let graderError = ''
  if (bench) {
    graderError = bench.error || bench.scores?.error || ''
    const value = bench.scores?.[bench.score_key || 'overall_score']
    if (Number.isFinite(value) && !graderError) score = value
  } else if (evaluations.length) {
    const groups = new Set(evaluations.map(e => JSON.stringify([e.run_id, e.agent_name, e.query])))
    const scored = evaluations.filter(e => !e.error && Number.isFinite(e.evaluation?.completion))
    if (groups.size === 1 && scored.length) {
      const last = scored[scored.length - 1]
      score = last.evaluation.completion
      scoreSource = `Hive 第 ${last.turn} 轮${last === evaluations[evaluations.length - 1] ? '最终评分' : '阶段评分'}`
    } else if (evaluations.every(e => e.error)) {
      scoreSource = '评审失败'
    }
  } else if (Number.isFinite(hive.best_completion)) {
    score = hive.best_completion
    scoreSource = 'Hive 首次评审'
  }

  const task = str(info.task_id) || str(hive.task)
  return {
    kind: 'sessions',
    root,
    infoDir,
    files,
    task,
    name: task || root.split('/').filter(Boolean).at(-2) || baseName(files[0]?.path || ''),
    info,
    hive,
    evaluations,
    available,
    segments,
    segmentsAvailable,
    usage: object(info.usage) ? info.usage : {},
    status: str(info.status),
    imported: !!info.provenance?.import,
    title: str(info.title),
    error: str(info.error),
    bench: object(info.runtime?.bench) ? info.runtime.bench : null,
    timing: object(info.timing) ? info.timing : {},
    model: str(info.model) || str(hive.harness),
    harness: str(info.harness) || str(hive.harness),
    metrics: metricsResult,
    score,
    scoreSource,
    graderError,
    readError: errors.length ? `有 ${errors.length} 个文件无法读取，已跳过。` : '',
  }
}

// 分段 SFT 每段对应的 ACTF 步区间（viewer showTimeline 的 ranges 口径）。
// segs: 按段序的解析后对象 [{ target_start_index, messages }]
export function segmentStepRanges (segs) {
  const ranges = []
  let end = 0
  for (const data of array(segs)) {
    if (!Number.isInteger(data?.target_start_index)) return null
    const count = array(data.messages).slice(data.target_start_index)
      .filter(m => m?.role === 'assistant').length
    if (!count) return null
    ranges.push([end + 1, end + count])
    end += count
  }
  return ranges.length ? ranges : null
}

// ── 路径 → 会话分组（文件导航的两个新视图用） ──────────────────────────────
// entries: flatEntries [{ rel, name, size }]
// 返回 { panguml: [{ root, files: [...] }], sessions: [{ root, files: [...] }] }
export function groupDeliverySessions (entries) {
  const panguml = new Map()
  const sessions = new Map()
  for (const e of entries) {
    const pgRoot = pangumlRootOf(e.rel)
    if (pgRoot) {
      if (!panguml.has(pgRoot)) panguml.set(pgRoot, [])
      panguml.get(pgRoot).push(e)
      continue
    }
    // trace.jsonl / subagents.jsonl 在 panguml 根下时已被上一个分支吃掉，
    // 这里只收 roller/旧 logs 下的文件；logs/panguml 之外的同名文件不误收。
    if (/\/logs\/panguml\//i.test(e.rel)) continue
    const root = sessionRootOf(e.rel)
    if (root) {
      if (!sessions.has(root)) sessions.set(root, [])
      sessions.get(root).push(e)
    }
  }
  // 旧交付物在 logs/ 根下只放元数据（evaluator_use.log / traj_stats_result.json），
  // 同目录已有 logs/roller/ 时把它们并进 roller 会话，不单独列一个「仅元数据」条目。
  for (const root of [...sessions.keys()]) {
    if (!/logs\/$/i.test(root)) continue
    const rollerRoot = root + 'roller/'
    if (sessions.has(rollerRoot)) {
      sessions.set(rollerRoot, sessions.get(rollerRoot).concat(sessions.get(root)))
      sessions.delete(root)
    }
  }
  const toList = map => [...map.entries()]
    .map(([root, files]) => ({ root, files: files.sort((a, b) => a.rel.localeCompare(b.rel)) }))
    .sort((a, b) => a.root.localeCompare(b.root))
  return { panguml: toList(panguml), sessions: toList(sessions) }
}

// ── 消息 / 步骤 / 事件 → TrajBlocks 块 ─────────────────────────────────────
// 块结构与 utils/trajectory.js 的 blk() 完全一致（缺字段显式 null）：
// { role, part_type, content, tool_name, args, isError, exitCode }
function block (role, partType, content, extra = {}) {
  return {
    role,
    part_type: partType,
    content: content === undefined ? null : content,
    tool_name: null,
    args: null,
    isError: null,
    exitCode: null,
    id: null,
    ...extra,
  }
}
const pretty = x => (typeof x === 'string' ? x : JSON.stringify(x, null, 2))

// viewer 把「[ 开头且含 image 的字符串」当序列化块还原，这里同口径。
function reviveParts (value) {
  if (typeof value === 'string' && value.trimStart().startsWith('[') && value.includes('image')) {
    try {
      const blocks = JSON.parse(value)
      if (array(blocks).some(p => p && typeof p === 'object')) return blocks
    } catch { /* 普通文本 */ }
  }
  return value
}

const IMAGE_TYPES = ['image', 'image_url', 'input_image']

function partsToBlocks (role, value, out) {
  const part = reviveParts(value)
  if (typeof part === 'string') {
    if (part !== '') out.push(block(role, role === 'tool' ? 'toolResult' : 'text', part))
    return
  }
  if (part == null) return
  if (!Array.isArray(part)) {
    out.push(block(role, 'text', pretty(part)))
    return
  }
  for (const p of part) {
    if (p == null) continue
    if (typeof p === 'string') {
      out.push(block(role, role === 'tool' ? 'toolResult' : 'text', p))
      continue
    }
    if (IMAGE_TYPES.includes(p.type)) {
      // 后端压缩后的图片占位标记（原图由 /pangu/image 按需取回，同网关做法）
      const marker = p.__pangu_image__ ? p
        : (p.image_url?.__pangu_image__ ? p.image_url
          : (p.image_url?.url?.__pangu_image__ ? p.image_url.url : null))
      if (marker) {
        out.push(block(role, 'image', marker, { details: marker.mime || null }))
        continue
      }
      const src = p.image_url?.url || p.image_url || p.url
        || (p.source?.data ? `data:${p.source?.media_type || p.mimeType || p.mime_type};base64,${p.source.data}` : '')
      out.push(block(role, 'image', typeof src === 'string' ? src : null,
        { details: p.source?.media_type || p.mime_type || null }))
      continue
    }
    if (p.type === 'tool_result' && Array.isArray(p.content)) {
      partsToBlocks('tool', p.content, out)
      continue
    }
    const type = p.type === 'thinking' ? 'thinking'
      : p.type === 'tool_use' ? 'toolCall'
        : p.type === 'tool_result' ? 'toolResult'
          : 'text'
    if (type === 'toolCall') {
      out.push(block(role, 'toolCall', null, {
        tool_name: p.name || null,
        args: p.input ?? p.args ?? null,
      }))
      continue
    }
    const text = typeof p.text === 'string' ? p.text : (p.content ?? p)
    out.push(block(role, type, typeof text === 'string' ? text : pretty(text),
      type === 'toolResult' && (p.is_error === true || p.isError === true) ? { isError: true } : {}))
  }
}

// PanguML 窗口（{ messages, tools, meta_info }）→ 块数组。
// assistant 的 tool_calls 单列成 toolCall 块，和 viewer 的 detail 一致。
export function windowToBlocks (windowData, opts = {}) {
  const out = []
  const messages = array(windowData?.messages).filter(object)
  const targetStart = Number.isInteger(opts.targetStartIndex)
    ? opts.targetStartIndex : windowData?.target_start_index
  const pgTrack = opts.track || ''
  for (const [msgIdx, m] of messages.entries()) {
    const role = m.role || 'assistant'
    const first = out.length
    partsToBlocks(role, m.content, out)
    if (role === 'tool' && resultId(m)) {
      for (let k = first; k < out.length; k += 1) out[k].id = resultId(m)
    }
    const calls = array(m.tool_calls).filter(object)
    for (const c of calls) {
      const fn = c.function || c.custom || c
      out.push(block(role, 'toolCall', null, {
        tool_name: fn.name || c.toolName || '工具调用',
        args: fn.arguments ?? fn.input ?? null,
        id: c.id ?? c.call_id ?? null,
      }))
    }
    // viewer renderSteps 的徽标口径：权重 0 / 训练目标 / 历史上下文 / 思考 / 工具 N
    const badges = []
    if (role === 'assistant') {
      if (m.weight === 0) badges.push({ text: '权重 0 · 不训练', cls: '' })
      else if (pgTrack && !['rules', 'truncated'].includes(pgTrack)) {
        badges.push({ text: '训练目标', cls: 'ok' })
      } else if (Number.isInteger(targetStart)) {
        badges.push(msgIdx >= targetStart
          ? { text: '训练目标', cls: 'ok' } : { text: '历史上下文', cls: '' })
      }
      if (m.reasoning_content) {
        badges.push({ text: `思考 ${pretty(m.reasoning_content).length}`, cls: 'purple' })
      }
      if (calls.length) badges.push({ text: `工具 ${calls.length}`, cls: 'blue' })
    }
    for (let k = first; k < out.length; k += 1) {
      out[k].step = msgIdx + 1
      if (badges.length) out[k].badges = badges
    }
  }
  return out
}

// Roller 的 trace_actf.json（steps[]）→ 块数组。
// 一步 = 主助手的一次回复，可能同时调用多个工具（viewer 的 detail 同口径）。
export function stepsToBlocks (data) {
  const out = []
  for (const [i, step] of array(data?.steps).filter(object).entries()) {
    const first = out.length
    if (step.user_content != null) partsToBlocks('user', step.user_content, out)
    const a = step.assistant_content
    if (typeof a === 'string') {
      out.push(block('assistant', 'text', a))
    } else if (object(a)) {
      if (a.reasoning_content) out.push(block('assistant', 'thinking', pretty(a.reasoning_content)))
      if (a.content != null) partsToBlocks('assistant', a.content, out)
      for (const c of array(a.tool_calls ?? step.tools).filter(object)) {
        const fn = c.function || c.custom || c
        out.push(block('assistant', 'toolCall', null, {
          tool_name: fn.name || c.toolName || '工具调用',
          args: fn.arguments ?? fn.input ?? null,
          id: c.id ?? c.call_id ?? null,
        }))
      }
    }
    for (const o of array(step.observation).filter(object)) {
      const content = o.content ?? o.text ?? o
      out.push(block('tool', 'toolResult', typeof content === 'string' ? content : pretty(content), {
        id: resultId(o) || null,
        ...(o.isError === true || o.is_error === true ? { isError: true } : {}),
      }))
    }
    const badges = []
    const calls = array(a?.tool_calls ?? step.tools).filter(object)
    if (a?.reasoning_content) badges.push({ text: `思考 ${pretty(a.reasoning_content).length}`, cls: 'purple' })
    if (calls.length) badges.push({ text: `工具 ${calls.length}`, cls: 'blue' })
    const m = step.metric || {}
    if (m.prompt_tokens_len != null || m.completion_tokens_len != null) {
      badges.push({ text: `${num(m.prompt_tokens_len)} / ${num(m.completion_tokens_len)} tok`, cls: '' })
    }
    const secs = seconds(step)
    if (secs) badges.push({ text: `${secs.toFixed(2)} s`, cls: '' })
    const stepNo = step.step_id ?? i + 1
    for (let k = first; k < out.length; k += 1) {
      out[k].step = stepNo
      if (badges.length) out[k].badges = badges
    }
  }
  return out
}

const num = n => (Number.isFinite(n) ? Number(n).toLocaleString('en-US') : '—')

// trace.jsonl / subagents.jsonl 的逐行事件（viewer 的 eventInfo + detail 同口径）。
export function eventsToBlocks (rows) {
  const out = []
  for (const [rowIndex, raw] of array(rows).filter(object).entries()) {
    let r = raw
    if (r.parent_session_id && r.session_id && object(r.record)) r = r.record
    if (r.evaluator_agent && r.turn != null) {
      const score = r.evaluation?.completion
      out.push(block('assistant', 'text',
        `第 ${r.turn} 轮 · ${Number.isFinite(score) ? `${score} / 1` : '未评分'}${r.error ? `（${r.error}）` : ''}`))
      if (r.evaluation?.reason) out.push(block('assistant', 'thinking', r.evaluation.reason))
      continue
    }
    const p = r.payload?.event ?? r.payload ?? r
    const m = r.message ?? p.message ?? p.data?.message ?? p.data?.assistant
      ?? r.response?.choices?.[0]?.message ?? p
    const title = [r.event || r.type, p !== r && p.type, object(m) && m.role]
      .filter(v => typeof v === 'string').join(' · ') || '事件'
    const text = typeof m === 'string' ? m : (m.content ?? m.text ?? m.output ?? p.data?.text)
    const first = out.length
    if (text != null) partsToBlocks(object(m) && m.role ? m.role : 'assistant', text, out)
    else out.push(block('assistant', 'meta', title))
    for (let k = first; k < out.length; k += 1) out[k].eventIndex = rowIndex
  }
  return out
}

// JSONL 文本 → 行对象数组（跳过解析失败的行，返回坏行数）。
export function parseJsonl (text) {
  const rows = []
  let bad = 0
  for (const line of String(text || '').split(/\r?\n/)) {
    if (!line.trim()) continue
    try { rows.push(JSON.parse(line)) } catch { bad += 1 }
  }
  return { rows, bad }
}

// ── 二期：工具调用配对、分段差异、完整性检查、子助手树 ──────────────────────
// 全部是 viewer 对应函数的纯数据版（compareSegments / inspectTrace / assistantTree
// / showCalls），DOM 拼装交给 Vue 组件。

export function segmentReason (s) {
  const change = s?.window_break || {}
  if (change.role === 'system' && change.difference === 'text') return '系统提示词变化'
  if (change.role === 'user' && change.next_message_index > change.message_index) return '系统提醒变化'
  return s?.boundary_source === 'initial' ? '会话起点'
    : s?.boundary_source === 'native_boundary' ? '原生压缩'
      : change.reason === 'assistant_beyond_prefix' ? '历史中增加助手回复'
        : change.difference === 'reasoning' ? '思考内容变化'
          : change.reason === 'tools_changed' ? '工具定义变化'
            : change.difference === 'tool_calls' ? '工具调用变化'
              : change.difference === 'image' ? '图片变化'
                : change.role === 'tool' ? '工具结果变化' : '历史变化'
}

// 把 toolResult 块挂到同 id 的 toolCall 块下（同 viewer 的 showCalls）。
// 返回新数组；调用块带 children；没有对应调用的结果留在原位。
export function attachToolResults (blocks) {
  const list = array(blocks)
  const out = []
  const owners = new Map()       // id → 输出里的调用块（只有一个时才配对）
  const counts = new Map()
  for (const b of list) {
    if (b.part_type === 'toolCall' && b.id) counts.set(b.id, (counts.get(b.id) || 0) + 1)
  }
  for (const b of list) {
    if (b.part_type === 'toolResult' && b.id && counts.get(b.id) === 1 && owners.has(b.id)) {
      owners.get(b.id).children.push(b)
      continue
    }
    if (b.part_type === 'toolCall') {
      const copy = { ...b, children: [] }
      if (b.id && counts.get(b.id) === 1) owners.set(b.id, copy)
      out.push(copy)
    } else out.push(b)
  }
  return out
}

// 相邻两段 SFT 的差异（viewer compareSegments 的纯数据版）。
// a/b 是两段 { messages, tools, target_start_index }；meta 是后一段的 segment meta。
// 返回 { ok, summary, native, diffs:[{label, before, after, beforeText, afterText}] , note }
export function segmentDiffs (meta, a, b) {
  const change = meta?.window_break || {}
  if (![a, b].every(x => Number.isInteger(x?.target_start_index)
    && x.messages?.[x.target_start_index]?.role === 'assistant')) {
    return { ok: false, note: '相邻分段缺失或训练起点无效，无法定位历史。' }
  }
  const history = b.messages.slice(0, b.target_start_index)
  const summary = `R${meta?.index ?? ''} 共 ${a.messages.length} 条消息；带入 ${history.length} 条历史，`
    + `新增 ${b.messages.slice(history.length).filter(m => m.role === 'assistant').length} 条助手回复。`
  if (meta?.boundary_source === 'native_boundary') {
    const ids = new Set(a.messages.filter(m => m.role === 'tool').map(resultId).filter(Boolean))
    const kept = new Set(history.filter(m => m.role === 'tool' && ids.has(resultId(m))).map(resultId)).size
    return {
      ok: true, native: true, summary,
      note: '框架记录了压缩事件，压缩后历史可能重排，不能逐条对应。'
        + (ids.size ? `上一段 ${ids.size} 个工具结果中，有 ${kept} 个调用 ID 在新历史中再次出现。` : ''),
      boundaryEventId: meta?.boundary_event_id || '',
      diffs: [],
    }
  }
  const at = change.message_index
  const old = a.messages[at]
  const next = history[at]
  const diffs = []
  if (change.reason === 'tools_changed') diffs.push(['工具定义', a.tools, b.tools])
  else if (change.reason === 'assistant_beyond_prefix') diffs.push(['新增历史回复', undefined, next])
  else if (change.difference === 'reasoning') diffs.push(['思考内容', old?.reasoning_content, next?.reasoning_content])
  else if (change.difference === 'text' && change.role !== 'tool') diffs.push(['正文', old?.content, next?.content])
  else if (change.difference === 'tool_calls') {
    const before = array(old?.tool_calls)
    const after = array(next?.tool_calls)
    before.forEach((call, j) => {
      const other = after[j]
      if (!other || toolNameOf(call) !== toolNameOf(other)) return
      let x = toolOf(call).arguments
      let y = toolOf(other).arguments
      try { x = JSON.parse(x); y = JSON.parse(y) } catch { return }
      if (object(x) && object(y)) {
        for (const key of new Set([...Object.keys(x), ...Object.keys(y)])) {
          if (pretty(x[key]) !== pretty(y[key])) diffs.push([`${toolNameOf(call)} · ${key}`, x[key], y[key]])
        }
      }
    })
    if (!diffs.length) diffs.push(['工具调用', before, after])
  } else if (change.role === 'tool' && resultId(old || {})) {
    for (const m of a.messages.slice(at)) {
      if (m.role !== 'tool' || !resultId(m)) continue
      const n = history.find(v => v.role === 'tool' && resultId(v) === resultId(m))
      if (n && pretty(m.content) !== pretty(n.content)) diffs.push([resultId(m), m.content, n.content])
    }
  }
  if (!diffs.length) diffs.push(['消息', old, next])
  return {
    ok: true, native: false, summary, diffs: diffs.map(([label, x, y]) => ({
      label, before: x ?? null, after: y ?? null,
      beforeText: x === undefined ? '' : pretty(x),
      afterText: y === undefined ? '' : pretty(y),
    })),
  }
}

function toolOf (c) { return c?.function || c?.custom || c || {} }
function toolNameOf (c) { return toolOf(c).name || c?.toolName || '工具调用' }

// 完整性检查（viewer inspectTrace 的 checks 部分）。
// input: { steps, events, panguml, roller, parts, segmentCount, sftTotal }
export function checkSession ({ steps = [], events = [], panguml = null, roller = null } = {}) {
  const out = []
  const check = (title, text, state = 'note') => out.push({ title, text, state })
  check('只核对已导入的会话', '评分反映任务完成度，不能证明轨迹完整。', 'note')
  if (roller?.readError || panguml?.readError) check('文件读取', roller?.readError || panguml?.readError, 'error')
  const openclaw = ['openclaw', 'openclaw-tui'].includes(roller?.harness || panguml?.harness)
  const last = openclaw ? array(events).filter(e => e?.message?.role === 'assistant').at(-1)?.message : null
  if (last?.errorMessage && ['error', 'aborted'].includes(last.stopReason)) {
    check('原始轨迹结束原因', last.stopReason === 'error' ? '执行错误' : '执行中止', 'error')
  }
  if (!array(steps).length) {
    check('ACTF', roller?.available?.some(a => a.name === 'trace_actf.json') ? '没有步骤' : '未导入')
  } else {
    const ordered = steps.every((s, i) => s.step_id === i + 1)
    check('ACTF', `${steps.length} 步${ordered ? '' : ' · 请核对步骤编号'}`, ordered ? 'ok' : 'note')
    const cut = steps.filter(s => ['length', 'max_tokens'].includes(s.metric?.stop_reason))
    if (cut.length) check('回复达到长度上限', `第 ${cut.map(s => s.step_id).join('、')} 步`)
    const failed = steps.filter(s => ['error', 'aborted'].includes(s.metric?.stop_reason))
    if (failed.length) check('回复出错或中止', `第 ${failed.map(s => s.step_id).join('、')} 步`, 'error')
    const sent = steps.flatMap(s => array(s.assistant_content?.tool_calls).map(c => c.id))
    const returned = steps.flatMap(s => array(s.observation).map(resultId))
    const sentIds = new Set(sent)
    const resultIds = new Set(returned)
    const missing = sent.filter(id => !id || !resultIds.has(id)).length
    const extra = returned.filter(id => !id || !sentIds.has(id)).length
    const repeated = sent.length - sentIds.size + returned.length - resultIds.size
    if (missing || extra || repeated) {
      check('调用 ID', `未匹配 ${missing} · 多余返回 ${extra} · 重复 ${repeated}`, 'error')
    } else check('工具调用与返回', sent.length ? `${sent.length} / ${sent.length} 匹配` : '无工具调用', 'ok')
  }
  const windows = panguml?.pg || []
  if (windows.length) {
    const total = windows[0]?.total
    const complete = total === windows.length && windows.every((w, i) => w.index === i + 1 && w.total === total)
    check('PanguML 窗口', `${windows.length} / ${total ?? '未知'}${complete ? ' 连续' : ' · 请核对编号'}`,
      complete ? 'ok' : 'note')
    const truncated = windows.filter(w => w.track === 'truncated').length
    if (truncated) check('PanguML 截断分类', `${truncated} 个窗口`)
    const paired = windows.filter(w => w.track !== 'truncated' && w.track !== 'rules')
    const pairs = paired.filter(w => w.entries.some(e => e.item.evaluated)
      && w.entries.some(e => !e.item.evaluated)).length
    if (paired.length) check('原版与评价版配对', `${pairs} / ${paired.length}`, pairs === paired.length ? 'ok' : 'note')
  } else if (panguml) check('PanguML', '没有匹配的窗口')
  if (panguml?.pgStats?.summary?.conversion_errors) {
    check('目录转换错误', String(panguml.pgStats.summary.conversion_errors), 'error')
  }
  const scores = new Set([roller?.score, ...windows.map(w => w.score)].filter(Number.isFinite))
  check('有效评分', !scores.size ? '未提供' : scores.size > 1 ? `不一致 · ${[...scores].join(' / ')}`
    : `${[...scores][0]}${Number.isFinite(roller?.score) && windows.some(w => Number.isFinite(w.score))
      ? ' · 两种格式一致' : ' · 单一来源'}`,
  scores.size > 1 ? 'error' : scores.size ? 'ok' : 'note')
  return out
}

// 子助手委派（viewer assistantTree 的简化版）：从 ACTF steps 或消息里找委派调用，
// 返回 [{ label, tool, status, role, id, args, result }]。
const SPAWN_RE = /^(Agent|Task|spawn_agent|sessions_spawn|delegate_task|run_subagent)$/i
export function subagentDelegations ({ steps = [], messages = [], observations = [] } = {}) {
  const results = array(observations).filter(object)
  if (!results.length) {
    for (const s of array(steps)) results.push(...array(s.observation).filter(object))
  }
  const out = []
  const list = array(steps).length ? steps : array(messages)
  for (const [i, s] of list.entries()) {
    const calls = array(steps).length ? s.assistant_content?.tool_calls : s.tool_calls
    for (const c of array(calls).filter(object)) {
      const name = toolNameOf(c).split('.').at(-1)
      if (!SPAWN_RE.test(name)) continue
      const id = c.id ?? c.call_id
      const result = id ? results.find(m => resultId(m) === id) : null
      let response = null
      const text = Array.isArray(result?.content) ? result.content[0]?.text : result?.content
      if (typeof text === 'string' && text.trimStart().startsWith('{')) {
        try { response = JSON.parse(text) } catch { /* 原文仍可看 */ }
      }
      const childId = response?.agentId || response?.agent_id || response?.childSessionKey || response?.delegation_id
      out.push({
        index: i,
        label: steps.length ? `第 ${s.step_id ?? i + 1} 步` : `消息 ${i + 1}`,
        tool: toolNameOf(c),
        id: id || null,
        childId: childId || null,
        status: result ? (result.isError === true || result.is_error === true ? '工具报错' : '有工具返回') : '未找到返回',
        args: toolOf(c).arguments ?? toolOf(c).input ?? null,
        result: result?.content ?? null,
      })
    }
  }
  return out
}
