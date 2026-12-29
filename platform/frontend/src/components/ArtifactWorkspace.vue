<template>
  <div class="artifact-workspace">
    <!-- ========== 第一栏：任务列表 ========== -->
    <aside class="aw-pane aw-tasks" :class="{ 'is-collapsed': tasksCollapsed }">
      <div class="aw-pane-head">
        <div class="aw-pane-title">
          <!-- 折叠后整栏收成竖条：标题竖排、点击展开，把宽度让给预览区 -->
          <el-tooltip :content="tasksCollapsed ? '展开任务列表' : '折叠任务列表'" placement="right">
            <span class="aw-collapse-btn" @click="tasksCollapsed = !tasksCollapsed">
              <el-icon><component :is="tasksCollapsed ? ArrowRight : ArrowLeft" /></el-icon>
            </span>
          </el-tooltip>
          <template v-if="!tasksCollapsed">
            任务列表 <span class="aw-count">{{ filteredTasks.length }}</span>
            <el-button size="small" text :loading="loadingTasks" @click="loadTasks">
              <el-icon><Refresh /></el-icon>
            </el-button>
          </template>
          <span v-else class="aw-vtitle">任务列表 <span class="aw-count">{{ filteredTasks.length }}</span></span>
        </div>
        <el-input v-if="!tasksCollapsed" v-model="taskKeyword" size="small" clearable
          placeholder="⌕ 搜索任务名称 / ID" />
      </div>
      <div v-show="!tasksCollapsed" class="aw-pane-body">
        <div v-if="!tasks.length && !loadingTasks" class="aw-notice-sm">
          暂无可浏览的任务。实例还没产出交付物，或 complete.jsonl 尚未生成。
        </div>
        <div v-for="t in filteredTasks" :key="t.traj_name" class="aw-task"
          :class="{ active: t.traj_name === task, 'is-incomplete': !t.complete }"
          @click="openTask(t)">
          <!-- 整条任务行就是入口：已下载 → 直接打开文件树；未下载 → 立刻排进实时下载队列。
               未完成的行只列出、不接受点击：沙箱里还没产出，OBS 上也就没有可下的东西。
               保留它们是为了让用户看到整体进度，而不是对着空列表猜发生了什么。 -->
          <div class="aw-task-name" :title="t.downloaded ? taskDetailHint(t) : downloadHint(t)">
            <el-icon class="aw-task-icon"><Box /></el-icon>
            <span class="aw-ellipsis">{{ t.traj_name }}</span>
            <span v-if="!t.complete" class="aw-task-state incomplete">未完成</span>
            <span v-else-if="t.downloaded" class="aw-task-ok">✓</span>
            <span v-else class="aw-task-state" :class="t.status">{{ statusLabel(t) }}</span>
          </div>
        </div>
      </div>
      <div v-show="!tasksCollapsed" class="aw-pane-foot">
        <span v-if="tasks.length">
          已下载 {{ downloadedCount }} / 已完成 {{ completeCount }} / 共 {{ tasks.length }}
        </span>
        <span v-else-if="!loadingTasks">无任务</span>
        <span v-else>加载中…</span>
      </div>
    </aside>

    <!-- ========== 第二栏：文件导航 ========== -->
    <section class="aw-pane aw-files" :class="{ 'is-collapsed': filesCollapsed }">
      <div class="aw-pane-head">
        <div class="aw-pane-title">
          <el-tooltip :content="filesCollapsed ? '展开文件导航' : '折叠文件导航'" placement="right">
            <span class="aw-collapse-btn" @click="filesCollapsed = !filesCollapsed">
              <el-icon><component :is="filesCollapsed ? ArrowRight : ArrowLeft" /></el-icon>
            </span>
          </el-tooltip>
          <template v-if="!filesCollapsed">
            文件导航
            <el-button size="small" text :loading="loadingTree" @click="loadTree">
              <el-icon><Refresh /></el-icon>
            </el-button>
          </template>
          <span v-else class="aw-vtitle">文件导航</span>
        </div>
        <template v-if="!filesCollapsed">
        <div class="aw-crumb" :title="task">{{ task || '未选择任务' }}</div>
        <el-input v-model="keyword" size="small" clearable placeholder="⌕ 搜索文件名、扩展名">
          <template #prefix><el-icon><Search /></el-icon></template>
        </el-input>
        <div class="aw-filters">
          <button v-for="m in VIEW_MODES" :key="m.id" class="aw-filter"
            :class="{ active: viewMode === m.id }" @click="viewMode = m.id">{{ m.label }}</button>
        </div>
        <div v-if="viewMode === 'group'" class="aw-filters aw-filters-sub">
          <button v-for="g in filterChips" :key="g.id" class="aw-filter"
            :class="{ active: groupFilter === g.id }" @click="groupFilter = g.id">
            {{ g.label }}<span v-if="g.count != null" class="aw-chip-count">{{ g.count }}</span>
          </button>
        </div>
        </template>
      </div>

      <div v-show="!filesCollapsed" class="aw-pane-body" v-loading="loadingTree">
        <div v-if="treeError" class="aw-notice-sm">{{ treeError }}</div>
        <div v-else-if="treeTruncated" class="aw-notice-sm">
          文件过多，列表已截断，仅显示部分交付物。请用「下载」获取完整内容。
        </div>

        <!-- 目录视图：本地树，默认展开前两层 -->
        <el-tree
          v-else-if="viewMode === 'tree' && treeData.length"
          :key="treeKey"
          :data="treeData"
          :props="treeProps"
          node-key="path"
          highlight-current
          :default-expanded-keys="defaultExpanded"
          @node-click="onNodeClick"
        >
          <template #default="{ data }">
            <span class="aw-node">
              <el-icon v-if="data.is_dir" class="aw-ico-dir"><Folder /></el-icon>
              <el-icon v-else class="aw-ico-file"><Document /></el-icon>
              <span class="aw-node-name">{{ data.label }}</span>
              <span v-if="!data.is_dir && data.size === 0" class="aw-empty-tag"
                title="OBS 上是 0 字节文件">空</span>
              <span v-if="!data.is_dir && data.size != null" class="aw-node-size">{{ fmtSize(data.size) }}</span>
            </span>
          </template>
        </el-tree>

        <!-- 分组视图：按扩展名分组 -->
        <template v-else-if="viewMode === 'group' && grouped.length">
          <div v-for="g in visibleGroups" :key="g.id" class="aw-group">
            <div class="aw-folder" @click="toggleGroup(g.id)">
              <span class="aw-chev">{{ collapsed.has(g.id) ? '▸' : '▾' }}</span>
              <span>{{ g.label }}</span>
              <span class="aw-folder-count">{{ g.items.length }}</span>
            </div>
            <template v-if="!collapsed.has(g.id)">
              <div v-for="f in g.items" :key="f.rel" class="aw-file"
                :class="{ active: selected && selected.rel === f.rel, empty: f.size === 0 }"
                @click="onNodeClick(f)">
                <span class="aw-file-icon" :class="g.id">{{ iconOf(f.name, f.rel) }}</span>
                <span class="aw-file-body">
                  <span class="aw-file-name">{{ g.id === 'gateway' ? gwLabelOf(f.rel) : f.name }}</span>
                  <span class="aw-file-meta">{{ f.rel }} · {{ fmtSize(f.size) }}</span>
                </span>
                <span v-if="f.size === 0" class="aw-empty-tag" title="0 字节文件">空</span>
              </div>
            </template>
          </div>
        </template>

        <!-- PanguML 视图：按目录 → 会话列出训练窗口文件。
             converted*.jsonl 与普通 jsonl 同扩展名，只按路径识别（logs/panguml），
             解析出的会话在点开时才整体计算（见 openDeliverySession）。 -->
        <template v-else-if="viewMode === 'panguml' && pangumlGroups.length">
          <div v-for="g in pangumlGroups" :key="g.root" class="aw-file"
            :class="{ active: isSelectedSession('panguml', g) }"
            @click="openDeliverySession('panguml', g)">
            <span class="aw-file-icon panguml">PM</span>
            <span class="aw-file-body">
              <span class="aw-file-name">{{ g.root }}</span>
              <span class="aw-file-meta">
                {{ g.windows }} 个窗口 · {{ g.files.length }} 个文件 · {{ fmtSize(g.total) }}
              </span>
            </span>
          </div>
        </template>

        <!-- 会话视图：Roller / 旧交付物的 logs 目录，一个目录一份轨迹 -->
        <template v-else-if="viewMode === 'sessions' && sessionGroups.length">
          <div v-for="g in sessionGroups" :key="g.root" class="aw-file"
            :class="{ active: isSelectedSession('sessions', g) }"
            @click="openDeliverySession('sessions', g)">
            <span class="aw-file-icon traj">💬</span>
            <span class="aw-file-body">
              <span class="aw-file-name">{{ g.root }}</span>
              <span class="aw-file-meta">
                {{ g.traj.length ? g.traj.join('、') : '仅元数据' }} · {{ fmtSize(g.total) }}
              </span>
            </span>
          </div>
        </template>

        <!-- 本地网关视图：logs_proxy 请求总览/时段请求/日志/用量汇总，与「会话」并列 -->
        <template v-else-if="viewMode === 'gateway' && gatewayEntries.length">
          <div v-for="f in gatewayEntries" :key="f.rel" class="aw-file"
            :class="{ active: selected && selected.rel === f.rel, empty: f.size === 0 }"
            @click="onNodeClick(f)">
            <span class="aw-file-icon gateway">GW</span>
            <span class="aw-file-body">
              <span class="aw-file-name">{{ gwLabelOf(f.rel) }}</span>
              <span class="aw-file-meta">{{ f.rel }} · {{ fmtSize(f.size) }}</span>
            </span>
            <span v-if="f.size === 0" class="aw-empty-tag" title="0 字节文件">空</span>
          </div>
        </template>

        <div v-else-if="!loadingTree && task && (viewMode === 'panguml' || viewMode === 'sessions')"
          class="aw-notice-sm">
          {{ sessionLoading ? '正在解析会话…' : sessionError || (viewMode === 'panguml'
            ? '该任务没有 PanguML 训练窗口文件（logs/panguml）' : '该任务没有 Roller / 旧格式会话目录') }}
        </div>

        <div v-else-if="!loadingTree && task && viewMode === 'gateway'" class="aw-notice-sm">
          {{ keyword ? '没有匹配的文件' : '该任务没有本地网关（logs_proxy）交付物' }}
        </div>

        <div v-else-if="!loadingTree && task" class="aw-notice-sm">
          {{ keyword ? '没有匹配的文件' : '该任务没有文件' }}
        </div>
      </div>

      <!-- 分段 / 窗口导航：原先在轨迹区工具条里的 R/P 对照条移到左侧栏，
           选中会话后按 R 段、P 窗分别平铺，点击切换。 -->
      <div v-if="!filesCollapsed && sessionTimeline && sessionTimeline.items.length"
        class="aw-seg-panel">
        <div class="aw-seg-head">
          <span :title="sessionTimeline.headline">{{ sessionTimeline.headline }}</span>
          <button v-if="sessionTimeline.canDiff" class="aw-seg-link"
            @click="onTraceOpenTab('diff')">分段差异 ↗</button>
        </div>
        <div v-if="segLayout.full.length" class="aw-seg-full">
          <button v-for="it in segLayout.full" :key="it.key" class="aw-seg-item full"
            :class="[it.cls, { on: it.active }]" :disabled="it.disabled" :title="it.title"
            @click="onSegClick(it)">{{ it.label }}</button>
        </div>
        <!-- R（会话分段）在左列，P（PanguML 窗口）在右列；
             P 窗口按它覆盖的 R 段数跨行，左右对照即可看出大致重叠范围。 -->
        <div v-if="segLayout.roller.length || segLayout.pg.length"
          class="aw-seg-cols" :class="{ single: segLayout.cols === 1 }">
          <button v-for="r in segLayout.roller" :key="r.it.key" class="aw-seg-item"
            :class="[r.it.cls, { on: r.it.active, changed: r.it.changed, linked: r.it.linked }]"
            :style="{ gridColumn: 1, gridRow: r.row }"
            :disabled="r.it.disabled" :title="r.it.title"
            @click="onSegClick(r.it)">{{ r.it.label }}</button>
          <button v-for="p in segLayout.pg" :key="p.it.key" class="aw-seg-item"
            :class="[p.it.cls, { on: p.it.active, linked: p.it.linked, gap: p.it.gap }]"
            :style="{ gridColumn: segLayout.cols === 2 ? 2 : 1,
              gridRow: `${p.row} / span ${p.span}` }"
            :disabled="p.it.disabled" :title="p.it.title"
            @click="onSegClick(p.it)">{{ p.it.label }}</button>
        </div>
      </div>
    </section>

    <!-- ========== 第三栏：预览 ========== -->
    <main class="aw-pane aw-main">
      <!-- 会话视图（PanguML / Roller）：轨迹区复用 TrajBlocks，右侧执行详情可收起。
           与单文件预览互斥：selectedSession 非空时不走下面的文件预览分支。 -->
      <template v-if="selectedSession">
        <div class="aw-main-head">
          <div class="aw-title">
            <div class="aw-filename">{{ selectedSession.name }}</div>
            <div class="aw-path" :title="selectedSession.root">
              {{ task }}/{{ selectedSession.root }}
            </div>
          </div>
          <div class="aw-actions">
            <el-button size="small" @click="toggleInspector">
              {{ inspectorOpen ? '收起详情' : '详情栏' }}
            </el-button>
            <el-button size="small" @click="full = !full">{{ full ? '退出全屏' : '全屏' }}</el-button>
          </div>
        </div>
        <div class="aw-session" :class="{ 'is-full': full, 'no-inspector': !inspectorOpen }">
          <PanguTraceView class="aw-session-main" ref="traceRef"
            :session="selectedSession" :load-file="loadSessionFile"
            :instance-id="props.instanceId" :task="task"
            :loading="sessionLoading" :error="sessionError"
            :focus-window-id="focusWindowId"
            @window-change="onSessionWindowChange"
            @raw-change="onSessionRawChange"
            @open-tab="onTraceOpenTab"
            @open-format="onTraceOpenFormat"
            @open-peer-window="onOpenPeerWindow"
            @timeline-change="onSessionTimeline" />
          <PanguInspector v-if="inspectorOpen" ref="inspectorRef" class="aw-session-side"
            :session="selectedSession" :window="activeSessionWindow"
            :instance-id="props.instanceId" :task="task"
            :raw-text="currentSessionRaw" :loading="sessionLoading"
            :load-file="loadSessionFile" :active-file-path="activeSessionPath"
            @close="inspectorOpen = false" @open-file="onInspectorOpenFile" />
        </div>
      </template>

      <template v-else-if="selected">
        <div class="aw-main-head">
          <div class="aw-title">
            <div class="aw-filename">{{ selected.name }}</div>
            <div class="aw-path" :title="selected.rel">{{ task }}/{{ selected.rel }}</div>
          </div>
          <div class="aw-actions">
            <el-button size="small" @click="copyPath">复制</el-button>
            <el-button size="small" type="primary" :loading="downloading" @click="download">下载</el-button>
            <el-button size="small" @click="full = !full">{{ full ? '退出全屏' : '全屏' }}</el-button>
          </div>
        </div>

        <el-tabs v-model="tab" class="aw-tabs">
          <el-tab-pane label="预览" name="preview" />
          <el-tab-pane label="原始内容" name="source" />
          <el-tab-pane label="属性" name="info" />
        </el-tabs>

        <div class="aw-body"
          :class="{ 'is-full': full, 'is-frame': isFrameBody, 'is-fill': isFillBody }"
          v-loading="previewLoading">
          <template v-if="tab === 'preview'">
            <!-- office 的失败态由下面的分支单独渲染（要带「重试」），不能在这里先吃掉 -->
            <div v-if="previewError && kind !== 'office'" class="aw-notice">
              <p>{{ previewError }}</p>
              <el-button size="small" @click="download">下载文件</el-button>
            </div>

            <iframe v-else-if="kind === 'html' && htmlSrcdoc" class="aw-frame"
              :srcdoc="htmlSrcdoc" sandbox="allow-scripts" referrerpolicy="no-referrer" />

            <div v-else-if="kind === 'image'" class="aw-image-wrap">
              <img v-if="blobUrl" :src="blobUrl" class="aw-image" :alt="selected.name" />
            </div>

            <iframe v-else-if="kind === 'pdf'" class="aw-frame" :src="blobUrl" />

            <div v-else-if="kind === 'office'" class="aw-office">
              <iframe v-if="pdfState === 'ready'" class="aw-frame" :src="blobUrl" />
              <div v-else-if="pdfState === 'unsupported'" class="aw-notice">
                <p>服务器未安装 LibreOffice，无法在线预览该格式。</p>
                <el-button size="small" @click="download">下载文件</el-button>
              </div>
              <div v-else-if="pdfState === 'error'" class="aw-notice">
                <p>{{ previewError }}</p>
                <el-button size="small" type="primary" @click="loadOffice">重试</el-button>
                <el-button size="small" @click="download">下载文件</el-button>
              </div>
              <!-- 点开文件即自动转换，这里只是转换中的占位说明 -->
              <div v-else class="aw-notice">
                <p>正在转换预览（首次转换通常需要 10–30 秒，之后会直接复用）。</p>
              </div>
            </div>

            <div v-else-if="(kind === 'text' || kind === 'markdown') && isEmptyText" class="aw-notice">
              <p>该文件是空的（0 字节）。</p>
              <p class="aw-hint">文件在 OBS 上存在，但没有内容——多见于本次执行未触发的日志文件。</p>
              <el-button size="small" @click="download">下载文件</el-button>
            </div>

            <div v-else-if="kind === 'json' && isEmptyText" class="aw-notice">
              <p>该文件是空的（0 字节）。</p>
              <el-button size="small" @click="download">下载文件</el-button>
            </div>

            <MarkdownView v-else-if="kind === 'markdown' && !isEmptyText" class="aw-markdown"
              :content="text" />

            <!-- 轨迹：openclaw/hermes/openjiuwen 的会话文件，用「会话详情」那套
                 对话气泡渲染（助手/用户/思考/工具调用/工具结果 配色 + 逐块折叠）。
                 必须排在 json / jsonl 两个分支之前 —— 轨迹本身就是 .jsonl/.json。
                 想看原始字段切「原始内容」tab。 -->
            <TrajBlocks v-else-if="isTrajView" :blocks="trajBlocks"
              :header="trajHeader" :truncated-note="trajTruncNote" :scroll="false" />

            <!-- 本地网关：把 logs_proxy 的请求/响应按「请求列表 + 分类详情」渲染，
                 不再让用户对着整行 JSON 找 messages。 -->
            <GatewayViewer v-else-if="kind === 'gateway'" :key="selected.rel"
              :sources="gatewaySources" :focus-rel="selected.rel"
              :truncated="gatewayTruncated" :compacted="gatewayCompacted"
              :instance-id="props.instanceId" :task="task" />

            <!-- JSON：格式化 + 语法高亮。内容来自本实例的沙箱产出、已全部转义，
                 v-html 在这里是安全的（highlightJson 先 escapeHtml 再加 span）。 -->
            <div v-else-if="kind === 'json'" class="aw-json">
              <div v-if="jsonState && !jsonState.ok" class="aw-json-warn">{{ jsonState.error }}</div>
              <pre class="aw-json-body" v-html="jsonHtml" />
            </div>

            <pre v-else-if="kind === 'text'" class="aw-text">{{ text }}</pre>

            <!-- JSONL：左侧记录索引 + 右侧单条详情（Tree / Raw）。
                 几千条、单行十几万字符的 trajectory.jsonl 用纵向平铺既找不到
                 东西也滚不动，改成浏览器式双栏，任何时刻只渲染一条记录。 -->
            <JsonlViewer v-else-if="kind === 'jsonl'" :key="selected.rel"
              :text="text" :truncated="textTruncated" :total-chars="textTotalChars" />

            <div v-else-if="kind === 'table'" class="aw-table-wrap">
              <el-table v-if="tableRows.length" :data="tableRows" size="small"
                :max-height="520" border>
                <el-table-column v-for="(h, i) in tableHeaders" :key="i"
                  :prop="String(i)" :label="h || `列${i + 1}`"
                  min-width="120" show-overflow-tooltip />
              </el-table>
              <div v-else class="aw-notice">
                <p>表格为空或无法解析</p>
                <el-button size="small" @click="download">下载文件</el-button>
              </div>
            </div>

            <div v-else class="aw-notice">
              <p>该类型不支持在线预览，请下载后查看。</p>
              <el-button size="small" @click="download">下载文件</el-button>
            </div>
          </template>

          <template v-else-if="tab === 'source'">
            <!-- 二进制文件（office / 图片 / PDF）没有文本原样可看，直接给一块空的
                 深色代码框会让人以为是渲染坏了，这里说清楚并给下载入口。 -->
            <div v-if="!sourceable" class="aw-notice">
              <p>这是二进制文件（{{ kind === 'office' ? 'Office 文档' : kind === 'image' ? '图片' : 'PDF' }}），
                没有可显示的文本内容。</p>
              <el-button size="small" @click="download">下载文件</el-button>
            </div>
            <div v-else-if="!source && selected.size === 0" class="aw-notice">
              <p>该文件是空的（0 字节）。</p>
            </div>
            <pre v-else-if="source" class="aw-text">{{ source }}</pre>
            <div v-else class="aw-notice">
              <p>{{ previewError || '原始内容尚未加载完成。' }}</p>
            </div>
          </template>

          <div v-else class="aw-props">
            <div class="aw-prop"><span>文件名</span><span>{{ selected.name }}</span></div>
            <div class="aw-prop"><span>相对路径</span><span>{{ selected.rel }}</span></div>
            <div class="aw-prop"><span>大小</span><span>{{ fmtSize(selected.size) || '—' }}</span></div>
            <div class="aw-prop"><span>修改时间</span><span>{{ fmtTime(selected.mtime) || '—' }}</span></div>
            <div class="aw-prop"><span>分组</span><span>{{ groupLabel(groupOfEntry(selected.rel, selected.name)) }}</span></div>
          </div>
        </div>
      </template>

      <div v-else class="aw-empty">
        <el-empty :description="task ? '从左侧选择一个文件预览' : '先从左侧选择一个任务'"
          :image-size="80" />
      </div>
    </main>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch, nextTick } from 'vue'
