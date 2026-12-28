"""前端 PanguML/Roller 交付物解析（frontend/src/utils/panguml.js）的测试。

与 test_trajectory_js.py 同一套写法：本仓前端零测试设施，panguml.js 是纯 ESM、
不 import Vue，用 node 直接跑；用例由本文件内联的脚本构造，不依赖 OBS 上的真实交付物。

覆盖两条容易被改坏的口径：
1. 窗口按 unique_info.uuid 跨分类合并（原版 + 评价版同一窗口），坏行不丢后面的窗口；
2. 路径判定 —— converted*.jsonl 与普通 jsonl 同扩展名，只能靠 logs/panguml 识别，
   且 rules/<name>/ 必须并回同一根目录。
另外锁住块结构：与 TrajBlocks 期望的字段集一致（缺字段显式 null）。
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

PLATFORM_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PANGU_JS = os.path.join(PLATFORM_DIR, "frontend", "src", "utils", "panguml.js")
HAVE_NODE = shutil.which("node") is not None and os.path.isfile(PANGU_JS)
SKIP_REASON = "需要 node 与 frontend/src/utils/panguml.js"

SCRIPT = r"""
import * as P from %s

const session = (task, sid, uuid, idx, total, extra = {}) => JSON.stringify({
  meta_info: { task_id: task, session_id: sid, context_window: idx, context_windows: total,
    teacher: 'teacher-m', harness: 'codex',
    unique_info: { uuid, ...extra } },
  messages: [
    { role: 'system', content: 'sys' },
    { role: 'user', content: [{ type: 'text', text: 'q' }] },
    { role: 'assistant', content: 'a', tool_calls: [{ function: { name: 'bash', arguments: '{"cmd":"ls"}' } }] },
    { role: 'tool', tool_call_id: 'c1', content: 'out' },
  ],
})

const plain = session('t1', 's1', 'u1', 0, 2)
const folded = session('t1', 's1', 'u2', 1, 2)
const evalCopy = session('t1', 's1', 'u1', 0, 2, { eval_result: { level: 'l0', eval_rubrics_list: [{ completion: 0.75, reason: 'ok' }] } })
// 第二个会话，只出现在评价版里，验证按 task_id+session_id 分会话
const other = session('t1', 's2', 'u9', 0, 1)

const files = [
  { path: 'logs/panguml/converted.jsonl', text: [plain, '', 'not json', folded].join('\n') },
  { path: 'logs/panguml/converted_with_eval.jsonl', text: evalCopy },
  { path: 'logs/panguml/rules/mine/converted_fold.jsonl', text: '' },
  { path: 'logs/panguml/filter_stats.json', text: JSON.stringify({ main: 1, fold: 1 }) },
  { path: 'logs/panguml/converted_l1.jsonl', text: other },
]
const parsed = P.parsePanguSession('logs/panguml/', files)

const actf = JSON.stringify({
  started_at: '2026-12-01T00:00:00Z', finished_at: '2026-12-01T00:00:10Z',
  steps: [
    { step_id: 1, user_content: 'do it', assistant_content: {
      reasoning_content: { thought: 'hmm' }, content: 'done',
      tool_calls: [{ function: { name: 'bash', arguments: '{"a":1}' } }] },
      observation: [{ content: 'res' }], metric: { prompt_tokens_len: 10, completion_tokens_len: 5 } },
    { step_id: 2, user_content: 'again', assistant_content: 'text answer',
      metric: { prompt_tokens_len: 3, completion_tokens_len: 2 } },
  ],
})
const rollerFiles = [
  { path: 'logs/roller/info.json', text: JSON.stringify({ task_id: 'tk', model: 'm1', harness: 'hermes' }) },
  { path: 'logs/roller/trace_actf.json', text: actf },
  { path: 'logs/roller/evaluator_use.log', text: [
    JSON.stringify({ turn: 1, agent_name: 'main', query: 'q', evaluation: { completion: 0.5 } }),
    JSON.stringify({ turn: 2, agent_name: 'main', query: 'q', error: 'boom' }),
  ].join('\n') },
  { path: 'logs/roller/sft.jsonl', text: '{"x":1}\n' },
  { path: 'logs/roller/subagents.jsonl', text: '' },
]
const roller = P.parseRollerSession('logs/roller/', rollerFiles)

const entries = [
  'logs/panguml/converted.jsonl', 'logs/panguml/rules/x/converted_fold.jsonl',
  'logs/panguml/sft_segments/1.json', 'logs/panguml/trace.jsonl',
  'logs/proxy/traj/data/2026120101.jsonl',
  'logs/roller/trace_actf.json', 'logs/roller/info.json',
  'logs/run.log', 'workspace/a.json',
].map(rel => ({ rel, name: rel.split('/').at(-1), size: 1 }))