import { ElMessage } from 'element-plus'
import { Folder, Document, Search, Refresh, Box, ArrowLeft, ArrowRight } from '@element-plus/icons-vue'
import api from '../api'
import MarkdownView from './MarkdownView.vue'
import TrajBlocks from './TrajBlocks.vue'
import JsonlViewer from './JsonlViewer.vue'
import GatewayViewer from './GatewayViewer.vue'
import PanguTraceView from './pangu/PanguTraceView.vue'
import PanguInspector from './pangu/PanguInspector.vue'
import { detectTrajKind, parseTrajectory } from '../utils/trajectory.js'
import { copyText } from '../utils/clipboard'
import {
  fmtSize, fmtTime, groupOfEntry, groupLabel, previewKindOf, previewKindOfEntry,
  GROUPS, collectLocalRefs, rewriteLocalRefs,
  formatJson, highlightJson,
} from '../utils/artifacts'
import {
  GATEWAY_INDEX_REL, fileLabelOf, isGatewayDataEntry, isGatewayEntry, isGatewayJsonl,
} from '../utils/gateway'
import {
  PG_NAME, TRAJ_NAMES,
  groupDeliverySessions, isCoreFile, isPanguJsonl, isPanguSegment, parsePanguSession, parseRollerSession,
} from '../utils/panguml'

const props = defineProps({
  instanceId: { type: String, required: true },
  // 从「会话列表 → 交付物」跳进来时指定要选中的任务；为空则默认第一个
  initialTask: { type: String, default: '' },
})

const VIEW_MODES = [
  { id: 'tree', label: '目录视图' },
  { id: 'group', label: '分组视图' },
  // 新格式交付物（PanguML 训练窗口 / Roller 会话）不适合按扩展名归组：
  // 一个会话由多个 jsonl 共同描述，只有按目录聚起来才能看出「窗口、分类、评价版」。
  { id: 'panguml', label: 'PanguML' },
  { id: 'sessions', label: '会话' },
  // 本地网关（logs_proxy）原先只在「分组视图 → 本地网关」里能找到，
  // 这里提成与「会话」并列的独立视图，点开仍是 GatewayViewer。
  { id: 'gateway', label: '本地网关' },
]

// 后端 /content 的 limit 上限（artifacts.py: Query(..., le=2000000)）。
const CONTENT_MAX_CHARS = 2000000

const tasks = ref([])
const task = ref('')
const taskKeyword = ref('')
const keyword = ref('')
const loadingTasks = ref(false)
const loadingTree = ref(false)
const requesting = ref('')

const tasksCollapsed = ref(false)
const filesCollapsed = ref(false)
const viewMode = ref('tree')
const groupFilter = ref('all')
const collapsed = ref(new Set())

const treeData = ref([])          // el-tree 的嵌套数据
const flatEntries = ref([])       // 扁平文件列表（分组视图与预览用）
const treeError = ref('')
const treeTruncated = ref(false)  // 后端遍历被截断（文件过多/超时）
const treeKey = ref(0)
const defaultExpanded = ref([])

const selected = ref(null)
const tab = ref('preview')
const full = ref(false)

const previewLoading = ref(false)
const previewError = ref('')
const text = ref('')
const source = ref('')
// /content 的截断口径（后端 has_more / truncated_file）。取出来显式提示，
// 不让大文件静默少内容。
const textTruncated = ref(false)
const textTotalChars = ref(0)
const htmlSrcdoc = ref('')
const blobUrl = ref('')
const downloading = ref(false)
const pdfState = ref('idle')
const pdfLoading = ref(false)

// 本地网关查看器的数据源：该 task 下所有 logs_proxy/traj JSONL 的文本。
// 读路径仍是 /content（本地磁盘），一次点开把同 task 的 index + 各小时文件一起拉，
// 这样左列表能覆盖整个任务，而不是只有当前文件里的那几条。
const gatewaySources = ref([])
const gatewayTruncated = ref(false)
const gatewayCompacted = ref(0)

// ── PanguML / 会话视图（新格式交付物） ─────────────────────────────────────
// 两个视图共用一份「目录 → 文件」分组（groupDeliverySessions）。列表阶段只做
// 纯路径分组、不读文件（converted*.jsonl 可达数 MB，一份交付物可能有几十个目录）；
// 点开某个会话时才拉核心文件并整体解析，正文一律交给 TrajBlocks 渲染。
const deliveryGroups = computed(() => groupDeliverySessions(flatEntries.value))
const sessionLoading = ref(false)
const sessionError = ref('')
// 会话视图要预读的文件（首屏核心文件）；其余按需。
const sessionCache = new Map()      // `${task}::${rel}` → { text, truncated }
const CORE_MAX_BYTES = 8 * 1024 * 1024
const PANGU_CORE_MAX_BYTES = 256 * 1024 * 1024
const TRACE_HEAD_CHARS = 512 * 1024 // 只为识别 model，不读全文

function matchKeyword (files) {
  const kw = keyword.value.trim().toLowerCase()
  if (!kw) return true
  return files.some(f => `${f.name} ${f.rel}`.toLowerCase().includes(kw))
}

const pangumlGroups = computed(() => deliveryGroups.value.panguml
  .filter(g => matchKeyword(g.files))
  .map(g => ({
    ...g,
    windows: g.files.filter(f => PG_NAME.test(f.name)).length,
    total: g.files.reduce((n, f) => n + (f.size || 0), 0),
  })))
// 本地网关视图的条目：与分组视图同一套排序（请求总览最前、时段请求新的在前、日志/汇总在后）
const gatewayEntries = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  const gwRank = rel => (rel === GATEWAY_INDEX_REL ? 0 : isGatewayDataEntry(rel) ? 1 : 2)
  return flatEntries.value
    .filter(f => isGatewayEntry(f.rel))
    .filter(f => !kw || `${f.name} ${f.rel}`.toLowerCase().includes(kw))
    .sort((a, b) => gwRank(a.rel) - gwRank(b.rel) || b.rel.localeCompare(a.rel))
})
const sessionGroups = computed(() => deliveryGroups.value.sessions
  .filter(g => matchKeyword(g.files))
  .map(g => ({
    ...g,
    traj: g.files.filter(f => TRAJ_NAMES.includes(f.name)).map(f => f.name),
    total: g.files.reduce((n, f) => n + (f.size || 0), 0),
  })))

let assetBlobUrls = []

// office → PDF 的会话内缓存。转换一次要十几秒到几十秒，用户在同一 tab 里来回
// 点几个文件是常态，没有这份缓存的话每次点击都要重新走一遍 /pdf。
// key = `${task}::${rel}`，value = { url }（已就绪）或 { promise }（转换中）。
// 这里持有的 blob URL 生命周期归本 Map 所有：切文件时不 revoke，只切 task / 卸载时清空。
const pdfCache = new Map()

const kind = computed(() =>
  (selected.value ? previewKindOfEntry(selected.value.rel, selected.value.name) : ''))

// 「原始内容」tab 只对文本类文件有意义：office/图片/PDF 是二进制，
// loadPreview 里根本不会去取文本，硬渲染只会得到一块空的深色框。
// 网关 JSONL 也是文本，保留原文 tab 作为兜底（专用视图在「预览」里）。
const sourceable = computed(() =>
  ['text', 'table', 'markdown', 'json', 'jsonl', 'html', 'gateway'].includes(kind.value))

// iframe 型预览（html / pdf / 已转换的 office）要撑满整个面板：外层不能再滚，
// 否则 iframe 自己的滚动条和外层滚动条会打架。
const isFrameBody = computed(() =>
  (tab.value === 'preview' && !previewError)
  && (kind.value === 'html'
      || kind.value === 'pdf'
      || (kind.value === 'office' && pdfState.value === 'ready')))
const isEmptyText = computed(() =>
  ['text', 'table', 'markdown', 'json', 'jsonl'].includes(kind.value)
  && !text.value && selected.value?.size === 0)

// JSON 预览：格式化 + 高亮。解析失败时退回原文（大文件被后端截断是常态，
// 不该当成错误刷红让用户以为文件坏了）。
const jsonState = computed(() => (kind.value === 'json' ? formatJson(text.value) : null))
const jsonHtml = computed(() =>
  (jsonState.value ? highlightJson(jsonState.value.text) : ''))

// ── 轨迹预览 ───────────────────────────────────────────────────────────────
// 轨迹文件（openclaw agents/*/sessions/*.jsonl、hermes profiles/*/sessions/*.json、
// openjiuwen logs/**/trajectories/**/query<N>.json）改用「会话详情」那套对话气泡渲染。
// 判定按**路径**而不是扩展名：hermes/openjiuwen 的轨迹也是 .json，和
// traj_stats_result.json 这类普通配置同扩展名。
const trajInfo = computed(() =>
  (selected.value ? detectTrajKind(selected.value.rel) : null))

const trajBlocks = computed(() => {
  if (!trajInfo.value || !text.value) return []
  return parseTrajectory(trajInfo.value.kind, text.value,
    { truncated: textTruncated.value })
})

// 命中轨迹路径但一块都解析不出来（格式超出已知三种 / 文件损坏）时回落到原来的
// JSON / JSONL 渲染 —— 「解析器没认出来」不该表现成一片空白。
const isTrajView = computed(() => !!trajInfo.value && trajBlocks.value.length > 0)