process.stdout.write(JSON.stringify({
  // ── 会话/窗口 ──
  sessionCount: parsed.sessions.length,
  windows: parsed.sessions[0].pg.map(w => [w.index, w.total, w.track, w.score ?? null, w.entries.length]),
  readError: parsed.sessions[0].readError,
  stats: parsed.stats,
  score: parsed.sessions[0].score,
  model: parsed.sessions[0].model,
  secondWindowIndex: parsed.sessions[1].pg.map(w => w.index),
  // ── 路径判定 ──
  roots: {
    main: P.pangumlRootOf('logs/panguml/converted.jsonl'),
    rules: P.pangumlRootOf('logs/panguml/rules/x/converted_fold.jsonl'),
    nested: P.pangumlRootOf('run/v3-abc/logs/panguml/converted_l1.jsonl'),
    segment: P.pangumlRootOf('logs/panguml/sft_segments/1.json'),
    plainJsonl: P.pangumlRootOf('logs/proxy/traj/data/2026.jsonl'),
    roller: P.sessionRootOf('logs/roller/trace_actf.json'),
    rollerChild: P.sessionRootOf('logs/roller/samples/a/b/info.json'),
    legacyLogs: P.sessionRootOf('logs/info.json'),
    notTraj: P.sessionRootOf('logs/run.log'),
  },
  grouped: {
    panguml: P.groupDeliverySessions(entries).panguml.map(g => [g.root, g.files.length]),
    sessions: P.groupDeliverySessions(entries).sessions.map(g => [g.root, g.files.length]),
  },
  core: ['converted.jsonl', 'converted_fold_with_eval.jsonl', 'filter_stats.json',
    'info.json', 'evaluator_use.log', 'trace_actf.json',
    'sft.jsonl', 'trace.jsonl', 'trace_sft.json', 'subagents.jsonl']
    .map(n => [n, P.isCoreFile(n)]),
  // ── Roller 摘要 ──
  roller: {
    task: roller.task, model: roller.model, harness: roller.harness,
    steps: roller.metrics.steps, tokens: roller.metrics.tokens, duration: roller.metrics.duration,
    calls: roller.metrics.calls, thoughts: roller.metrics.thoughts,
    available: roller.available.map(a => a.name),
    score: roller.score, scoreSource: roller.scoreSource, readError: roller.readError,
  },
  // ── 块结构 ──
  blocks: P.windowToBlocks(JSON.parse(plain)).map(b => [b.role, b.part_type, b.tool_name, b.args]),
  blocksKeys: Object.keys(P.windowToBlocks(JSON.parse(plain))[0]).sort(),
  stepBlocks: P.stepsToBlocks(JSON.parse(actf)).map(b => [b.role, b.part_type, b.tool_name,
    b.content == null ? null : String(b.content).slice(0, 12)]),
  eventBlocks: P.eventsToBlocks([
    { event: 'message', message: { role: 'assistant', content: 'hi' } },
    { parent_session_id: 'p', session_id: 'c', record: { type: 'x', payload: { type: 'assistant', data: { message: { role: 'assistant', content: 'inner' } } } } },
    { evaluator_agent: 'main', turn: 2, evaluation: { completion: 0.5, reason: 'why' } },
  ]).map(b => [b.role, b.part_type, String(b.content).slice(0, 20)]),
  imageBlock: P.windowToBlocks({ messages: [{ role: 'user', content: [
    { type: 'image_url', image_url: { url: 'data:image/png;base64,AAA' } },
  ] }] }).map(b => [b.part_type, b.content]),
  // 后端压缩后的定位标记（同网关做法）原样保留给图片按需加载
  imageMarker: P.windowToBlocks({ messages: [{ role: 'user', content: [
    { type: 'image_url', image_url: { __pangu_image__: { row: 0, msg: 0, block: 0, mime: 'image/png' } } },
  ] }] }).map(b => [b.part_type, b.content?.__pangu_image__?.mime || null]),
  isPangu: [
    P.isPanguJsonl('logs/panguml/converted_fold_with_eval.jsonl'),
    P.isPanguJsonl('logs/panguml/rules/x/converted_l1.jsonl'),
    P.isPanguJsonl('logs/panguml/filter_stats.json'),
    P.isPanguJsonl('logs/roller/trace_actf.json'),
  ],
  // 与 viewer 同口径：只有「[ 开头且含 image」的字符串才当序列化块还原
  revived: P.windowToBlocks({ messages: [{ role: 'user', content: JSON.stringify([
    { type: 'text', text: 'revived' },
    { type: 'image_url', image_url: { url: 'data:image/png;base64,BB' } },
  ]) }] }).map(b => [b.part_type, b.content]),
  jsonl: P.parseJsonl('{"a":1}\nbad\n\n{"b":2}'),
  // ── 二期分析 ──
  paired: P.attachToolResults(P.windowToBlocks({ messages: [
    { role: 'assistant', content: '', tool_calls: [{ id: 'c1', function: { name: 'bash', arguments: '{}' } }] },
    { role: 'tool', tool_call_id: 'c1', content: 'out' },
    { role: 'assistant', content: '', tool_calls: [{ id: 'c2', function: { name: 'bash', arguments: '{}' } }] },
  ] })).map(b => [b.part_type, b.id, (b.children || []).length]),
  segDiff: P.segmentDiffs(
    { index: 2, boundary_source: 'observed_context_change',
      window_break: { reason: 'message_differs', message_index: 1, role: 'assistant', difference: 'text' } },
    { target_start_index: 1, tools: [], messages: [
      { role: 'user', content: 'q' }, { role: 'assistant', content: 'old' }] },
    { target_start_index: 2, tools: [], messages: [
      { role: 'user', content: 'q' }, { role: 'assistant', content: 'new' },
      { role: 'assistant', content: 'reply' }] },
  ),
  segNative: P.segmentDiffs({ index: 2, boundary_source: 'native_boundary', boundary_event_id: 'ev1' },
    { target_start_index: 1, messages: [{ role: 'user', content: 'q' }, { role: 'assistant', content: 'a' }] },
    { target_start_index: 2, messages: [{ role: 'user', content: 'q' }, { role: 'assistant', content: 'a' },
      { role: 'assistant', content: 'b' }] }),
  checks: P.checkSession({
    steps: [{ step_id: 1, assistant_content: { tool_calls: [{ id: 'c1' }] }, observation: [{ tool_call_id: 'c1' }] }],
    events: [], panguml: { pg: [
      { index: 1, total: 2, track: 'main', entries: [{ item: { evaluated: false } }, { item: { evaluated: true } }], score: 0.5 },
      { index: 2, total: 2, track: 'main',
        entries: [{ item: { evaluated: false } }, { item: { evaluated: true } }] },
    ], pgStats: { summary: { conversion_errors: 0 } }, readError: '' },
    roller: { score: 0.5, harness: 'openclaw' },
  }).map(c => [c.title, c.state]),
  delegations: P.subagentDelegations({ steps: [{ step_id: 1, assistant_content: { tool_calls: [
    { id: 'd1', function: { name: 'spawn_agent', arguments: '{"task":"x"}' } }] },
    observation: [{ tool_call_id: 'd1', content: '{"agent_id":"sub-9"}' }] }] }),
})) %s
""" % (json.dumps(PANGU_JS), "")


def run_js():
    payload = SCRIPT
    with tempfile.TemporaryDirectory() as d:
        mjs = os.path.join(d, "run.mjs")
        with open(mjs, "w", encoding="utf-8") as f:
            f.write(payload)
        out = subprocess.run([shutil.which("node"), mjs],
                             capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise AssertionError("node failed: %s" % out.stderr[:2000])
    return json.loads(out.stdout)


@unittest.skipUnless(HAVE_NODE, SKIP_REASON)
class PanguJsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = run_js()

    # ── 会话 / 窗口 ──
    def test_windows_merge_across_tracks_by_uuid(self):
        # 原版 + 评价版共享 uuid u1 → 同一窗口，评价版的 completion 落到窗口上；
        # fold 的 u2 与 l1 的 u9（另一个 session）各成一个窗口。
        r = self.r
        self.assertEqual(r["sessionCount"], 2)
        self.assertEqual(r["windows"], [
            [0, 2, "main", 0.75, 2],   # converted 与 converted_with_eval 各一行
            [1, 2, "main", None, 1],   # 与 u1 同文件，track 取文件本身的 main
        ])
        self.assertEqual(r["secondWindowIndex"], [0])
        self.assertEqual(r["score"], 0.75)
        self.assertEqual(r["model"], "teacher-m")
        self.assertEqual(r["stats"], {"main": 1, "fold": 1})

    def test_bad_line_keeps_following_windows(self):
        # 「not json」夹在两条窗口之间：记错误，但后面的 fold 窗口仍被解析
        self.assertIn("第 3 行", self.r["readError"])

    # ── 路径判定 ──
    def test_roots(self):
        self.assertEqual(self.r["roots"], {
            "main": "logs/panguml/",
            "rules": "logs/panguml/",
            "nested": "run/v3-abc/logs/panguml/",
            "segment": "logs/panguml/",
            "plainJsonl": None,
            "roller": "logs/roller/",
            "rollerChild": "logs/roller/",
            "legacyLogs": "logs/",
            "notTraj": None,
        })

    def test_group_delivery_sessions(self):
        # sft_segments/1.json 与 trace.jsonl 归到 panguml 根（同一份会话的材料），
        # 普通 jsonl 与未识别的日志不属于任何视图。
        self.assertEqual(self.r["grouped"]["panguml"], [["logs/panguml/", 4]])
        # logs/ 下的 run.log 不是会话文件；logs/roller 收 2 个（trace_actf + info）
        self.assertEqual(self.r["grouped"]["sessions"], [["logs/roller/", 2]])

    def test_core_file_split(self):
        core = dict((n, v) for n, v in self.r["core"])
        for name in ["converted.jsonl", "converted_fold_with_eval.jsonl",
                     "filter_stats.json", "info.json", "evaluator_use.log", "trace_actf.json"]:
            self.assertTrue(core[name], name)
        for name in ["sft.jsonl", "trace.jsonl", "trace_sft.json", "subagents.jsonl"]:
            self.assertFalse(core[name], name)

    # ── Roller 摘要 ──
    def test_roller_summary(self):
        r = self.r["roller"]
        self.assertEqual(r["task"], "tk")
        self.assertEqual(r["model"], "m1")
        self.assertEqual(r["harness"], "hermes")
        self.assertEqual(r["steps"], 2)
        self.assertEqual(r["tokens"], 20)       # 10+5 + 3+2
        self.assertEqual(r["duration"], 10)
        self.assertEqual(r["calls"], 1)
        self.assertEqual(r["thoughts"], 1)
        self.assertEqual(r["available"], ["trace_actf.json", "sft.jsonl", "subagents.jsonl"])
        # 两轮评审的 (run_id, agent, query) 一致 → 取最后一个有效评分，忽略失败轮
        self.assertEqual(r["score"], 0.5)
        self.assertIn("第 1 轮", r["scoreSource"])

    # ── 块结构 ──
    def test_block_shape_matches_trajblocks(self):
        self.assertEqual(self.r["blocksKeys"],
                         ["args", "content", "exitCode", "id", "isError", "part_type",
                          "role", "step", "tool_name"])
        self.assertEqual(self.r["blocks"], [
            ["system", "text", None, None],
            ["user", "text", None, None],
            ["assistant", "text", None, None],
            ["assistant", "toolCall", "bash", '{"cmd":"ls"}'],
            ["tool", "toolResult", None, None],
        ])

    def test_step_blocks(self):
        self.assertEqual(self.r["stepBlocks"], [
            ["user", "text", None, "do it"],
            ["assistant", "thinking", None, '{\n  "thought'],
            ["assistant", "text", None, "done"],
            ["assistant", "toolCall", "bash", None],
            ["tool", "toolResult", None, "res"],
            ["user", "text", None, "again"],
            ["assistant", "text", None, "text answer"],
        ])

    def test_event_blocks(self):
        self.assertEqual(self.r["eventBlocks"], [
            ["assistant", "text", "hi"],
            ["assistant", "text", "inner"],
            ["assistant", "text", "第 2 轮 · 0.5 / 1"],
            ["assistant", "thinking", "why"],
        ])

    def test_image_and_revived_parts(self):
        self.assertEqual(self.r["imageBlock"], [["image", "data:image/png;base64,AAA"]])
        self.assertEqual(self.r["revived"],
                         [["text", "revived"], ["image", "data:image/png;base64,BB"]])

    def test_tool_results_attach_to_calls(self):
        # c1 的结果挂到调用下；c2 没有结果，children 为空
        self.assertEqual(self.r["paired"], [
            ["toolCall", "c1", 1], ["toolCall", "c2", 0],
        ])

    def test_segment_diffs(self):
        d = self.r["segDiff"]
        self.assertTrue(d["ok"])
        self.assertIn("R2", d["summary"])
        self.assertEqual(d["diffs"][0]["label"], "正文")
        self.assertEqual(d["diffs"][0]["beforeText"], "old")
        self.assertEqual(d["diffs"][0]["afterText"], "new")
        self.assertEqual(self.r["segNative"]["native"], True)
        self.assertEqual(self.r["segNative"]["boundaryEventId"], "ev1")

    def test_checks(self):
        titles = dict(self.r["checks"])
        self.assertEqual(titles["工具调用与返回"], "ok")
        self.assertEqual(titles["ACTF"], "ok")
        self.assertEqual(titles["PanguML 窗口"], "ok")
        self.assertEqual(titles["原版与评价版配对"], "ok")
        self.assertEqual(titles["有效评分"], "ok")

    def test_delegations(self):
        self.assertEqual(self.r["delegations"][0]["tool"], "spawn_agent")
        self.assertEqual(self.r["delegations"][0]["childId"], "sub-9")
        self.assertEqual(self.r["delegations"][0]["status"], "有工具返回")

    def test_parse_jsonl(self):
        self.assertEqual(self.r["jsonl"]["bad"], 1)
        self.assertEqual(len(self.r["jsonl"]["rows"]), 2)


if __name__ == "__main__":
    unittest.main()