// JSONL 的双栏视图要自己管两条滚动条（左列表 / 右详情），外层必须让出确定高度
// 并关掉自身滚动，否则外层滚动条和内部的会打架。排除轨迹视图与空文件：
// 那两种情况走的是别的分支，仍需要外层正常滚动与内边距。
const isFillBody = computed(() =>
  tab.value === 'preview' && !previewError.value
  && ((kind.value === 'jsonl' && !isTrajView.value && !isEmptyText.value)
      || kind.value === 'gateway'))
const trajHeader = computed(() => {
  if (!isTrajView.value) return ''
  const role = trajInfo.value.role === 'evaluator' ? 'evaluator' : 'assistant'
  return `${trajInfo.value.kind} · ${role} · 共 ${trajBlocks.value.length} 块`
})

const trajTruncNote = computed(() => {
  if (!textTruncated.value) return ''
  const total = textTotalChars.value
  return total
    ? `文件共 ${total.toLocaleString()} 字符，仅解析已加载的前 ${CONTENT_MAX_CHARS.toLocaleString()} 字符，完整内容请下载`
    : '文件过大，仅解析已加载部分，完整内容请下载'
})

// ── JSONL 预览 ─────────────────────────────────────────────────────────────
// 渲染全部交给 JsonlViewer（左索引 + 右详情双栏）。这里只负责把文本和截断
// 口径传下去，并用 :key="selected.rel" 保证换文件时组件整体重建。

// CSV/TSV 表格预览：只做朴素切分（带引号的复杂 CSV 交给下载后处理，
// 这里是为了「扫一眼」而不是替代 Excel）
const tableHeaders = computed(() => {
  const lines = text.value.split(/\r?\n/).filter(l => l.trim())
  if (!lines.length) return []
  return parseCsvLine(lines[0])
})

const tableRows = computed(() => {
  const lines = text.value.split(/\r?\n/).filter(l => l.trim())
  if (lines.length < 2) return []
  return lines.slice(1, 501).map(line => {
    const cells = parseCsvLine(line)
    const row = {}
    // 列数按表头对齐，多出的补列，少的留空
    const n = Math.max(cells.length, tableHeaders.value.length)
    for (let i = 0; i < n; i += 1) row[String(i)] = cells[i] ?? ''
    return row
  })
})

function parseCsvLine(line) {
  const out = []
  let cur = ''
  let inQuote = false
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i]
    if (ch === '"') {
      if (inQuote && line[i + 1] === '"') { cur += '"'; i += 1 }
      else inQuote = !inQuote
    } else if ((ch === ',' || ch === '\t') && !inQuote) {
      out.push(cur); cur = ''
    } else {
      cur += ch
    }
  }
  out.push(cur)
  return out
}

const filteredTasks = computed(() => {
  const kw = taskKeyword.value.trim().toLowerCase()
  return kw ? tasks.value.filter(t => t.traj_name.toLowerCase().includes(kw)) : tasks.value
})
const downloadedCount = computed(() => tasks.value.filter(t => t.downloaded).length)
// 已完成 = 沙箱里跑完了（complete=true）。后端已按「已完成优先」排好序，
// 底部三个数字让用户一眼看出 1419 / 7161 这种进度，而不是面对空列表。
const completeCount = computed(() => tasks.value.filter(t => t.complete).length)
const treeProps = { label: 'label', children: 'children', isLeaf: 'leaf' }

// 已下载不再走这里（模板里直接渲染一个 ✓），故只覆盖未完成的状态。
// 状态词表与后端 worker 状态机保持一致（queued/downloading/done/failed/skipped），
// oversize 在后端归为 skipped，这里保留 oversize 映射以兼容旧响应。
function statusLabel(t) {
  return { queued: '排队中', pending: '排队中', downloading: '下载中',
           // pending_click = 产物纯点击驱动下的静默态：没人点过，所以没排队、
           // 也没下载。不能显示「排队中」—— 那会让用户以为在等 worker，
           // 实际上要他点一下才会开始下。
           pending_click: '未下载',
           failed: '下载失败', skipped: '已跳过', oversize: '体积超限',
           // empty = 沙箱没产出，OBS 前缀本身是空的。用中性文案，别让用户以为平台出错。
           empty: '无产出',
           done: '已下载' }[t.status] || t.status
}

// 单行展示后，文件数与体积改到 hover 提示里（不丢信息，也不占行）
function taskDetailHint(t) {
  const bits = []
  if (t.file_count != null) bits.push(`${t.file_count} 个文件`)
  if (t.total_bytes) bits.push(fmtSize(t.total_bytes))
  return bits.join(' · ')
}

// 下载图标按钮的悬停提示：图标没文字，必须把「失败原因」和「当前状态」说清楚，
// 否则用户只知道点不动，不知道为什么。
function downloadHint(t) {
  if (!t.complete) return '该任务尚未跑完，完成后才能下载交付物'
  if (requesting.value === t.traj_name) return '正在提交…'
  // empty = OBS 前缀确认存在但一个文件都没有（沙箱没产出），不是下载失败。
  // 提示语必须说清楚，否则用户会以为平台坏了，反复重试一个注定为空的目录。
  if (t.status === 'empty') return '该任务没有产出交付物（OBS 上没有任何文件）'
  if (t.status === 'failed') return `下载失败，点击重试${t.error ? '：' + t.error : ''}`
  if (t.status === 'skipped') return `已跳过，点击重试${t.error ? '：' + t.error : ''}`
  if (t.status === 'downloading') return '正在下载…'
  if (t.status === 'queued' || t.status === 'pending') return '已排队，点击重新排队'
  // pending_click：产物不再自动下载（全量下载会写爆磁盘），点一下才开始
  if (t.status === 'pending_click') return '点击下载该任务的交付物'
  return '下载此任务'
}

// ── 数据加载（全部走本地磁盘，无 obsutil） ─────────────────────────────────

async function loadTasks(opts = {}) {
  const quiet = !!opts.quiet
  if (!quiet) loadingTasks.value = true
  try {
    const res = await api.get(`/artifacts/${props.instanceId}/tasks`, { silent: true })
    tasks.value = res.tasks || []
    const prefer = props.initialTask
      && tasks.value.some(t => t.traj_name === props.initialTask) ? props.initialTask : ''
    if (prefer && prefer !== task.value) selectTask(prefer)
    else if (!task.value && tasks.value.length) selectTask(tasks.value[0].traj_name)
  } catch (e) {
    // 轮询期间的偶发失败不该把文件栏刷成报错
    if (!quiet) treeError.value = e?.response?.data?.detail || '任务列表加载失败'
  } finally {
    if (!quiet) loadingTasks.value = false
  }
}

function selectTask(name, force = false) {
  // force=true 用于「下载完成后重新加载」：同名也要重新拉树，
  // 否则用户点完下载、再点同一个任务名没有任何反应（原来直接 return）。
  if (name === task.value && !force) return
  task.value = name
  selected.value = null
  // 会话视图的缓存按 task 分键，切任务时一并清掉，避免同名相对路径串味
  selectedSession.value = null
  sessionTimeline.value = null
  sessionCache.clear()
  sessionError.value = ''
  revokeBlob()
  clearPdfCache()
  resetPreview()
  loadTree()
}

// 点击任务行：已下载就正常打开；未下载就直接触发下载并开始轮询，
// 让用户「点一下就能拿到」，而不是先点任务、再去找右边的小按钮。
async function openTask(t) {
  // 未完成的任务没有可下的东西：沙箱里还没产出，OBS 前缀上也没有。
  // 点下去只会排进队列、下一轮拿到空目录再判 failed，纯属浪费。
  if (!t.complete) {
    ElMessage.info('该任务尚未跑完，完成后才能下载交付物')
    return
  }
  if (t.downloaded) {
    selectTask(t.traj_name)
    return
  }
  // 失败/跳过状态允许再点（显式重试会清零 attempts 和优先级）
  selectTask(t.traj_name)
  await requestDownload(t)
}

async function loadTree() {
  if (!task.value) return
  loadingTree.value = true
  treeError.value = ''
  try {
    const res = await api.get(`/artifacts/${props.instanceId}/tree`, {
      params: { task: task.value }, silent: true,
    })
    flatEntries.value = res.entries || []
    // 后端在文件数超上限或遍历超时时会截断（单个 task 实测可达 3.3 万文件）。
    // 必须显式提示，否则用户以为自己看到的是全部交付物。
    treeTruncated.value = !!res.truncated
    const { nodes, expanded } = buildTree(flatEntries.value)
    treeData.value = nodes
    defaultExpanded.value = expanded
    treeKey.value += 1
  } catch (e) {
    const detail = e?.response?.data?.detail || '目录加载失败'
    treeError.value = detail
    flatEntries.value = []
    treeData.value = []
    treeTruncated.value = false
  } finally {
    loadingTree.value = false
  }
}

// 扁平 [{rel,name,size,mtime}] → el-tree 嵌套结构；同时算出「前两层」用于默认展开
function buildTree(entries) {
  const root = { children: new Map() }
  for (const e of entries) {
    const segs = e.rel.split('/')
    let cur = root
    segs.forEach((seg, i) => {
      const last = i === segs.length - 1
      if (!cur.children.has(seg)) {
        cur.children.set(seg, {
          label: seg,
          path: segs.slice(0, i + 1).join('/'),
          is_dir: !last,
          leaf: last,
          children: new Map(),
          size: last ? e.size : null,
          mtime: last ? e.mtime : null,
          rel: segs.slice(0, i + 1).join('/'),
          name: seg,
        })
      }
      cur = cur.children.get(seg)
    })
  }

  const expanded = []
  function toArr(node, depth) {
    if (!node.children || node.children.size === 0) {
      return { label: node.label, path: node.path, rel: node.rel, name: node.name,
               is_dir: false, leaf: true, size: node.size, mtime: node.mtime }
    }
    const dirs = []
    const files = []
    for (const child of node.children.values()) {
      const conv = toArr(child, depth + 1)
      if (conv.is_dir) dirs.push(conv); else files.push(conv)
    }
    dirs.sort((a, b) => a.label.localeCompare(b.label, 'zh-Hans-CN'))
    files.sort((a, b) => a.label.localeCompare(b.label, 'zh-Hans-CN'))
    const out = { label: node.label, path: node.path, rel: node.rel,
                  is_dir: true, leaf: false, children: [...dirs, ...files] }
    // 默认展开前两层，避免「打开只看到 4 个目录」的错觉
    if (depth < 2) expanded.push(out.path)
    return out
  }
  const top = []
  for (const child of root.children.values()) {
    top.push(toArr(child, 0))
  }
  top.sort((a, b) => {
    if (!!a.is_dir !== !!b.is_dir) return a.is_dir ? -1 : 1
    return a.label.localeCompare(b.label, 'zh-Hans-CN')
  })
  return { nodes: top, expanded }
}

async function requestDownload(t) {
  requesting.value = t.traj_name
  try {
    // 后端会返回当前真实状态（可能已经是 queued/downloading/done），
    // 不能一律当 queued —— 实测已下载完成的任务再点会被误显示成「排队中」。
    const res = await api.post(`/artifacts/${props.instanceId}/request`, null,
      { params: { task: t.traj_name } })
    t.status = res.data?.status || 'queued'
    if (t.status === 'done') {
      // 服务端已下完：直接刷新，不需要等 worker
      await loadTasks()
      await selectTask(t.traj_name, true)
      return
    }
    ElMessage.success('已排进下载队列，完成后自动打开')
    startPoll()
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '提交失败')
  } finally {
    requesting.value = ''
  }
}

// ── 下载状态轮询 ────────────────────────────────────────────────────────────
// 单 task 下载实测中位 1.6s（P90 2.2s），但前端原来完全没有轮询 ——
// 点完「下载此任务」状态永远停在「排队中」，用户以为没反应，只能手动刷新。
// 这里每 2 秒刷一次任务列表，发现当前 task 变 done 就自动加载文件树。
const POLL_MS = 2000
const POLL_MAX = 150          // 最多轮询 5 分钟（下载 P99 6.6s，留足余量）
let pollTimer = null
let pollCount = 0

function stopPoll() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
  pollCount = 0
}

function startPoll() {
  if (pollTimer) return           // 已在轮询，避免叠加
  pollCount = 0
  pollTimer = setInterval(async () => {
    pollCount += 1
    if (pollCount > POLL_MAX) { stopPoll(); return }
    const before = task.value
    await loadTasks({ quiet: true })
    const cur = tasks.value.find(x => x.traj_name === before)
    if (!cur) return
    // 当前选中的 task 下完了 → 立刻拉文件树并停止轮询
    if (cur.downloaded) {
      stopPoll()
      if (before === task.value) await loadTree()
      return
    }
    // 全部到达终态（完成 / 空产出 / 失败 / 跳过 / 未下载）就停止轮询，避免空转。
    // empty 也是终态：OBS 前缀确实没有文件，再等也不会变。
    // pending_click 同样是终态：产物纯点击驱动，没人点就永远不会变 ——
    // 不列进来的话，一个有上千个未下载任务的实例会一直 3s 轮询到标签页关闭。
    const pending = tasks.value.some(
      x => !x.downloaded
        && !['done', 'empty', 'failed', 'skipped', 'pending_click'].includes(x.status))
    if (!pending) stopPoll()
  }, POLL_MS)
}

// ── 分组视图（纯前端，同一份树数据） ──────────────────────────────────────

const grouped = computed(() => {
  const map = new Map(GROUPS.map(g => [g.id, []]))
  const kw = keyword.value.trim().toLowerCase()
  for (const f of flatEntries.value) {
    if (kw && !`${f.name} ${f.rel}`.toLowerCase().includes(kw)) continue
    const gid = groupOfEntry(f.rel, f.name)
    ;(map.get(gid) || map.get('other')).push(f)
  }
  // 本地网关组按业务顺序排：请求总览（index）在最前，其次是各小时文件（新的在前），
  // 最后才是运行日志/用量汇总。目录遍历给的是字典序，直接展示会让入口落在中间。
  const gwRank = rel => (rel === GATEWAY_INDEX_REL ? 0 : isGatewayDataEntry(rel) ? 1 : 2)
  const gw = map.get('gateway')
  if (gw) gw.sort((a, b) => gwRank(a.rel) - gwRank(b.rel) || b.rel.localeCompare(a.rel))
  return GROUPS.map(g => ({ ...g, items: map.get(g.id) || [] })).filter(g => g.items.length)
})

const filterChips = computed(() => {
  const all = grouped.value
  return [{ id: 'all', label: '全部', count: all.reduce((n, g) => n + g.items.length, 0) },
    ...all.map(g => ({ id: g.id, label: g.label, count: g.items.length }))]
})

const visibleGroups = computed(() =>
  groupFilter.value === 'all' ? grouped.value
    : grouped.value.filter(g => g.id === groupFilter.value))

function toggleGroup(id) {
  const s = new Set(collapsed.value)
  s.has(id) ? s.delete(id) : s.add(id)
  collapsed.value = s
}

function iconOf(name, rel) {
  // 网关请求日志：和普通 .jsonl 同扩展名，靠路径区分，给一个 GW 徽标。
  if (rel && isGatewayEntry(rel)) return 'GW'
  // 轨迹文件单独给个图标：它和普通 .json/.jsonl 同扩展名，但点开是对话气泡。
  if (rel && detectTrajKind(rel)) return '💬'
  return { html: 'H', markdown: 'M', json: '{}', image: '▧', office: 'W', pdf: 'PDF',
           text: '≡', binary: '?' }[
    previewKindOf(name)] || '?'
}

// 「本地网关」组里显示业务名（请求总览 / 20:00 时段请求 / 网关运行日志），
// 真实相对路径仍保留在第二行，方便复制和下载。
function gwLabelOf(rel) {
  return fileLabelOf(rel)
}

// ── 预览 ──────────────────────────────────────────────────────────────────

function revokeBlob() {
  for (const u of assetBlobUrls) URL.revokeObjectURL(u)
  assetBlobUrls = []
  // blobUrl 在 office 预览时指向的是 pdfCache 里那个 URL（所有权在缓存手上）。
  // 这里只负责「本函数自己创建、且没进缓存」的 URL；缓存里的留给切回来复用，
  // 否则切走时把对象销毁了，切回来 iframe 拿到的是死链接，
  // 浏览器会报「该文件可能已被移至别处、修改或删除」。
  if (blobUrl.value && !isCachedBlob(blobUrl.value)) {
    URL.revokeObjectURL(blobUrl.value)
  }
  blobUrl.value = ''
}

function isCachedBlob(url) {
  for (const item of pdfCache.values()) if (item.url === url) return true
  return false
}

// pdfCache 里的 blob URL 不能跟着「切换文件」一起 revoke —— 它们要留给用户
// 切回来时秒开。只有换 task（缓存键已失效）和组件卸载时才真正释放。
function clearPdfCache() {
  for (const item of pdfCache.values()) {
    if (item.url) URL.revokeObjectURL(item.url)
  }
  pdfCache.clear()
}

function pdfCacheKey() {
  // 带上 task：同一个 rel 在不同 task 下是不同文件。rel 里本身不会出现 "::"。
  return `${task.value}::${selected.value?.rel || ''}`
}

function resetPreview() {
  previewError.value = ''
  text.value = ''
  source.value = ''
  textTruncated.value = false
  textTotalChars.value = 0
  htmlSrcdoc.value = ''
  pdfState.value = 'idle'
  pdfLoading.value = false
  gatewaySources.value = []
  gatewayTruncated.value = false
  gatewayCompacted.value = 0
}

async function onNodeClick(data) {
  if (data.is_dir) return
  selectedSession.value = null
  selected.value = data
  tab.value = 'preview'
  revokeBlob()
  resetPreview()
  await loadPreview()
}

// ── PanguML / 会话视图 ─────────────────────────────────────────────────────
// 一份会话由同目录下多个文件共同描述，点开时才拉核心文件并解析；
// sft.jsonl / trace_sft.json / subagents.jsonl / trace.jsonl 全文留到用户真的
// 需要时再读（loadSessionFile）。

const selectedSession = ref(null)   // { kind:'panguml'|'sessions', ... }
const inspectorOpen = ref(true)
const activeSessionWindow = ref(null)
const activeSessionEntry = ref(null)
const currentSessionRaw = ref('')

function isSelectedSession (kind, g) {
  return !!selectedSession.value
    && selectedSession.value.kind === kind
    && selectedSession.value.root === g.root
}

function sessionCacheKey (rel) { return `${task.value}::${rel}` }

/**
 * 读一个会话文件。首屏核心文件整体读（后端上限 200 万字符）；
 * trace.jsonl 只取开头用于识别 model；其余文件点开某个 tab 时再读全文。
 * @returns {Promise<{text: string, truncated: boolean}>}
 */
async function loadSessionFile (rel, opts = {}) {
  const key = sessionCacheKey(rel)
  const cached = sessionCache.get(key)
  if (cached && !opts.force) return cached
  // PanguML 窗口文件：同网关日志的做法，后端逐行解析 + 字段级压缩（内联图片换
  // 定位标记、长字符串保留头尾），压缩后仍超响应体时按 next_row 续拉。
  // 不能再走 /content 的 2M 字符分页：完整窗口单行含图片时会被切半，JSON.parse
  // 失败，前端就报「无法读取 xxx 第 1 行，已跳过」。
  if (isPanguSegment(rel)) {
    // 分段 SFT 单个 JSON 对象，含图片时同样会超 /content 上限：走后端压缩后的
    // 单对象接口（/pangu/file 对 .json 返回 row）。
    const res = await api.get(`/artifacts/${props.instanceId}/pangu/file`, {
      params: { task: task.value, file: rel, row_offset: 0 }, silent: true,
    })
    const text = res.row == null ? '' : JSON.stringify(res.row)
    const value = { text, truncated: !!res.truncated_file, total: text.length }
    sessionCache.set(key, value)
    return value
  }
  if (isPanguJsonl(rel)) {
    const rows = []
    let next = 0
    let bad = 0
    let truncatedFile = false
    while (next != null) {
      const res = await api.get(`/artifacts/${props.instanceId}/pangu/file`, {
        params: { task: task.value, file: rel, row_offset: next || 0 }, silent: true,
      })
      rows.push(...(res.rows || []))
      bad += Number(res.bad_lines) || 0
      truncatedFile = truncatedFile || !!res.truncated_file
      next = res.next_row
    }
    const text = rows.map(r => JSON.stringify(r)).join('\n')
    const value = { text, truncated: truncatedFile, total: text.length, bad }
    sessionCache.set(key, value)
    return value
  }
  const params = { task: task.value, key: rel, limit: opts.limit || CONTENT_MAX_CHARS }
  if (opts.offset) params.offset = opts.offset
  const res = await api.get(`/artifacts/${props.instanceId}/content`, { params, silent: true })
  const value = {
    text: res.text || '',
    truncated: !!(res.has_more || res.truncated_file),
    total: res.total_chars ?? 0,
  }
  // 只截了开头的不进缓存：之后要全文时还得重新请求
  if (!opts.offset) sessionCache.set(key, value)
  return value
}

// 一个会话要先拉哪些文件：核心文件全拉，trace.jsonl 只取头。
async function prefetchSession (files) {
  const core = files.filter(f => isCoreFile(f.name))
  const trace = files.find(f => /^trace\.jsonl$/i.test(f.name))
  // converted*.jsonl 走后端压缩后返回（图片/长文本已瘦身），按原文件大小算会误判
  // 超限而跳过整份窗口文件；两类文件各自计预算，不能拿累计字节和另一类的上限比。
  let panguBytes = 0
  let otherBytes = 0
  const picked = []
  for (const f of core) {
    const isPangu = isPanguJsonl(f.path)
    const size = f.size || 0
    if (isPangu ? panguBytes + size > PANGU_CORE_MAX_BYTES
      : otherBytes + size > CORE_MAX_BYTES) break
    if (isPangu) panguBytes += size
    else otherBytes += size
    picked.push(f)
  }
  const degraded = picked.length < core.length
  await Promise.all(picked.map(f => loadSessionFile(f.path).catch(() => null)))
  if (trace) {
    const head = await loadSessionFile(trace.path, { limit: TRACE_HEAD_CHARS, offset: 0 })
      .catch(() => null)
    if (head) sessionCache.set(sessionCacheKey(trace.path), head)
  }
  return degraded
}

// 同一任务目录下的 Roller 与 PanguML 会话互为 peer（viewer 的 origins 配对）：
// 时间线里 R 段（Roller 分段）与 P 窗（PanguML 窗口）才能对照着看。
function taskDirOf (root) {
  return String(root || '').replace(/(^|\/)(?:logs\/)?(?:roller|panguml)\/$/i, '$1')
}
function findPeerGroup (kind, root) {
  const dir = taskDirOf(root)
  const list = kind === 'panguml' ? deliveryGroups.value.sessions : deliveryGroups.value.panguml
  return list.find(g => taskDirOf(g.root) === dir) || null
}
async function loadPeerSession (kind, root) {
  const group = findPeerGroup(kind, root)
  if (!group) return null
  try {
    const files = group.files.map(f => ({ path: f.rel, name: f.name, size: f.size }))
    await prefetchSession(files)
    const withText = (await Promise.all(files.map(async f => {
      if (!isCoreFile(f.name)) return null
      const got = await loadSessionFile(f.path).catch(() => null)
      return got ? { ...f, text: got.text } : null
    }))).filter(Boolean)
    if (kind === 'panguml') {
      const parsed = parseRollerSession(group.root, withText)
      parsed.kind = 'sessions'
      parsed.root = group.root
      return parsed
    }
    const { sessions } = parsePanguSession(group.root, withText)
    if (!sessions.length) return null
    const merged = sessions.length === 1 ? sessions[0] : { ...sessions[0], pg: sessions.flatMap(x => x.pg) }
    merged.kind = 'panguml'
    merged.root = group.root
    merged.windows = merged.pg.length
    return merged
  } catch { return null }
}

async function openDeliverySession (kind, s) {
  sessionLoading.value = true
  sessionError.value = ''
  selectedSession.value = null
  activeSessionWindow.value = null
  activeSessionEntry.value = null
  activeSessionPath.value = ''
  focusWindowId.value = ''
  sessionTimeline.value = null
  currentSessionRaw.value = ''
  revokeBlob()
  try {
    const files = s.files.map(f => ({ path: f.rel, name: f.name, size: f.size }))
    const degraded = await prefetchSession(files)
    const loaded = await Promise.all(files.map(async f => {
      if (!isCoreFile(f.name)) return null
      const got = await loadSessionFile(f.path).catch(() => null)
      return got ? { ...f, text: got.text } : null
    }))
    const withText = loaded.filter(Boolean)
    if (kind === 'panguml') {
      const root = s.root
      const { sessions } = parsePanguSession(root, withText)
      if (!sessions.length) {
        sessionError.value = '无法解析该目录下的 PanguML 文件'
        return
      }
      const merged = sessions.length === 1 ? sessions[0] : { ...sessions[0], pg: sessions.flatMap(x => x.pg) }
      merged.kind = 'panguml'
      merged.root = root
      merged.windows = merged.pg.length
      merged.degraded = degraded
      if (degraded) {
        merged.readError = [merged.readError,
          `核心文件总量超过上限，仅加载了前 ${withText.length} 个，可能缺少窗口`].filter(Boolean).join('　')
      }
      selectedSession.value = merged
    } else {
      const parsed = parseRollerSession(s.root, withText)
      parsed.degraded = degraded
      selectedSession.value = parsed
      // 详情栏的 JSON tab 用 ACTF 原文（Roller 没有窗口概念，emit 不会带 entry）
      const actf = withText.find(f => /^trace_actf\.json$/i.test(f.name))
      if (actf) currentSessionRaw.value = actf.text
    }
    // 配对同一任务的另一个格式（Roller ↔ PanguML），时间线 R/P 对照用；失败不影响主视图
    const peer = await loadPeerSession(kind, s.root)
    if (peer && selectedSession.value && selectedSession.value.root === s.root) {
      selectedSession.value = { ...selectedSession.value, peer }
    }
    tab.value = 'preview'
    // 详情栏首屏：PanguTraceView 挂载后也会 emit 一次，但解析完成到挂载之间
    // 右侧是空的，这里先把第一个窗口交给它，避免「左边有心跳、右边一片空白」。
    if (kind === 'panguml') {
      const first = selectedSession.value.pg[0]
      if (first) await onSessionWindowChange(first, first.entries[0])
    }
  } catch (e) {
    sessionError.value = e?.response?.data?.detail || e?.message || '会话加载失败'
  } finally {
    sessionLoading.value = false
  }
}

function toggleInspector () { inspectorOpen.value = !inspectorOpen.value }

// 详情栏与轨迹区的联动：tab 切换、结果文件点击、R/P 时间线跳转。
const traceRef = ref(null)
const inspectorRef = ref(null)
const activeSessionPath = ref('')
const focusWindowId = ref('')
const pendingTab = ref('')
const sessionTimeline = ref(null)
const segLayout = computed(() => {
  const items = sessionTimeline.value?.items || []
  const full = items.filter(i => i.cls === 'full')
  const roller = items.filter(i => i.cls === 'r')
  const pg = items.filter(i => i.cls === 'p')
  const cols = roller.length && pg.length ? 2 : 1
  // 统一按行号排：R 每段一行；P 从其覆盖的第一段起跨 span 行（无配对时一行一窗）。
  const rows = Math.max(roller.length, pg.reduce((m, p) => Math.max(m, (p.start ?? 0) + (p.span || 1)), 0))
  return {
    full, cols, rows,
    roller: roller.map((it, i) => ({ it, row: i + 1 })),
    pg: pg.map((it, i) => ({ it, row: (it.start ?? i) + 1, span: Math.max(1, it.span || 1) })),
  }
})
function onSessionTimeline (tl) { sessionTimeline.value = tl || null }
function onSegClick (it) { traceRef.value?.timelineClick?.(it.key) }

function onSessionRawChange ({ path, text }) {
  activeSessionPath.value = path || ''
  if (text) currentSessionRaw.value = text
}

function onTraceOpenTab (name) {
  // 详情栏收起时先展开，再等它挂载后切 tab
  if (!inspectorOpen.value) inspectorOpen.value = true
  pendingTab.value = name
  nextTick(() => {
    if (inspectorRef.value?.setTab) inspectorRef.value.setTab(name)
    else if (pendingTab.value) {
      // 组件还没挂载：下一帧再试一次
      nextTick(() => inspectorRef.value?.setTab?.(pendingTab.value))
    }
    pendingTab.value = ''
  })
}

function onTraceOpenFormat (key) {
  // 时间线点 ACTF 全程：切到该格式并展开全部
  if (selectedSession.value?.kind === 'sessions') {
    const tv = traceRef.value
    if (tv?.selectFormat) tv.selectFormat(key)
  }
}

// 时间线点 P 窗：切到配对目录里的 PanguML 会话，并定位到对应窗口
async function onOpenPeerWindow (windowId) {
  const s = selectedSession.value
  if (!s?.peer) return
  const peer = s.peer
  focusWindowId.value = windowId || ''
  // peer 已在 openDeliverySession 里解析过（带 kind/root/pg），直接作为选中会话
  sessionLoading.value = true
  try {
    selectedSession.value = { ...peer, peer: s }
    activeSessionWindow.value = null
    activeSessionEntry.value = null
    currentSessionRaw.value = ''
  } finally { sessionLoading.value = false }
}

// 详情栏「结果文件」点击：Roller 切格式；PanguML 切窗口所在的文件/行
async function onInspectorOpenFile (f) {
  const s = selectedSession.value
  if (!s || !f?.path) return
  if (s.kind === 'sessions') {
    const name = f.name || f.path.split('/').pop()
    if (name === 'trace_actf.json' || name === 'trace.jsonl' || name === 'subagents.jsonl'
      || name === 'trace_sft.json' || name === 'sft.jsonl' || name === 'sft_segments.jsonl') {
      traceRef.value?.selectFormat?.(name)
    } else if (/(^|\/)sft_segments\/\d+\.json$/i.test(f.path)) {
      const idx = (s.segments || []).findIndex(x => x.path === f.path)
      if (idx >= 0) traceRef.value?.openSegment?.(idx)
    }
    return
  }
  const w = (s.pg || []).find(x => x.entries.some(e => e.item.path === f.path))
  if (w) {
    const visIdx = (traceRef.value?.visibleWindowsFor?.() || []).indexOf(w)
    if (visIdx >= 0) traceRef.value?.setWindowIndex?.(visIdx)
  }
}

async function onSessionWindowChange (w, entry) {
  activeSessionWindow.value = w || null
  activeSessionEntry.value = entry || null
  currentSessionRaw.value = ''
  const picked = entry || w?.entries?.[0]
  if (!picked) return
  activeSessionPath.value = picked.item.path
  const got = await loadSessionFile(picked.item.path).catch(() => null)
  if (!got) return
  currentSessionRaw.value = got.text.slice(picked.start, picked.end)
}

async function loadPreview() {
  if (!selected.value) return
  const rel = selected.value.rel
  previewLoading.value = true
  try {
    // json / jsonl 也走文本读取：后端 media_type() 返回 text/plain，
    // 字节层与 text 完全相同，只是前端多做一步解析 + 高亮。
    if (kind.value === 'gateway') {
      await loadGatewaySources()
    } else if (kind.value === 'text' || kind.value === 'table'
        || kind.value === 'markdown' || kind.value === 'json'
        || kind.value === 'jsonl') {
      const res = await api.get(`/artifacts/${props.instanceId}/content`, {
        // 必须显式传 limit：后端默认只给 200000 **字符**（artifacts.py 的
        // Query(default=200000, le=2000000)）。实测轨迹 jsonl 单文件 230 KB、
        // 单行最长 2.2 万字符 —— 不传就被静默截断在中间，JSONL 逐行解析把残行
        // 算成「解析失败」刷个告警，用户以为文件坏了。顶到后端上限。
        params: { task: task.value, key: rel, limit: CONTENT_MAX_CHARS }, silent: true,
      })
      text.value = res.text || ''
      source.value = text.value
      // 后端已返回这三个字段，之前完全没取 → 截断对用户不可见
      textTruncated.value = !!(res.has_more || res.truncated_file)
      textTotalChars.value = res.total_chars ?? 0
    } else if (kind.value === 'html') {
      const res = await api.get(`/artifacts/${props.instanceId}/inline`, {
        params: { task: task.value, key: rel }, responseType: 'text', silent: true,
      })
      // srcdoc 与父页面同源，但 iframe 的 sandbox 属性会切断 origin：
      // 页面自身 JS 能跑，却拿不到父页面的 localStorage。
      htmlSrcdoc.value = await rewriteSiblingAssets(res, rel)
      source.value = res
    } else if (kind.value === 'image' || kind.value === 'pdf') {
      const blob = await api.get(`/artifacts/${props.instanceId}/inline`, {
        params: { task: task.value, key: rel }, responseType: 'blob', silent: true,
      })
      blobUrl.value = URL.createObjectURL(blob)
    } else if (kind.value === 'office') {
      // 点开就转：office 文件没有「先点按钮」这一层了。转过的走 pdfCache 秒开。
      previewLoading.value = false          // loadOffice 自己管遮罩
      await loadOffice()
      return
    }
  } catch (e) {
    previewError.value = e?.response?.data?.detail || '预览加载失败'
  } finally {
    previewLoading.value = false
  }
}

// ── 本地网关数据源 ─────────────────────────────────────────────────────────
// 一次把同 task 的网关日志交给后端 /gateway：后端读本地全量、逐行解析并做字段级
// 压缩（内联图片换成定位标记，超长字符串保留头尾），不再走 /content 的 2M 字符
// 分页——长会话单行 1MB+ 会被切成半个 JSON，后半段请求全部退化成「仅索引」。
// 压缩后仍超响应体时后端给 next_row，这里自动按行续拉。
async function loadGatewaySources() {
  const selectedRel = selected.value?.rel || ''
  const res = await api.get(`/artifacts/${props.instanceId}/gateway`, {
    params: { task: task.value }, silent: true,
  })
  const truncatedFiles = new Set(res.truncated_files || [])
  const sources = []
  if (Array.isArray(res.index)) {
    sources.push({ rel: GATEWAY_INDEX_REL, rows: res.index, badLines: 0, truncatedFile: false })
  }
  for (const f of res.files || []) {
    let rows = Array.isArray(f.rows) ? f.rows.slice() : []
    let next = f.next_row
    let badLines = Number(f.bad_lines) || 0
    // 还要续拉的 data 文件：按行分页拉完
    while (next != null) {
      const more = await api.get(`/artifacts/${props.instanceId}/gateway/more`, {
        params: { task: task.value, file: f.rel, row_offset: next }, silent: true,
      })
      rows = rows.concat(more.rows || [])
      badLines += Number(more.bad_lines) || 0
      next = more.next_row
    }
    sources.push({
      rel: f.rel,
      rows,
      badLines,
      truncatedFile: truncatedFiles.has(f.rel) || !!f.truncated_file,
    })
  }
  gatewaySources.value = sources
  gatewayTruncated.value = !!res.truncated_files?.length
  gatewayCompacted.value = Number(res.compacted_fields) || 0

  // 「原始内容」tab 仍显示当前点开的那个文件
  const cur = sources.find(s => s.rel === selectedRel)
  text.value = cur?.rows ? `共 ${cur.rows.length} 行，请切到「网关」视图查看` : ''
  source.value = text.value
}

// 交付件里的相对资源在 srcdoc 下没有 base URL，会 404；把同目录下真实存在的
// 引用取回来换成 blob: URL 再注入。
async function rewriteSiblingAssets(html, rel) {  const dir = rel.includes('/') ? rel.slice(0, rel.lastIndexOf('/')) : ''
  const names = flatEntries.value
    .filter(e => {
      const d = e.rel.includes('/') ? e.rel.slice(0, e.rel.lastIndexOf('/')) : ''
      return d === dir
    })
    .map(e => e.name)
  const refs = collectLocalRefs(html, names)
  if (!refs.length) return html

  const urlMap = new Map()
  await Promise.all(refs.map(async name => {
    try {
      const blob = await api.get(`/artifacts/${props.instanceId}/inline`, {
        params: { task: task.value, key: (dir ? dir + '/' : '') + name },
        responseType: 'blob', silent: true,
      })
      const u = URL.createObjectURL(blob)
      assetBlobUrls.push(u)
      urlMap.set(name, u)
    } catch { /* 取不到就保留原引用 */ }
  }))
  return rewriteLocalRefs(html, urlMap)
}

async function loadOffice() {
  if (!selected.value) return
  const key = pdfCacheKey()
  const hit = pdfCache.get(key)
  // 已转换过：直接复用 blob，不再打接口
  if (hit?.url) {
    blobUrl.value = hit.url
    pdfState.value = 'ready'
    return
  }
  pdfLoading.value = true
  pdfState.value = 'loading'
  previewLoading.value = true
  // 同一文件被并发点开时复用同一次请求，别起两个 soffice
  const promise = hit?.promise || (async () => {
    const blob = await api.get(`/artifacts/${props.instanceId}/pdf`, {
      params: { task: task.value, key: selected.value.rel },
      responseType: 'blob', silent: true,
    })
    return URL.createObjectURL(blob)
  })()
  pdfCache.set(key, { promise })
  try {
    const url = await promise
    pdfCache.set(key, { url })
    // 等待期间用户可能已经点了别的文件或换了 task，别把旧内容盖上去
    if (pdfCacheKey() === key) {
      blobUrl.value = url
      pdfState.value = 'ready'
    }
  } catch (e) {
    pdfCache.delete(key)
    if (pdfCacheKey() !== key) return
    previewError.value = e?.response?.data?.detail || '转换失败'
    pdfState.value = e?.response?.status === 503 ? 'unsupported' : 'error'
  } finally {
    if (pdfCacheKey() === key) {
      pdfLoading.value = false
      previewLoading.value = false
    }
  }
}

async function download() {
  if (!selected.value) return
  downloading.value = true
  try {
    const blob = await api.get(`/artifacts/${props.instanceId}/raw`, {
      params: { task: task.value, key: selected.value.rel },
      responseType: 'blob', silent: true,
    })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = selected.value.name
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
  } catch (e) {
    ElMessage.error(e?.response?.data?.detail || '下载失败')
  } finally {
    downloading.value = false
  }
}

async function copyPath() {
  if (!selected.value) return
  const p = `${task.value}/${selected.value.rel}`
  try {
    await copyText(p)
    ElMessage.success('路径已复制')
  } catch { ElMessage.info(p) }
}

// 已在本 tab 时再点别的会话的「交付物」：initialTask 变化即切换（组件不重建）
watch(() => props.initialTask, (name) => {
  if (!name) return
  if (tasks.value.some(t => t.traj_name === name)) selectTask(name)
})

onMounted(loadTasks)
// 离开页面必须清掉轮询，否则组件销毁后定时器仍在打接口
onBeforeUnmount(() => { stopPoll(); revokeBlob(); clearPdfCache() })
</script>

<style scoped>
.artifact-workspace {
  display: flex; height: calc(100vh - 260px); min-height: 420px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 8px; background: #fff; overflow: hidden;
}
.aw-pane { display: flex; flex-direction: column; min-width: 0; }
.aw-pane + .aw-pane { border-left: 1px solid var(--el-border-color-lighter, #ebeef5); }
.aw-tasks { width: 258px; flex-shrink: 0; }
.aw-files { width: 310px; flex-shrink: 0; }
/* 横向折叠：整栏收成 30px 竖条（标题竖排），把宽度让给预览区。
   右侧预览区是 flex:1，栏宽一变就自动重排，不需要额外改布局。 */
.aw-pane.is-collapsed { width: 30px; }
.aw-pane.is-collapsed .aw-pane-head { padding: 8px 4px; align-items: center; }
.aw-pane.is-collapsed .aw-pane-title { flex-direction: column; gap: 8px; }
.aw-collapse-btn {
  display: inline-flex; align-items: center; justify-content: center;
  width: 18px; height: 18px; border-radius: 4px; cursor: pointer;
  color: #8b97a8; font-size: 12px; flex-shrink: 0;
}
.aw-collapse-btn:hover { background: #eef2f8; color: var(--el-color-primary, #409eff); }
.aw-vtitle {
  writing-mode: vertical-rl; text-orientation: mixed; letter-spacing: 1px;
  font-size: 12px; font-weight: 600; color: #7c8a9e; white-space: nowrap;
}
.aw-vtitle .aw-count { writing-mode: horizontal-tb; padding: 1px 4px; font-size: 10px; }
.aw-main { flex: 1; min-height: 0; overflow: hidden; }

.aw-pane-head {
  padding: 12px 12px 10px; border-bottom: 1px solid var(--el-border-color-lighter, #ebeef5);
  display: flex; flex-direction: column; gap: 8px; flex-shrink: 0;
}
.aw-pane-title {
  display: flex; justify-content: space-between; align-items: center;
  font-size: 13px; font-weight: 600;
}
.aw-count {
  background: #edf1f6; color: #7c8a9e; border-radius: 6px;
  padding: 1px 7px; font-size: 11px; font-weight: 400;
}
.aw-pane-body { flex: 1; overflow: auto; padding: 8px; }
.aw-pane-foot {
  padding: 6px 12px; border-top: 1px solid var(--el-border-color-lighter, #ebeef5);
  font-size: 11px; color: var(--text-muted, #909399); flex-shrink: 0;
}

.aw-task { padding: 9px 10px; border-radius: 8px; cursor: pointer; border: 1px solid transparent; }
.aw-task:hover { background: #f7f9fd; }
.aw-task.active { background: #f0f5ff; border-color: #dce7ff; }
/* 未完成的行只列不点：沙箱里还没产出，点下去也没有可下载的内容。
   用降透明 + 默认光标表达「看得见但不可操作」，不要整行隐藏 ——
   用户需要看到 1419 / 7161 的整体进度。 */
.aw-task.is-incomplete { cursor: default; opacity: 0.55; }
.aw-task.is-incomplete:hover { background: transparent; }
.aw-task-name { display: flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600; }
.aw-task-icon { color: #6e83a1; flex-shrink: 0; }
.aw-task.active .aw-task-icon { color: #396ef0; }
.aw-ellipsis { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.aw-task-state {
  margin-left: auto; flex-shrink: 0; font-size: 11px; font-weight: 400;
  color: #159a74;
}
.aw-task-ok { margin-left: auto; flex-shrink: 0; color: #159a74; font-weight: 700; }
.aw-task-state.pending { color: #d68e1b; }
.aw-task-state.failed, .aw-task-state.oversize { color: #e26163; }
.aw-task-state.incomplete { color: #9aa7b8; }

.aw-crumb {
  font-family: monospace; font-size: 11px; color: #7b899b;
  background: #f8fafd; border: 1px solid #ebeff5; border-radius: 6px;
  padding: 5px 8px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.aw-filters { display: flex; gap: 5px; flex-wrap: wrap; }
.aw-filter {
  border: 0; background: #f5f7fb; padding: 4px 9px; border-radius: 6px;
  color: #7f8da1; font-size: 11px; cursor: pointer;
}
.aw-filter.active { background: #e8efff; color: #3064e7; font-weight: 600; }
.aw-chip-count { margin-left: 4px; opacity: .7; }

.aw-node { display: flex; align-items: center; gap: 5px; width: 100%; min-width: 0; }
.aw-ico-dir { color: #e6a23c; }
.aw-ico-file { color: #909399; }
.aw-node-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 12px; }
.aw-node-size { color: #b0b3b8; font-size: 10px; flex-shrink: 0; }

.aw-group { margin-bottom: 6px; }
.aw-folder {
  display: flex; align-items: center; gap: 6px; padding: 7px 8px;
  font-size: 12px; font-weight: 600; cursor: pointer; border-radius: 6px;
}
.aw-folder:hover { background: #f7f9fd; }
.aw-chev { color: #92a3ba; width: 10px; }
.aw-folder-count { margin-left: auto; font-size: 11px; color: #a4b1c1; font-weight: 400; }
.aw-file {
  display: flex; align-items: center; gap: 8px; padding: 6px 8px 6px 24px;
  border-radius: 6px; cursor: pointer;
}
.aw-file:hover { background: #f7f9ff; }
.aw-file.active { background: #ebf2ff; }
.aw-file-icon {
  width: 22px; height: 22px; display: grid; place-items: center; flex-shrink: 0;
  border-radius: 5px; background: #eaf0fe; color: #5273c8; font-size: 9px; font-weight: 700;
}
.aw-file-icon.traj { color: #6366f1; background: #eef0ff; font-size: 11px; }
.aw-file-icon.gateway { color: #0f8f86; background: #e6f7f5; font-size: 9px; }
.aw-file-icon.html { color: #a863cd; background: #f6edff; }
.aw-file-icon.image { color: #448cce; background: #e9f6ff; }
.aw-file-icon.office { color: #d36b36; background: #fff0e5; }
.aw-file-icon.pdf { color: #e26163; background: #fff0f1; }
.aw-file-icon.text { color: #16a184; background: #e4f8f0; }
.aw-file-body { min-width: 0; flex: 1; }
.aw-file-name { display: block; font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.aw-file-meta { display: block; font-size: 10px; color: #a0acbb; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.aw-main-head {
  display: flex; justify-content: space-between; align-items: center; gap: 12px;
  padding: 10px 14px; border-bottom: 1px solid var(--el-border-color-lighter, #ebeef5);
}
.aw-title { min-width: 0; }
.aw-filename { font-weight: 600; font-size: 14px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.aw-path {
  font-family: monospace; font-size: 11px; color: #909399;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.aw-actions { display: flex; gap: 6px; flex-shrink: 0; }
.aw-tabs { padding: 0 14px; }
/* 高度必须给死：`.aw-body` 只写 flex:1 + min-height:0 时这个盒子的高度是
   「不定」的，里面 height:100% 的 iframe 会退回到 min-height，于是 PPT 被挤在一个
   四百像素高的窄条里。height:0 + flex-grow 是让 flex 子项「按剩余空间撑满且有确定
   高度」的标准写法，iframe 的 100% 才有参照。 */
.aw-body { flex: 1 1 auto; height: 0; min-height: 0; overflow: auto; padding: 12px 14px; }
.aw-body.is-frame { overflow: hidden; padding: 0; }
.aw-body.is-fill { overflow: hidden; padding: 0; }
.aw-body.is-full { position: fixed; inset: 0; z-index: 2000; background: #fff; padding: 12px; }
.aw-body.is-full.is-frame { padding: 0; }
/* 会话视图：左轨迹 + 右详情栏，各自内部滚动；详情栏可收起（no-inspector）。
   高度必须显式给满，否则里面 TrajBlocks 的滚动区与 iframe 型预览一样会退化成 150px。 */
.aw-session {
  flex: 1 1 auto; min-height: 0; display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(280px, 34%);
}
.aw-session.no-inspector { grid-template-columns: minmax(0, 1fr); }
.aw-session-main { min-width: 0; min-height: 0; display: flex; }
.aw-session-side { min-width: 0; min-height: 0; display: flex; }
.aw-seg-panel { flex: none; max-height: 42%; overflow: auto; padding: 8px 10px 10px;
  border-top: 1px solid var(--el-border-color-lighter, #ebeef5); background: #fbfcfe; }
.aw-seg-head { display: flex; align-items: center; gap: 6px; font-size: 11px; color: #7a8794;
  margin-bottom: 6px; }
.aw-seg-head > span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis;
  white-space: nowrap; }
.aw-seg-link { border: 0; background: transparent; color: #2f6feb; font-size: 11px;
  cursor: pointer; padding: 0; flex: none; }
.aw-seg-full { margin-bottom: 4px; }
.aw-seg-full .aw-seg-item { width: 100%; }
.aw-seg-cols { display: grid; grid-template-columns: 1fr 1fr; column-gap: 6px; row-gap: 4px;
  align-items: stretch; }
.aw-seg-cols.single { grid-template-columns: 1fr; }
.aw-seg-cols .aw-seg-item { min-height: 24px; }
.aw-seg-item { font-size: 11px; padding: 3px 6px; border-radius: 6px; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis; border: 1px solid #d7dee8; background: #fff;
  color: #55606d; cursor: pointer; }
.aw-seg-item.changed { border-color: #e6a23c; color: #8a6d1f; background: #fff8e6; }
.aw-seg-item.linked { border-color: #9ab8f5; background: #eef4ff; color: #1a56b0; }
.aw-seg-item.on { background: #2f6feb; border-color: #2f6feb; color: #fff; }
.aw-seg-item:disabled { cursor: default; opacity: .55; }
.aw-seg-item.gap { opacity: .4; }
.aw-seg-item.full { grid-column: 1 / -1; }
/* 组件根元素会继承 aw-session-main 类（class 透传），所以这里不能再写
   `> * { flex: 1 }`：那会把 PanguTraceView 里的 .pg-bar 也拉成 flex:1，
   工具栏和轨迹区平分高度，中间出现一大块空白。 */
.aw-session-main > * { min-width: 0; }
.aw-session.is-full { position: fixed; inset: 0; z-index: 2000; background: #fff; }
@media (max-width: 1100px) {
  .aw-session { grid-template-columns: minmax(0, 1fr); grid-template-rows: minmax(0, 1fr) minmax(220px, 40%); }
  .aw-session.no-inspector { grid-template-rows: minmax(0, 1fr); }
  .aw-session-side { border-top: 1px solid #edf0f5; }
}
/* office 预览多包了一层 div：不给它高度的话，里面 iframe 的 height:100% 无处可依，
   会退回到浏览器默认的 150px —— 表现就是幻灯片只在顶上露出一条。 */
.aw-office { height: 100%; }
.aw-frame { width: 100%; height: 100%; min-height: 0; border: 0; border-radius: 6px; background: #fff; }
.aw-image-wrap { text-align: center; }
.aw-image { max-width: 100%; max-height: 100%; }
.aw-table-wrap { min-height: 200px; }
.aw-text {
  margin: 0; white-space: pre-wrap; word-break: break-word;
  font: 12px/1.7 Consolas, Monaco, monospace; color: #c9d5e4;
  background: #142136; border-radius: 8px; padding: 16px; min-height: 320px;
}

/* JSON 预览：与 aw-text 同一套深色终端风格，只多语法高亮配色。
   配色按语义分组（键/字符串/数字/关键字），不要超过四种颜色，否则反而难读。 */
.aw-json { display: flex; flex-direction: column; gap: 8px; }
.aw-json-body {
  margin: 0; white-space: pre; overflow: auto; max-height: 620px;
  font: 12px/1.7 Consolas, Monaco, monospace; color: #c9d5e4;
  background: #142136; border-radius: 8px; padding: 16px; min-height: 320px;
}
.aw-json-body :deep(.j-key) { color: #7fd1ff; }
.aw-json-body :deep(.j-str) { color: #a5e075; }
.aw-json-body :deep(.j-num) { color: #ffb454; }
.aw-json-body :deep(.j-kw)  { color: #ff7b9c; }
.aw-json-warn {
  padding: 8px 12px; border-radius: 6px; font-size: 12px;
  color: #8a6d1f; background: #fdf6e3; border: 1px solid #f2e3b3;
}

/* JSONL：渲染在 JsonlViewer 内部（双栏各自滚动），外层只负责让出确定高度、
   关掉自身滚动与内边距。样式随组件走，这里不再有 .aw-jsonl-* 规则。 */
.aw-markdown {
  /* MarkdownView 渲染的是文档正文：深色 <pre> 显然不合适，用白底卡片 + 全局
     .markdown-body 排版（样式在 App.vue 全局段，scoped 命不中 v-html 内容）。 */
  background: #fff; border: 1px solid #ebeef5; border-radius: 8px;
  padding: 20px 24px; min-height: 320px; overflow: auto;
}
.aw-notice { padding: 40px; text-align: center; color: #909399; }
.aw-hint { font-size: 12px; color: #b0b8c4; margin-top: -8px; }
.aw-empty-tag {
  flex-shrink: 0; font-size: 10px; line-height: 1;
  color: #b07d2f; background: #fdf3e3; border: 1px solid #f3e0c2;
  border-radius: 4px; padding: 2px 4px;
}
.aw-file.empty .aw-file-name { color: #97a2b0; }
.aw-notice-sm { padding: 20px 10px; text-align: center; color: #a0acbb; font-size: 12px; }
.aw-props { max-width: 760px; }
.aw-prop {
  display: flex; justify-content: space-between; gap: 16px; padding: 12px 0;
  border-bottom: 1px solid #f0f2f5; font-size: 13px;
}
.aw-prop > span:first-child { color: #909399; flex-shrink: 0; }
.aw-break { overflow-wrap: anywhere; text-align: right; }
.aw-empty { flex: 1; display: flex; align-items: center; justify-content: center; }
</style>
