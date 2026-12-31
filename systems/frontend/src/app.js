import { mountQuality } from './quality-workbench.js'
import { renderLibrary, selectLibraryVersion } from './template-library.js'
import { mountRecordBindings } from './template-binding.js'
import { renderParadigms, flushDraft } from './paradigms.js'
import { detailWave } from './detail-wave.js'
import { manageEvents, eventTable } from './events.js'
import {createReports} from './reports.js'
import { mountAssignment } from './assignment.js'
import { api } from './api/client.js'
import { renderAdmin } from './admin/index.js'
import { initRouter, navigateTo, resolveRoute } from './router.js'
import { mountPages } from './pages/index.js'
mountPages()
const {
  auth,
  username,
  password,
  authmsg,
  app,
  sideuser,
  crumb,
  topuser,
  projectList,
  search,
  folderFilter,
  fileTable,
  eventFile,
  eventOffset,
  eventConfirmed,
  eventRows,
  eventMsg,
  uploadProjectHint,
  uploadSteps,
  uploadWorkflow,
  uploadCard,
  uploadDropzone,
  fileSelectionSummary,
  csv,
  mff,
  rate,
  units,
  filename,
  folder,
  selectedFiles,
  uploadRetry,
  uploadmsg,
  uploadComplete,
  uploadCompleteText,
  qualityFile,
  qualityPanel,
  processFile,
  processMeta,
  low,
  high,
  notch,
  runAnalysis,
  procmsg,
  preflight,
  resultVersion,
  resultEmpty,
  resultPanel,
  spectrumMeta,
  specCanvas,
  bandCards,
  reportMsg,
  folderDialog,
  folderDialogTitle,
  folderName,
  folderNameHelp,
  folderDialogMsg,
  createFolderButton,
  recordTitle,
  recordStatus,
  recordMessage,
  recordMetrics,
  recordChannelCount,
  recordChannels,
  recordAnnotationSource,
  recordAnnotations
} = Object.fromEntries(
  [
    'auth',
    'username',
    'password',
    'authmsg',
    'app',
    'sideuser',
    'crumb',
    'topuser',
    'projectList',
    'search',
    'folderFilter',
    'fileTable',
    'eventFile',
    'eventOffset',
    'eventConfirmed',
    'eventRows',
    'eventMsg',
    'uploadProjectHint',
    'uploadSteps',
    'uploadWorkflow',
    'uploadCard',
    'uploadDropzone',
    'fileSelectionSummary',
    'csv',
    'mff',
    'rate',
    'units',
    'filename',
    'folder',
    'selectedFiles',
    'uploadRetry',
    'uploadmsg',
    'uploadComplete',
    'uploadCompleteText',
    'qualityFile',
    'qualityPanel',
    'processFile',
    'processMeta',
    'low',
    'high',
    'notch',
    'runAnalysis',
    'procmsg',
    'preflight',
    'resultVersion',
    'resultEmpty',
    'resultPanel',
    'spectrumMeta',
    'specCanvas',
    'bandCards',
    'reportMsg',
    'folderDialog',
    'folderDialogTitle',
    'folderName',
    'folderNameHelp',
    'folderDialogMsg',
    'createFolderButton',
    'recordTitle',
    'recordStatus',
    'recordMessage',
    'recordMetrics',
    'recordChannelCount',
    'recordChannels',
    'recordAnnotationSource',
    'recordAnnotations'
  ].map(id => [id, document.getElementById(id)])
)

var files = [],
  folders = [],
  selected = null,
  lastAnalysis = null,
  lastFailureReport = null,
  lastDetail = null,
  currentView = 'overview',
  lastDetailId = null,
  uploadInProgress = false,
  uploadAutoReady = false,
  activeUploadId = null,
  analysisByFile = {},
  settingsByFile = {},
  eventCacheByFile = {},
  eventSelectedId = null,
  eventAssociationRequest = 0,
  eventImportRequest = 0,
  recordingsPage = 1,
  recordingsPageSize = 10,
  rawEegData = null,
  rawEegFileId = null,
  rawEegVisible = [],
  rawEegOrder = [],
  rawEegDuration = 0,
  rawEegTimer = null
let accountInfo = null
let entitlementTimer
const menu = document.getElementById('accountMenu')
const toggle = document.getElementById('accountToggle')
const panel = document.getElementById('accountPanel')
const adminLink = document.getElementById('adminLink')
const can = permission => accountInfo?.permissions.includes(permission)
const pagePermissions = {
  overview: 'project.read', recordings: 'recording.read', recording: 'recording.read',
  upload: 'recording.upload', quality: 'quality.read', processing: 'processing.read',
  results: 'analysis.read', reports: 'report.read'
}
function canOpen (page) {
  if (page === 'paradigms') return can('paradigm.read') || canOpenRecordPlans()
  return page === 'admin' ? accountInfo.role === 'admin' : can(pagePermissions[page])
}
function applyPermissions (root) {
  root.querySelectorAll('[data-permission]').forEach(el => {
    el.classList.toggle('permission-denied', !el.dataset.permission.split(' ').every(can))
  })
}

function setMenu (open) {
  panel.hidden = !open
  toggle.setAttribute('aria-expanded', String(open))
}
toggle.addEventListener('click', () => {
  setMenu(panel.hidden)
  if (!panel.hidden) refreshAccount()
})
document.addEventListener('click', event => {
  if (!menu.contains(event.target) || event.target.closest('#accountPanel a')) setMenu(false)
})
menu.addEventListener('focusout', event => {
  if (!menu.contains(event.relatedTarget)) setMenu(false)
})
menu.addEventListener('keydown', event => {
  if (event.key === 'Escape') {
    setMenu(false)
    toggle.focus()
  }
})
window.addEventListener('session-expired', () => {
  if (accountInfo) location.reload()
})

function applyAccount (user) {
  const previous = accountInfo
  if (previous && (user.id !== previous.id || user.role !== previous.role ||
      user.permissions.join() !== previous.permissions.join())) {
    location.reload()
    return
  }
  accountInfo = user
  document.querySelectorAll('.nav [data-view]').forEach(el => {
    el.classList.toggle('permission-denied', !canOpen(el.dataset.view))
  })
  applyPermissions(app)
  const referenceMode = document.getElementById('referenceMode')
  referenceMode.disabled = !can('processing.reference')
  if (referenceMode.disabled) referenceMode.value = 'recorded'
  if (can('analysis.bandpower') && !can('analysis.psd')) {
    const selector = document.getElementById('spectrumChannel').closest('label')
    document.getElementById('bandCards').previousElementSibling.append(selector)
  }
  topuser.textContent = sideuser.textContent = user.username
  adminLink.hidden = user.role !== 'admin'
  document.getElementById('accountIdentity').textContent = user.username
  const now = user.server_time ?? Date.now() / 1000
  const entitlement = user.entitlement
  const deadlines = [user.expires_at, user.plan_expires_at, user.purchase?.expires_at, entitlement?.next_change_at].filter(t => t > now)
  clearTimeout(entitlementTimer)
  if (deadlines.length) {
    entitlementTimer = setTimeout(refreshAccount, Math.min(2147483647, (Math.min(...deadlines) - now) * 1000 + 500))
  }
  const format = stamp => new Date(stamp * 1000).toLocaleString('zh-CN')
  const details = document.getElementById('accountPlan')
  details.replaceChildren()
  const line = text => {
    const el = document.createElement('div')
    el.textContent = text
    details.append(el)
    return el
  }
  line((user.role === 'admin' ? '管理员' : '客户') + ' · ' + (user.effective_plan_name || user.effective_plan))
  if (entitlement) {
    line('授权来源 · ' + ({purchase: '已支付订单', manual: '管理员分配', basic: '基础版'}[entitlement.source] || '待核对'))
    if (entitlement.next_change_at && entitlement.next_plan) {
      line(format(entitlement.next_change_at) + ' 起切换至 ' + entitlement.next_plan)
    }
  }
  if (user.purchase) line(user.purchase.package_name + ' 至 ' + format(user.purchase.expires_at))
  else if (user.plan_expires_at > now) line('软件版本等级有效至 ' + format(user.plan_expires_at))
  const validity = line(user.expires_at ? '账号有效至 ' + format(user.expires_at) : '账号长期有效')
  if (user.expires_at && user.expires_at - now <= 7 * 86400) {
    validity.style.color = user.expires_at - now <= 3 * 86400 ? 'var(--danger)' : '#925300'
  }
  document.getElementById('planHint').hidden = can('analysis.run')
  if (!can('analysis.run') || !selected) runAnalysis.disabled = true
}
async function refreshAccount () {
  if (!accountInfo) return
  try { applyAccount(await api('/api/me', { cache: 'no-store' })) } catch (err) {
    document.getElementById('accountPlan').textContent = '暂时无法更新账号状态'
  }
}
window.addEventListener('focus', refreshAccount)
window.addEventListener('permissions-changed', refreshAccount)

function authAction (kind) {
  api('/api/' + kind, {
    method: 'POST',
    body: JSON.stringify({ username: username.value, password: password.value })
  })
    .then(function (x) {
      start(x)
    })
    .catch(function (e) {
      showMsg('authmsg', e.message, true)
    })
}
function start (user) {
  if (!Array.isArray(user.permissions)) {
    auth.classList.remove('hidden')
    showMsg('authmsg', '后端尚未提供账号权限，请重启新版后端后重新登录。', true)
    return
  }
  applyAccount(user)
  auth.classList.add('hidden')
  app.classList.remove('hidden')
  refresh()
    .then(routeFromLocation)
    .catch(function () {
      routeFromLocation()
    })
}
function logout () {
  api('/api/logout', { method: 'POST', body: '{}' }).then(function () {
    location.reload()
  })
}
function esc (s) {
  return String(s).replace(/[&<>"']/g, function (c) {
    return {
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;'
    }[c]
  })
}
function showMsg (id, text, error) {
  var el = document.getElementById(id)
  el.textContent = text
  el.classList.remove('hidden')
  el.classList.toggle('error', !!error)
}
function refresh () {
  const needFolders = can('project.read') || can('recording.read')
  const needFiles = can('recording.read') || can('processing.read') || can('quality.read')
  return Promise.all([needFiles ? api('/api/files') : [], needFolders ? api('/api/folders') : []]).then(function (
    a
  ) {
    files = a[0]
    folders = a[1]
    renderFiles()
    renderProjects()
    renderFolderOptions()
    renderSelectors()
  })
}
function fileName (id) {
  var f = files.find(function (x) {
    return Number(x.id) === Number(id)
  })
  return f ? f.name : '—'
}
function renderFolderOptions () {
  var previous = folder.value,
    options =
      '<option value="">未归档</option>' +
      folders
        .map(function (f) {
          return '<option value="' + f.id + '">' + esc(f.name) + '</option>'
        })
        .join('')
  folderFilter.innerHTML =
    '<option value="">所有项目文件夹</option>' +
    folders
      .map(function (f) {
        return '<option value="' + f.id + '">' + esc(f.name) + '</option>'
      })
      .join('')
  folder.innerHTML = options
  if (
    folders.some(function (f) {
      return String(f.id) === previous
    })
  )
    folder.value = previous
}
function renderSelectors () {
  var o =
    '<option value="">选择数据记录</option>' +
    files
      .map(function (f) {
        return '<option value="' + f.id + '">' + esc(f.name) + '</option>'
      })
      .join('')
  qualityFile.innerHTML = o
  processFile.innerHTML = o
  eventFile.innerHTML = o
  if (selected) {
    qualityFile.value = selected
    processFile.value = selected
  }
  eventFile.value = eventSelectedId || ''
}
function renderAnalysisState (state) {
  var host = document.getElementById('analysisProgress'),
    steps = document.getElementById('analysisProgressStages'),
    fileLabel = document.getElementById('processingResultFile')
  if (fileLabel)
    fileLabel.textContent = selected ? fileName(selected) : '未选择'
  if (!host || !steps) return
  if (!state) {
    host.classList.add('hidden')
    host.classList.remove('is-running')
    steps.innerHTML = ''
    lastAnalysis = null
    lastFailureReport = null
    if (resultPanel) resultPanel.classList.add('hidden')
    if (resultEmpty) resultEmpty.classList.remove('hidden')
    if (resultEmpty)
      resultEmpty.textContent = selected
        ? '当前记录尚无分析结果。运行分析后，结果会显示在这里。'
        : '选择记录后查看对应分析结果。'
    return
  }
  host.classList.remove('hidden')
  host.classList.toggle(
    'is-running',
    state.status === 'running' || state.status === 'queued'
  )
  if (state.status === 'complete' && state.result) {
    lastAnalysis = state.result
    lastFailureReport = null
    if (currentView === 'processing') showAnalysis(lastAnalysis)
  } else if (state.status === 'failed' && state.failure) {
    lastAnalysis = null
    lastFailureReport = state.failure
    if (currentView === 'processing') showAnalysisFailure(lastFailureReport)
  } else {
    lastAnalysis = null
    lastFailureReport = null
    if (resultPanel) resultPanel.classList.add('hidden')
    if (resultEmpty) resultEmpty.classList.remove('hidden')
    if (resultEmpty)
      resultEmpty.textContent = '分析进行中；已完成的检查与阶段结果会逐步显示。'
  }
  renderICA(
    (lastAnalysis &&
      lastAnalysis.event_related &&
      lastAnalysis.event_related.ica) ||
      (lastFailureReport &&
        lastFailureReport.partial_result &&
        lastFailureReport.partial_result.event_related &&
        lastFailureReport.partial_result.event_related.ica)
  )
  renderRawEegAnnotations()
  var order = [
      'queued',
      'loading',
      'electrodes',
      'bad_channels',
      'filtering',
      'rereference',
      'ica',
      'epoching',
      'erp',
      'spectrum',
      'channels',
      'quality',
      'complete'
    ],
    labels = {
      queued: '排队',
      loading: '读取记录',
      electrodes: '电极定位',
      bad_channels: '坏导处理',
      filtering: '滤波',
      rereference: '重参考',
      ica: 'ICA分解与成分处理',
      epoching: '分段与坏段拒绝',
      erp: 'ERP 汇总',
      spectrum: '频谱摘要',
      channels: '通道汇总',
      quality: '质量摘要',
      complete: '完成'
    },
    current = order.indexOf(state.stage),
    finished = state.status === 'complete'
  var title = document.getElementById('analysisProgressTitle'),
    message = document.getElementById('analysisProgressMessage'),
    percent = document.getElementById('analysisProgressPercent'),
    bar = document.getElementById('analysisProgressBar')
  title.textContent =
    state.status === 'failed'
      ? '分析失败 · ' + (labels[state.stage] || state.stage || '未知阶段')
      : finished
      ? '分析完成'
      : state.status === 'running'
      ? '分析进行中 · ' + (labels[state.stage] || state.stage || '处理中')
      : '等待分析任务'
  message.textContent = state.message || ''
  var value = Math.max(0, Math.min(100, Number(state.progress) || 0))
  percent.textContent = value + '%'
  bar.style.width = value + '%'
  steps.innerHTML = order
    .filter(function (stage) {
      if (stage === 'ica') return can('processing.ica')
      if (stage === 'rereference') return can('processing.reference')
      if (stage === 'epoching' || stage === 'erp') return can('analysis.erp')
      if (stage === 'spectrum' || stage === 'channels') return can('analysis.psd') || can('analysis.bandpower')
      if (stage === 'quality') return can('quality.read')
      return stage !== 'queued'
    })
    .map(function (stage) {
      var index = order.indexOf(stage),
        done = finished || current > index,
        active = state.status === 'running' && state.stage === stage,
        failed = state.status === 'failed' && state.stage === stage
      return (
        '<li class="' +
        (done ? 'done' : active ? 'active' : failed ? 'failed' : '') +
        '">' +
        (done ? '✓' : active ? '◌' : failed ? '×' : '·') +
        ' ' +
        esc(labels[stage]) +
        '</li>'
      )
    })
    .join('')
}
function renderICA (report) {
  var host = document.getElementById('icaComponents'),
    meta = document.getElementById('icaMeta'),
    button = document.getElementById('icaApplyExclusions')
  if (!host) return
  if (!report || !report.components) {
    host.innerHTML = '<div class="empty">当前记录尚未完成 ICA 分解。</div>'
    meta.textContent = '运行分析后展示成分头皮图。'
    button.disabled = true
    return
  }
  var excluded = report.excluded_components || [],
    located = icaMapAvailable(report)
  meta.textContent =
    '方法：' +
    report.method +
    ' · 成分：' +
    report.component_count +
    ' · 拟合高通：' +
    report.fit_highpass_hz +
    ' Hz · 迭代：' +
    report.iterations +
    (excluded.length
      ? ' · 已排除：' +
        excluded
          .map(function (i) {
            return 'IC' + (i + 1)
          })
          .join(', ')
      : ' · 当前未排除成分') +
    (located ? '' : ' · 尚无标准头皮投影坐标，请重新运行分析或检查电极布局')
  host.innerHTML = '<div class="ica-shared-scale" role="img" aria-label="ICA 权重色阶，从左侧负值端紫蓝色经过零值绿色到右侧正值端红色"><strong>ICA 权重</strong><div class="ica-shared-scale-range"><i></i><span>−1</span><span>−0.5</span><span>0</span><span>+0.5</span><span>+1</span></div><small>各成分按自身最大绝对权重归一化</small></div>' + report.components
    .map(function (component) {
      return (
        '<article class="ica-component-card" role="button" tabindex="0" onclick="openICAComponent(' +
        component.index +
        ')" onkeydown="if(event.key===\'Enter\'){event.preventDefault();openICAComponent(' +
        component.index +
        ')}"><div class="ica-component-heading"><strong>IC ' +
        (component.index + 1) +
        '</strong><label><input type="checkbox" class="ica-exclude-choice" value="' +
        component.index +
        '" ' +
        (excluded.includes(component.index) ? 'checked' : '') +
        '> 排除</label></div><canvas class="ica-topomap" data-ica-index="' +
        component.index +
        '" width="180" height="180"></canvas><small title="该比例为此 ICA 成分激活序列的方差占所有成分激活序列方差总和的比例，不代表成分重要性排序。">源方差占比 ' +
        Number(component.variance_percent).toFixed(2) +
        '%</small></article>'
      )
    })
    .join('')
  host.querySelectorAll('.ica-exclude-choice').forEach(function (input) {
    input.addEventListener('click', function (event) {
      event.stopPropagation()
    })
    input.addEventListener('change', function () {
      var current = Array.from(
        host.querySelectorAll('.ica-exclude-choice:checked')
      )
        .map(function (el) {
          return Number(el.value)
        })
        .sort(function (a, b) {
          return a - b
        })
      button.disabled =
        JSON.stringify(current) ===
        JSON.stringify(
          excluded.slice().sort(function (a, b) {
            return a - b
          })
        )
    })
  })
  report.components.forEach(function (component) {
    drawICATopomap(
      host.querySelector('[data-ica-index="' + component.index + '"]'),
      component.weights,
      located
    )
  })
  button.disabled = true
}
function openICAComponent (index) {
  var report =
    lastAnalysis && lastAnalysis.event_related && lastAnalysis.event_related.ica
  if (!report) return
  var component = (report.components || []).find(function (item) {
    return item.index === Number(index)
  })
  if (!component) return
  document.getElementById('icaDetailTitle').textContent =
    'IC ' + (component.index + 1) + ' · 成分详情'
  document.getElementById('icaDetailMeta').textContent =
    '源方差占比 ' +
    Number(component.variance_percent).toFixed(2) +
    '% · ' +
    (component.activity_epochs || []).length +
    ' 个事件试次 · ' +
    report.method
  drawICATopomap(
    document.getElementById('icaDetailMap'),
    component.weights,
    icaMapAvailable(report, component.weights)
  )
  drawICAActivity(document.getElementById('icaDetailActivity'), component)
  drawICAPSD(document.getElementById('icaDetailPSD'), component.psd, report.components)
  document.getElementById('icaComponentDialog').showModal()
}
function closeICAComponent () {
  document.getElementById('icaComponentDialog').close()
}
function drawICAActivity (canvas, component) {
  var g = canvas.getContext('2d'),
    w = canvas.width,
    h = canvas.height,
    epochs = component.activity_epochs || [],
    times = component.activity_times_seconds || []
  g.clearRect(0, 0, w, h)
  g.fillStyle = '#687184'
  g.font = '13px sans-serif'
  if (!epochs.length) {
    g.fillText('没有落在当前分段范围内的事件试次', 18, 35)
    return
  }
  // EEGLAB-style per-component scaling: each IC uses its own symmetric
  // activation range, so its trial activity remains visually legible.
  var amplitudeLimit = Math.max.apply(null, epochs.reduce(function (all, row) {
    return all.concat(row.map(function (value) { return Math.abs(Number(value) || 0) }))
  }, []).filter(Number.isFinite)) || 1
  var left = 54,
    top = 28,
    colorbarW = 18,
    colorbarGap = 42,
    plotW = w - left - colorbarW - colorbarGap,
    heatH = Math.round(h * 0.66),
    meanTop = heatH + 34,
    meanH = h - meanTop - 36,
    cellW = plotW / (times.length || 1),
    cellH = heatH / epochs.length,
    palette = [[48,24,100],[46,75,218],[38,174,239],[26,222,181],[72,239,75],[179,245,54],[250,225,48],[255,139,32],[166,0,0]]
  epochs.forEach(function (row, ri) {
    row.forEach(function (v, ci) {
      var t = Math.max(0, Math.min(1, (Number(v) / amplitudeLimit + 1) / 2)),
        colorPos = t * (palette.length - 1),
        stop = Math.min(palette.length - 2, Math.floor(colorPos)),
        blend = colorPos - stop,
        a = palette[stop], b = palette[stop + 1]
      g.fillStyle = 'rgb(' + [0,1,2].map(function (channel) { return Math.round(a[channel] + (b[channel] - a[channel]) * blend) }).join(',') + ')'
      g.fillRect(
        left + ci * cellW,
        top + ri * cellH,
        Math.ceil(cellW),
        Math.ceil(cellH)
      )
    })
  })
  g.strokeStyle = '#687184'
  g.beginPath()
  g.moveTo(left, top + heatH + 5)
  g.lineTo(left + plotW, top + heatH + 5)
  g.stroke()
  g.fillStyle = '#687184'
  g.fillText('试次', 8, top + heatH / 2)
  g.fillText(String(epochs.length), 15, top + 10)
  g.fillText('1', 38, top + heatH - 2)
  var zeroX = left + plotW * ((0 - times[0]) / (times[times.length - 1] - times[0] || 1))
  g.strokeStyle = '#151515'; g.lineWidth = 2
  g.beginPath(); g.moveTo(zeroX, top); g.lineTo(zeroX, top + heatH); g.stroke()
  // Display this component's own symmetric scale; colors are not absolute
  // amplitude comparisons between different ICs.
  var barX = left + plotW + 12, barY = top, barH = heatH
  var gradient = g.createLinearGradient(0, barY + barH, 0, barY)
  palette.forEach(function (rgb, index) { gradient.addColorStop(index / (palette.length - 1), 'rgb(' + rgb.join(',') + ')') })
  g.fillStyle = gradient; g.fillRect(barX, barY, colorbarW, barH)
  g.fillStyle = '#687184'; g.font = '11px sans-serif'
  g.fillText(amplitudeLimit.toPrecision(3), barX + colorbarW + 4, barY + 9)
  g.fillText('0', barX + colorbarW + 4, barY + barH / 2 + 4)
  g.fillText((-amplitudeLimit).toPrecision(3), barX + colorbarW + 4, barY + barH)
  // Trial mean trace, like EEGLAB's lower activity panel.
  var mean = times.map(function (_, ci) {
    return epochs.reduce(function (sum, row) { return sum + (Number(row[ci]) || 0) }, 0) / epochs.length
  }), meanPeak = Math.max.apply(null, mean.map(Math.abs)) || 1
  g.strokeStyle = '#1616e8'; g.lineWidth = 2; g.beginPath()
  mean.forEach(function (value, index) {
    var px = left + index / Math.max(1, mean.length - 1) * plotW,
      py = meanTop + meanH / 2 - value / meanPeak * (meanH * 0.42)
    if (!index) g.moveTo(px, py); else g.lineTo(px, py)
  })
  g.stroke(); g.strokeStyle = '#333'; g.lineWidth = 1
  g.beginPath(); g.moveTo(left, meanTop + meanH / 2); g.lineTo(left + plotW, meanTop + meanH / 2); g.stroke()
  g.fillStyle = '#687184'; g.font = '12px sans-serif'
  g.fillText(meanPeak.toPrecision(2), 8, meanTop + 8)
  g.fillText((-meanPeak).toPrecision(2), 4, meanTop + meanH)
  g.fillText((times[0] * 1000).toFixed(0) + ' ms', left, h - 8)
  g.fillText('0 ms', zeroX - 12, h - 8)
  g.fillText((times[times.length - 1] * 1000).toFixed(0) + ' ms', left + plotW - 45, h - 8)
}
function drawICAPSD (canvas, psd, components) {
  var g = canvas.getContext('2d'),
    w = canvas.width,
    h = canvas.height
  g.clearRect(0, 0, w, h)
  if (!psd || !psd.frequencies_hz || !psd.power) {
    g.fillText('无功率谱数据', 20, 30)
    return
  }
  var x = psd.frequencies_hz,
    y = psd.power,
    maxF = Math.min(50, x[x.length - 1]),
    valid = x
      .map(function (f, i) {
        return { f: f, p: y[i] }
      })
      .filter(function (d) {
        return d.f > 0 && d.f <= maxF && d.p > 0
      }),
    left = 56,
    top = 16,
    pw = w - left - 18,
    ph = h - 50,
    allDb = (components || []).reduce(function (all, item) {
      var freqs = item.psd && item.psd.frequencies_hz || [], powers = item.psd && item.psd.power || []
      return all.concat(powers.filter(function (power, index) { return power > 0 && freqs[index] > 0 && freqs[index] <= maxF }).map(function (power) { return 10 * Math.log10(power) }))
    }, []),
    minP = allDb.length ? Math.min.apply(null, allDb) : Math.min.apply(null, valid.map(function (d) { return 10 * Math.log10(d.p) })),
    maxP = allDb.length ? Math.max.apply(null, allDb) : Math.max.apply(null, valid.map(function (d) { return 10 * Math.log10(d.p) }) )
  g.strokeStyle = '#d9dce5'
  g.fillStyle = '#6b7280'
  g.font = '12px sans-serif'
  for (var i = 0; i <= 4; i++) {
    var yy = top + (ph * i) / 4
    g.beginPath()
    g.moveTo(left, yy)
    g.lineTo(left + pw, yy)
    g.stroke()
    g.fillText((maxP - ((maxP - minP) * i) / 4).toFixed(0) + ' dB', 4, yy + 4)
  }
  g.beginPath()
  valid.forEach(function (d, i) {
    var px = left + (d.f / maxF) * pw,
      py = top + ((maxP - 10 * Math.log10(d.p)) / (maxP - minP || 1)) * ph
    i ? g.lineTo(px, py) : g.moveTo(px, py)
  })
  g.strokeStyle = '#e32620'
  g.lineWidth = 2
  g.stroke()
  g.fillStyle = '#6b7280'
  g.fillText('0 Hz', left, h - 8)
  g.fillText(maxF.toFixed(0) + ' Hz', left + pw - 28, h - 8)
}
// Textbook 10/20 scalp layout in normalized head space (Cz at 0,0; nose up).
// The midline follows the nasion–inion line; left/right rows follow the
// coronal line, with the outer 10% ring kept near the scalp outline.
var ICA_1020_POSITIONS = {
  Fpz: [0, 0.84], Fp1: [-0.28, 0.79], Fp2: [0.28, 0.79],
  F7: [-0.78, 0.38], F3: [-0.39, 0.36], Fz: [0, 0.36], F4: [0.39, 0.36], F8: [0.78, 0.38],
  T3: [-0.88, 0], C3: [-0.44, 0], Cz: [0, 0], C4: [0.44, 0], T4: [0.88, 0],
  T5: [-0.78, -0.4], P3: [-0.39, -0.38], Pz: [0, -0.38], P4: [0.39, -0.38], T6: [0.78, -0.4],
  O1: [-0.27, -0.79], Oz: [0, -0.87], O2: [0.27, -0.79],
  AF7: [-0.66, 0.58], AF3: [-0.34, 0.59], AFz: [0, 0.62], AF4: [0.34, 0.59], AF8: [0.66, 0.58],
  F5: [-0.58, 0.37], F1: [-0.19, 0.37], F2: [0.19, 0.37], F6: [0.58, 0.37],
  FT7: [-0.84, 0.2], FC5: [-0.64, 0.19], FC3: [-0.38, 0.18], FC1: [-0.19, 0.18],
  FCz: [0, 0.18], FC2: [0.19, 0.18], FC4: [0.38, 0.18], FC6: [0.64, 0.19], FT8: [0.84, 0.2],
  C5: [-0.64, 0], C1: [-0.2, 0], C2: [0.2, 0], C6: [0.64, 0],
  TP7: [-0.84, -0.2], CP5: [-0.64, -0.19], CP3: [-0.38, -0.18], CP1: [-0.19, -0.18],
  CPz: [0, -0.18], CP2: [0.19, -0.18], CP4: [0.38, -0.18], CP6: [0.64, -0.19], TP8: [0.84, -0.2],
  P5: [-0.58, -0.38], P1: [-0.19, -0.37], P2: [0.19, -0.37], P6: [0.58, -0.38],
  PO7: [-0.66, -0.58], PO3: [-0.34, -0.59], POz: [0, -0.62], PO4: [0.34, -0.59], PO8: [0.66, -0.58],
  I1: [-0.24, -0.88], I2: [0.24, -0.88], Iz: [0, -0.93]
}
// Modern 10/10 names corresponding to the older 10/20 temporal labels.
// Auricular references (A1/A2, M1/M2) are deliberately not scalp locations.
var ICA_CHANNEL_ALIASES = { T7: 'T3', T8: 'T4', P7: 'T5', P8: 'T6' }
function canonicalICAChannel (name) {
  var clean = String(name || '').trim().replace(/^(EEG|ECG|EMG|EOG)[\s-]+/i, '')
  clean = clean.replace(/-(LE|REF|AVG|A1|A2|CZ|M1|M2)$/i, '')
  var canonical = Object.keys(ICA_1020_POSITIONS).find(function (key) { return key.toUpperCase() === clean.toUpperCase() })
  if (canonical) return ICA_1020_POSITIONS[canonical]
  var alias = Object.keys(ICA_CHANNEL_ALIASES).find(function (key) { return key.toUpperCase() === clean.toUpperCase() })
  return alias ? ICA_1020_POSITIONS[ICA_CHANNEL_ALIASES[alias]] : null
}
function icaMapAvailable (report, weights) {
  if (report && report.topomap_projection) return true
  var maps = weights ? [weights] : ((report && report.components) || []).map(function (item) { return item.weights || [] })
  return maps.some(function (list) {
    return list.filter(function (item) { return canonicalICAChannel(item.channel) }).length >= 3
  })
}
function drawICATopomap (canvas, weights, available) {
  if (!canvas) return
  var g = canvas.getContext('2d'),
    w = canvas.width,
    h = canvas.height,
    cx = w / 2,
    cy = h / 2,
    r = Math.min(w, h) * 0.39
  g.clearRect(0, 0, w, h)
  if (!available) {
    g.fillStyle = '#776f81'
    g.textAlign = 'center'
    g.font = Math.max(10, Math.round(w / 16)) + 'px sans-serif'
    g.fillText('需重新分析生成标准定位', cx, cy)
    return
  }

  // Prefer the channel-name positions from the published 10/20 layout. For
  // channels outside this table, use MNE's projected file/montage location.
  var points = (weights || []).reduce(function (result, item) {
    var standard = canonicalICAChannel(item.channel),
      position = item.topomap_position || [],
      x = standard ? standard[0] : Number(position[0]) * 2 - 1,
      y = standard ? standard[1] : Number(position[1]) * 2 - 1,
      value = Number(item.value),
      norm = Math.hypot(x, y)
    if ((!standard && position.length < 2) || !Number.isFinite(norm) || !Number.isFinite(value)) return result
    result.push({
      x: x,
      y: y,
      value: value,
      name: item.channel,
      px: cx + x * r,
      py: cy - y * r
    })
    return result
  }, [])
  if (points.length < 3) {
    g.fillStyle = '#776f81'
    g.textAlign = 'center'
    g.fillText('坐标不足', cx, cy)
    return
  }
  // Scale the complete layout uniformly to the scalp perimeter. This keeps
  // horizontal/vertical proportions while avoiding MNE's panel-layout margin.
  var maxRadius = Math.max.apply(null, points.map(function (point) {
    return Math.hypot(point.x, point.y)
  }))
  if (!Number.isFinite(maxRadius) || maxRadius < 1e-6) {
    g.fillStyle = '#776f81'
    g.textAlign = 'center'
    g.fillText('坐标无法映射到头皮圆', cx, cy)
    return
  }
  var scalpScale = 0.9 / maxRadius
  points.forEach(function (point) {
    point.x *= scalpScale
    point.y *= scalpScale
    point.px = cx + point.x * r
    point.py = cy - point.y * r
  })

  // Thin-plate spline interpolation over MNE's projected sensor positions.
  // Affine terms preserve broad spatial gradients while the radial basis
  // honors each signed ICA weight at its electrode.
  function splineKernel (squaredDistance) {
    return squaredDistance > 1e-12 ? squaredDistance * Math.log(squaredDistance) : 0
  }
  function solveSystem (matrix, vector) {
    var n = vector.length
    for (var col = 0; col < n; col++) {
      var pivot = col
      for (var row = col + 1; row < n; row++)
        if (Math.abs(matrix[row][col]) > Math.abs(matrix[pivot][col])) pivot = row
      if (Math.abs(matrix[pivot][col]) < 1e-12) return null
      var swapRow = matrix[col]; matrix[col] = matrix[pivot]; matrix[pivot] = swapRow
      var swapValue = vector[col]; vector[col] = vector[pivot]; vector[pivot] = swapValue
      var divisor = matrix[col][col]
      for (var j = col; j < n; j++) matrix[col][j] /= divisor
      vector[col] /= divisor
      for (var other = 0; other < n; other++) {
        if (other === col) continue
        var factor = matrix[other][col]
        if (!factor) continue
        for (var k = col; k < n; k++) matrix[other][k] -= factor * matrix[col][k]
        vector[other] -= factor * vector[col]
      }
    }
    return vector
  }
  var maxValue = Math.max.apply(null, points.map(function (p) { return Math.abs(p.value) })) || 1,
    n = points.length,
    matrix = Array.from({ length: n + 3 }, function () { return Array(n + 3).fill(0) }),
    target = points.map(function (p) { return p.value / maxValue }).concat([0, 0, 0])
  for (var row = 0; row < n; row++) {
    for (var col = 0; col < n; col++) {
      var dx = points[row].x - points[col].x,
        dy = points[row].y - points[col].y
      matrix[row][col] = splineKernel(dx * dx + dy * dy) + (row === col ? 1e-8 : 0)
    }
    matrix[row][n] = 1
    matrix[row][n + 1] = points[row].x
    matrix[row][n + 2] = points[row].y
    matrix[n][row] = 1
    matrix[n + 1][row] = points[row].x
    matrix[n + 2][row] = points[row].y
  }
  var coefficients = solveSystem(matrix, target)
  if (!coefficients) {
    g.fillStyle = '#776f81'
    g.textAlign = 'center'
    g.fillText('电极坐标无法稳定插值', cx, cy)
    return
  }

  var baseRes = Math.max(112, Math.min(176, Math.round(r * 1.8))),
    ss = 2,
    res = baseRes * ss,
    values = new Float32Array(baseRes * baseRes),
    image = g.createImageData(res, res)
  function interpolateAt (nx, ny) {
      var field = coefficients[n] + coefficients[n + 1] * nx + coefficients[n + 2] * ny
      for (var pointIndex = 0; pointIndex < n; pointIndex++) {
        var point = points[pointIndex],
          dx = nx - point.x,
          dy = ny - point.y
        field += coefficients[pointIndex] * splineKernel(dx * dx + dy * dy)
      }
      return Math.max(-1, Math.min(1, field))
  }
  // Keep a lower-resolution signed field for contour extraction; supersample
  // the colour field 2x before applying a Gaussian blur, as in squiggly-main.
  for (var by = 0; by < baseRes; by++)
    for (var bx = 0; bx < baseRes; bx++) {
      var bnx = (bx / (baseRes - 1)) * 2 - 1,
        bny = (by / (baseRes - 1)) * 2 - 1
      if (Math.hypot(bnx, bny) <= 1)
        values[by * baseRes + bx] = interpolateAt(bnx, bny)
    }
  for (var py = 0; py < res; py++)
    for (var px = 0; px < res; px++) {
      var nx = (px / (res - 1)) * 2 - 1,
        ny = (py / (res - 1)) * 2 - 1,
        field = interpolateAt(nx, ny),
        base = (py * res + px) * 4,
        neutralized = Math.round((field + 1) * 127.5)
      image.data[base] = neutralized
      image.data[base + 1] = neutralized
      image.data[base + 2] = neutralized
      image.data[base + 3] = 255
    }
  var temp = document.createElement('canvas')
  temp.width = res
  temp.height = res
  var tempContext = temp.getContext('2d')
  tempContext.putImageData(image, 0, 0)
  var blurred = document.createElement('canvas')
  blurred.width = res
  blurred.height = res
  var blurContext = blurred.getContext('2d')
  // Diverging rainbow ramp based on the requested reference. ICA maps are
  // signed: the negative endpoint is purple, zero is green, and positive is red.
  var colorStops = [
    [48, 24, 100], [46, 75, 218], [38, 174, 239], [26, 222, 181], [72, 239, 75],
    [179, 245, 54], [250, 225, 48], [255, 139, 32], [166, 0, 0]
  ]
  blurContext.filter = 'blur(' + (8 * (w / 160) * (res / (2 * r))) + 'px)'
  blurContext.drawImage(temp, 0, 0)
  blurContext.filter = 'none'
  var blurredImage = blurContext.getImageData(0, 0, res, res),
    blurredData = blurredImage.data
  for (var colorIndex = 0; colorIndex < blurredData.length; colorIndex += 4) {
    var colorT = blurredData[colorIndex] / 255,
      colorPos = colorT * (colorStops.length - 1),
      colorStop = Math.min(colorStops.length - 2, Math.floor(colorPos)),
      colorMix = colorPos - colorStop,
      colorA = colorStops[colorStop],
      colorB = colorStops[colorStop + 1]
    blurredData[colorIndex] = Math.round(colorA[0] + (colorB[0] - colorA[0]) * colorMix)
    blurredData[colorIndex + 1] = Math.round(colorA[1] + (colorB[1] - colorA[1]) * colorMix)
    blurredData[colorIndex + 2] = Math.round(colorA[2] + (colorB[2] - colorA[2]) * colorMix)
    blurredData[colorIndex + 3] = 255
  }
  tempContext.putImageData(blurredImage, 0, 0)
  g.save()
  g.beginPath()
  g.arc(cx, cy, r, 0, Math.PI * 2)
  g.clip()
  g.imageSmoothingEnabled = true
  g.imageSmoothingQuality = 'high'
  g.drawImage(temp, cx - r, cy - r, r * 2, r * 2)

  // Light isolines make the spatial gradient easier to read at card size.
  var levels = [-0.6, -0.3, 0, 0.3, 0.6]
  g.strokeStyle = 'rgba(38, 44, 58, .32)'
  g.lineWidth = Math.max(0.55, w / 300)
  levels.forEach(function (level) {
    g.beginPath()
    for (var row = 0; row < baseRes - 1; row++)
      for (var col = 0; col < baseRes - 1; col++) {
        var ids = [row * baseRes + col, row * baseRes + col + 1, (row + 1) * baseRes + col + 1, (row + 1) * baseRes + col],
          coords = [[col, row], [col + 1, row], [col + 1, row + 1], [col, row + 1]],
          crossings = []
        for (var edge = 0; edge < 4; edge++) {
          var next = (edge + 1) % 4,
            va = values[ids[edge]],
            vb = values[ids[next]]
          if ((va < level && vb >= level) || (vb < level && va >= level)) {
            var ratio = (level - va) / (vb - va)
            crossings.push([coords[edge][0] + (coords[next][0] - coords[edge][0]) * ratio,
              coords[edge][1] + (coords[next][1] - coords[edge][1]) * ratio])
          }
        }
        for (var pair = 0; pair + 1 < crossings.length; pair += 2) {
          g.moveTo(cx - r + crossings[pair][0] / (baseRes - 1) * r * 2,
            cy - r + crossings[pair][1] / (baseRes - 1) * r * 2)
          g.lineTo(cx - r + crossings[pair + 1][0] / (baseRes - 1) * r * 2,
            cy - r + crossings[pair + 1][1] / (baseRes - 1) * r * 2)
        }
      }
    g.stroke()
  })
  g.restore()

  g.strokeStyle = '#46505d'
  g.lineWidth = Math.max(1.35, w / 100)
  g.beginPath()
  g.arc(cx, cy, r, 0, Math.PI * 2)
  g.stroke()
  // Nose and ears provide clear orientation without competing with the map.
  g.beginPath()
  g.moveTo(cx - r * 0.11, cy - r * 0.98)
  g.lineTo(cx, cy - r * 1.15)
  g.lineTo(cx + r * 0.11, cy - r * 0.98)
  g.moveTo(cx - r * 0.98, cy - r * 0.12)
  g.quadraticCurveTo(cx - r * 1.12, cy, cx - r * 0.98, cy + r * 0.12)
  g.moveTo(cx + r * 0.98, cy - r * 0.12)
  g.quadraticCurveTo(cx + r * 1.12, cy, cx + r * 0.98, cy + r * 0.12)
  g.stroke()
  points.forEach(function (p) {
    g.beginPath()
    g.fillStyle = 'rgba(255,255,255,.82)'
    g.arc(p.px, p.py, Math.max(2.2, w / 75), 0, Math.PI * 2)
    g.fill()
    g.beginPath()
    g.fillStyle = '#263446'
    g.arc(p.px, p.py, Math.max(1.15, w / 145), 0, Math.PI * 2)
    g.fill()
  })
}
function applyICAExclusions () {
  var selectedComponents = Array.from(
    document.querySelectorAll('#icaComponents .ica-exclude-choice:checked')
  ).map(function (input) {
    return Number(input.value)
  })
  analyze(selectedComponents)
}
function fileRows (list) {
  if (!list.length)
    return '<div class="empty">暂无匹配记录。可导入 CSV、EDF/BDF/GDF、BrainVision、EEGLAB 等常见 EEG 格式。</div>'
  return (
    '<table><thead><tr><th class="file-select-heading">选择</th><th>记录名称</th><th>采样率</th><th>通道</th><th>单位</th><th>记录时长</th><th>导入日期</th><th>状态</th><th>操作</th></tr></thead><tbody>' +
    list
      .map(function (f) {
        var m = f.metadata,
          hasLinkedEvents = !!f.has_linked_events,
          hasValidatedEventMarks = !!f.has_validated_event_marks
        return (
          '<tr class="' +
          (eventSelectedId == f.id ? 'selected' : '') +
          '" onclick="toggleEventRecord(' + f.id + ',event)"><td class="file-select-cell"><input type="checkbox" class="record-select-checkbox" aria-label="选择 ' + esc(f.name) + ' 用于事件关联" ' +
          (eventSelectedId == f.id ? 'checked' : '') +
          ' onclick="toggleEventRecord(' + f.id + ',event)"></td><td><b>' +
          esc(f.name) +
          '</b><div class="project-meta">' +
          (f.assignment ? esc([f.assignment.subject,f.assignment.session,f.assignment.batch].join(' / ')) : '待归属') +
          '</div></td><td>' +
          f.rate +
          ' Hz</td><td>' +
          (m.channels || []).length +
          '</td><td>' +
          esc(f.units) +
          '</td><td>' +
          (m.duration_seconds || 0).toFixed(2) +
          ' s</td><td>' +
          new Date(f.created * 1000).toLocaleDateString() +
          '</td><td class="record-status-cell"><span class="status ' + (f.validated === false ? 'warn' : 'good') + '">' + (f.validated === false ? '未校验' : '已校验') + '</span><span class="status ' + (hasLinkedEvents ? 'good' : 'warn') + '">' + esc(({pending:'待确认',notes:'仅非实验标注',confirmed:'已采用',error:'解析异常',none:'无事件'})[f.event_status] || '待检查') + (f.event_count == null ? '' : ' · '+Number(f.event_count)) + '</span><span class="status ' + (hasValidatedEventMarks ? 'good' : 'warn') + '">' + (hasValidatedEventMarks ? '事件标记已校验' : '事件标记未校验') + '</span></td><td class="record-action-cell"><button class="detail-action process-action" onclick="openDataPreprocessing(' + f.id + ',event)">数据处理</button><button class="detail-action" onclick="openFileDetail(' + f.id + ',event)">查看详情</button>' +
          (can('event.manage') ? '<button class="detail-action" onclick="manageRecord(' + f.id + ',event)">管理事件</button>' : '') +
          (reportsUI.generate() ? '<button class="detail-action" data-generate-file="' + f.id + '">生成报告</button>' : '') + '</td></tr>'
        )
      })
      .join('') +
    '</tbody></table></div>'
  )
}
function renderFiles () {
  if (!can('recording.read')) return
  var q = ((search && search.value) || '').toLowerCase(),
    fid = folderFilter && folderFilter.value
  var list = files.filter(function (f) {
    var m = f.metadata || {}
    return (
      (!fid || String(f.folder) === fid) &&
      (!q ||
        (f.name + ' ' + (m.channels || []).join(' ')).toLowerCase().includes(q))
    )
  })
  var pageCount = Math.max(1, Math.ceil(list.length / recordingsPageSize))
  recordingsPage = Math.min(recordingsPage, pageCount)
  var start = (recordingsPage - 1) * recordingsPageSize
  fileTable.innerHTML = fileRows(list.slice(start, start + recordingsPageSize))
  if (!can('event.manage')) {
    fileTable.querySelectorAll('.file-select-cell, .file-select-heading').forEach(el => el.remove())
    fileTable.querySelectorAll('tr[onclick]').forEach(el => { el.removeAttribute('onclick'); el.style.cursor = 'default' })
  }
  if (!can('processing.read')) fileTable.querySelectorAll('.process-action').forEach(el => el.remove())
  var pager = document.getElementById('recordingsPagination')
  if (pager) pager.innerHTML = list.length
    ? renderPaginationMarkup(recordingsPage, pageCount, recordingsPageSize, list.length)
    : ''
}
function resetRecordingsPage () { recordingsPage = 1; renderFiles() }
function changeRecordingsPage (delta) { recordingsPage = Math.max(1, recordingsPage + delta); renderFiles() }
function changeRecordingsPageTo (page) {
  var count = Math.max(1, Math.ceil(filteredRecordingCount() / recordingsPageSize))
  recordingsPage = Math.max(1, Math.min(count, Number(page) || 1))
  renderFiles()
}
function changeRecordingsPageSize (size) {
  recordingsPageSize = [10, 20, 50].includes(Number(size)) ? Number(size) : 10
  recordingsPage = 1
  renderFiles()
}
function jumpRecordingsPage () {
  var input = document.getElementById('recordingsPageJump')
  if (input) changeRecordingsPageTo(input.value)
}
function filteredRecordingCount () {
  var q = ((search && search.value) || '').toLowerCase(), fid = folderFilter && folderFilter.value
  return files.filter(function (f) {
    var m = f.metadata || {}
    return (!fid || String(f.folder) === fid) && (!q || (f.name + ' ' + (m.channels || []).join(' ')).toLowerCase().includes(q))
  }).length
}
function renderPaginationMarkup (current, pageCount, pageSize, total) {
  var pages = []
  if (pageCount <= 7) {
    for (var i = 1; i <= pageCount; i++) pages.push(i)
  } else if (current <= 4) {
    for (var first = 1; first <= 5; first++) pages.push(first)
    pages.push('…', pageCount)
  } else if (current >= pageCount - 3) {
    pages.push(1, '…')
    for (var last = pageCount - 4; last <= pageCount; last++) pages.push(last)
  } else {
    pages.push(1)
    pages.push('…', current - 1, current, current + 1, '…', pageCount)
  }
  return '<div class="pagination-pages"><button class="pagination-arrow" aria-label="上一页" ' + (current <= 1 ? 'disabled' : '') + ' onclick="changeRecordingsPage(-1)">‹</button>' + pages.map(function (page) {
    return page === '…' ? '<span class="pagination-ellipsis" aria-hidden="true">…</span>' : '<button class="pagination-page ' + (page === current ? 'active' : '') + '" aria-label="第 ' + page + ' 页" ' + (page === current ? 'aria-current="page"' : '') + ' onclick="changeRecordingsPageTo(' + page + ')">' + page + '</button>'
  }).join('') + '<button class="pagination-arrow" aria-label="下一页" ' + (current >= pageCount ? 'disabled' : '') + ' onclick="changeRecordingsPage(1)">›</button></div><div class="pagination-tools"><label class="pagination-size-label"><select aria-label="每页条数" onchange="changeRecordingsPageSize(this.value)"><option value="10" ' + (pageSize === 10 ? 'selected' : '') + '>10 条/页</option><option value="20" ' + (pageSize === 20 ? 'selected' : '') + '>20 条/页</option><option value="50" ' + (pageSize === 50 ? 'selected' : '') + '>50 条/页</option></select></label><label class="pagination-jump-label" for="recordingsPageJump">跳至</label><input id="recordingsPageJump" class="pagination-jump" type="number" min="1" max="' + pageCount + '" value="' + current + '" aria-label="跳转到页码" onchange="jumpRecordingsPage()" onkeydown="if(event.key===\'Enter\')jumpRecordingsPage()"><span>页</span></div><span class="pagination-count">共 <span class="pagination-count-num">' + total + '</span> 条记录</span>'
}
function toggleEventRecord (id, event) {
  if (event?.target.closest('[data-generate-file]')) return
  if (!can('event.manage')) return
  if (event) event.stopPropagation()
  eventSelectedId = Number(eventSelectedId) === Number(id) ? null : Number(id)
  eventMsg.classList.add('hidden')
  renderFiles()
  loadEventAssociation(eventSelectedId)
}
function openFileDetail (id, event) {
  if (event) event.stopPropagation()
  navigateFile(id)
}
function openDataPreprocessing (id, event) {
  if (event) event.stopPropagation()
  selected = Number(id)
  navigateTo('processing')
}
function loadEventAssociation (id) {
  eventRows.disabled = false
  var requestId = ++eventAssociationRequest
  id = id == null ? null : Number(id)
  var info = document.getElementById('eventSelectionInfo'), source = document.getElementById('eventSourceInfo'), drop = document.getElementById('eventFileDropzone'), form = document.getElementById('eventForm'), listPanel = document.getElementById('eventListPanel')
  eventMsg.classList.add('hidden')
  form.classList.add('hidden'); drop.classList.add('hidden'); eventRows.value = ''; eventConfirmed.checked = false; eventOffset.value = '0'
  if (listPanel) listPanel.classList.add('hidden')
  if (!id) { eventFile.value = ''; info.textContent = '请在脑电数据列表前勾选一条记录。选择框外观为复选框，但同一时间只允许选择一条。'; source.textContent = '选中记录后会先检查文件内及已有的事件标记。'; return }
  eventFile.value = String(id); info.textContent = '已选择：' + fileName(id) + '。同一时间只关联一条 EEG 记录。'; source.textContent = '正在检查 EEG 文件内及已有的事件标记…'
  var fileInput = document.getElementById('eventSourceFile'), fileSummary = document.getElementById('eventFileSummary')
  if (fileInput) fileInput.value = ''
  if (fileSummary) fileSummary.textContent = '尚未选择事件文件'
  api('/api/files/' + id + '/events').then(function (data) {
    const valid = () => requestId === eventAssociationRequest && Number(eventSelectedId) === id
    if (!valid()) return
    if (data.warnings?.length) {
      const retry = document.createElement('button')
      retry.textContent = '重新读取'
      retry.onclick = () => loadEventAssociation(id)
      info.append(retry)
    }
    eventCacheByFile[id] = data
    manageEvents(id, data, api, async () => {
      delete eventCacheByFile[id]
      lastDetail = null
      appliedTasks.delete(id)
      delete eventModes[id]
      try { await refresh() } finally {
        if (valid()) {
          if (currentView === 'recording') loadRecordingDetails(id)
          loadEventAssociation(id)
        }
      }
    }, () => {
      appliedTasks.delete(id)
      eventModes[id] = 'continuous'
      openDataPreprocessing(id)
    }, valid, () => {
      toggleEventRecord(id)
      if (currentView === 'recording') navigateTo('recordings')
    })
  }).catch(error => {
    if (requestId !== eventAssociationRequest) return
    source.textContent = '读取失败，' + error.message
    const retry = document.createElement('button')
    retry.textContent = '重新读取'
    retry.onclick = () => loadEventAssociation(id)
    source.append(retry)
  })
}
function manageRecord (id, event) {
  event?.stopPropagation()
  if (!can('event.manage')) return
  eventSelectedId = Number(id)
  if (currentView === 'recording' && resolveRoute().fileId === eventSelectedId) {
    document.getElementById('detailEventManager').append(document.getElementById('eventAssociationPanel'))
  } else {
    navigateTo('recordings')
  }
  renderFiles()
  loadEventAssociation(id)
  requestAnimationFrame(() => document.getElementById('eventAssociationPanel').scrollIntoView({block:'start'}))
}
async function readEventSourceFile (file) {
  if (!file || !eventSelectedId) { showMsg('eventMsg', '请先选择一条 EEG 记录，再选择事件文件。', true); return }
  var recordId = Number(eventSelectedId)
  var requestId = eventAssociationRequest, importId = ++eventImportRequest
  var summary = document.getElementById('eventFileSummary')
  eventRows.disabled = true
  eventRows.value = ''
  eventRows.dispatchEvent(new Event('input',{bubbles:true}))
  summary.textContent = '正在读取 ' + file.name + '…'
  try {
    var items = []
    var isBdf = /\.bdf$/i.test(file.name)
    if (isBdf) {
      var formData = new FormData()
      formData.append('event_file', file, file.name)
      var imported = await api('/api/files/' + recordId + '/events/import', { method: 'POST', body: formData })
      if (Number(eventSelectedId) !== recordId || requestId !== eventAssociationRequest || importId !== eventImportRequest) return
      items = (imported.events || []).map(function (item) {
        if (/[\r\n,]/.test(item.label)) throw new Error('标注中包含换行或逗号，请核对后手动录入。')
        return [Number(item.onset_seconds), String(item.label || ''), item.duration_seconds ?? ''].join(',')
      })
      if (!items.length) throw new Error('BDF 事件文件中未找到可导入的标注。')
      summary.textContent = file.name + ' · 已读取 ' + items.length + ' 条 BDF+ 事件标记；请确认偏移后校验关联。'
    } else {
      var text = (await file.text()).replace(/^\uFEFF/, ''), lines = text.split(/\r?\n/).filter(function (line) { return line.trim() })
      if (Number(eventSelectedId) !== recordId || requestId !== eventAssociationRequest || importId !== eventImportRequest) return
      if (!lines.length) throw new Error('事件文件为空')
      var delimiter = lines[0].includes('\t') ? '\t' : lines[0].includes(';') && !lines[0].includes(',') ? ';' : ','
      lines.forEach(function (line, index) {
        var columns = line.split(delimiter).map(function (value) { return value.trim().replace(/^"|"$/g, '') })
        if (index === 0 && /^(onset(_seconds)?|time(_seconds)?|时间秒|时间|起始时间)$/i.test(columns[0])) return
        if (!columns[0] || columns.length > 3 || columns[1]?.includes(',')) throw new Error('第 '+(index+1)+' 行格式无效，请使用秒、标签和可选时长')
        var onset = Number(columns[0]), label = columns[1] || '', duration = columns[2] ? Number(columns[2]) : ''
        if (!columns[0] || !Number.isFinite(onset) || !label || (duration !== '' && !Number.isFinite(duration)) || duration < 0) throw new Error('第 ' + (index + 1) + ' 行无效；格式需为 时间秒,标签,时长秒。')
        items.push([onset, label.replace(/[\r\n,]/g, ' '), duration].join(','))
      })
      if (!items.length) throw new Error('事件文件中没有可用事件行。')
      summary.textContent = file.name + ' · 已读取 ' + items.length + ' 条事件；请确认偏移后校验关联。'
    }
    if (Number(eventSelectedId) !== recordId || requestId !== eventAssociationRequest || importId !== eventImportRequest) return
    if (!items.length) throw new Error('事件文件中没有可用事件行。')
    eventRows.value = items.join('\n'); eventRows.dispatchEvent(new Event('input',{bubbles:true})); document.getElementById('eventForm').classList.remove('hidden')
    showMsg('eventMsg', (isBdf ? 'BDF+ 事件文件' : '事件文件') + '已读取 ' + items.length + ' 条标记，请核对偏移并勾选确认后关联。', false)
  } catch (error) {
    if (Number(eventSelectedId) !== recordId || requestId !== eventAssociationRequest || importId !== eventImportRequest) return
    summary.textContent = file.name + ' · 读取失败'
    showMsg('eventMsg', error.message, true)
  } finally {
    if (importId === eventImportRequest) eventRows.disabled = false
  }
}
function renderProjects () {
  var host = document.getElementById('projectList')
  if (!host) return
  if (!folders.length) {
    if (!can('project.create')) {
      host.textContent = '暂无项目'
      return
    }
    host.innerHTML =
      '<div class="project-empty"><div><div class="project-empty-icon">📂</div><h3>还没有项目</h3><p>创建第一个项目，再将 EEG 文件上传到对应项目中。</p><button class="primary" onclick="newFolder()">创建第一个项目</button></div></div>'
    return
  }
  host.innerHTML =
    '<div class="project-grid">' +
    folders
      .map(function (f) {
        var id = String(f.id),
          count = f.record_count || 0,
          created = Number(f.created),
          date =
            isFinite(created) && created > 0
              ? new Date(created * 1000).toLocaleDateString()
              : '—'
        return (
          '<article class="project-card" tabindex="0" aria-label="打开项目 ' + esc(f.name) + ' 的数据列表" onclick="navigateProject(' +
          Number(id) +
          ')" onkeydown="if(event.target===this&&(event.key===\'Enter\'||event.key===\' \')){event.preventDefault();navigateProject(' +
          Number(id) +
          ')}"><div class="project-card-top"><span class="project-mark">📁</span><span class="status">' +
          count +
          ' 条记录</span></div><div class="project-card-main"><div class="project-card-copy"><h3>' +
          esc(f.name) +
          '</h3><div class="project-meta">受试者 ' + (f.subject_count || 0) + ' · 会话 ' + (f.session_count || 0) +
          ' · 批次 ' + (f.batch_count || 0) + ' · 待归属 ' + (f.unassigned_count || 0) + '<br>创建于 ' +
          date +
          "</div></div><button onclick=\"openProject('" +
          esc(id) +
          "',event)\">上传EEG记录</button></div></article>"
        )
      })
      .join('') +
    '</div>'
  if (!can('recording.upload')) host.querySelectorAll('button').forEach(el => el.remove())
  if (!can('recording.read')) host.querySelectorAll('.project-card').forEach(el => {
    for (const attr of ['onclick', 'onkeydown', 'tabindex', 'aria-label']) el.removeAttribute(attr)
    el.style.cursor = 'default'
  })
}
function startUpload () {
  if (!folders.length) {
    if (!can('project.create')) return navigateUpload(null)
    newFolder()
    return
  }
  if (folders.length === 1) {
    navigateUpload(folders[0].id)
    return
  }
  navigate('recordings')
  requestAnimationFrame(function () {
    document.getElementById('folder').focus()
    showMsg('uploadmsg', '请先选择目标项目，再选择 EEG 文件。', false)
  })
}
function openProject (id, event) {
  if (event) event.stopPropagation()
  if (
    !folders.some(function (f) {
      return Number(f.id) === Number(id)
    })
  )
    return
  navigateUpload(id)
}
function newFolder () {
  if (!can('project.create')) return
  if (!can('recording.upload')) {
    folderNameHelp.textContent = '创建后可在项目总览中查看。'
    createFolderButton.textContent = '创建项目'
  }
  var d = document.getElementById('folderDialog'),
    m = document.getElementById('folderDialogMsg')
  m.textContent = ''
  m.classList.add('hidden')
  document.getElementById('folderName').value = ''
  d.showModal()
  requestAnimationFrame(function () {
    document.getElementById('folderName').focus()
  })
}
function closeFolderDialog () {
  var b = document.getElementById('createFolderButton')
  if (b.disabled) return
  document.getElementById('folderDialog').close()
}
function createFolderFromDialog (event) {
  event.preventDefault()
  var input = document.getElementById('folderName'),
    name = input.value.trim(),
    button = document.getElementById('createFolderButton'),
    message = document.getElementById('folderDialogMsg')
  if (!name) {
    input.setCustomValidity('请输入文件夹名称。')
    input.reportValidity()
    input.setCustomValidity('')
    return
  }
  if (name.length > 80) {
    message.textContent = '文件夹名称不能超过 80 个字符。'
    message.classList.remove('hidden')
    return
  }
  if (
    folders.some(function (f) {
      return f.name.trim().toLocaleLowerCase() === name.toLocaleLowerCase()
    })
  ) {
    message.textContent = '已有同名文件夹，请换一个名称。'
    message.classList.remove('hidden')
    input.focus()
    return
  }
  button.disabled = true
  button.textContent = '正在创建…'
  message.textContent = ''
  message.classList.add('hidden')
  api('/api/folders', { method: 'POST', body: JSON.stringify({ name: name }) })
    .then(function (created) {
      return refresh().then(function () {
        document.getElementById('folderDialog').close()
        if (can('recording.upload')) navigateUpload(created.id)
      })
    })
    .catch(function (error) {
      message.textContent = error.message
      message.classList.remove('hidden')
    })
    .finally(function () {
      button.disabled = false
      button.textContent = can('recording.upload') ? '创建并继续' : '创建项目'
    })
}
function renderRoute (view, projectId, fileId, tab) {
  setMenu(false)
  if (view !== 'reports') reportsUI.stop()
  var previousView = currentView
  if (view === 'upload' && previousView !== 'upload') {
    uploadWorkflow.classList.remove('hidden')
    uploadComplete.classList.add('hidden')
    renderUploadSteps(1)
    showMsg(
      'uploadmsg',
      '选择文件后将自动上传；CSV 需要补充采样率和单位。',
      false
    )
  }
  const manager = document.getElementById('eventAssociationPanel')
  if (manager.parentElement.id === 'detailEventManager' && (view !== 'recording' || fileId !== eventSelectedId)) {
    document.getElementById('view-recordings').append(manager)
    eventSelectedId = null
    loadEventAssociation(null)
    renderFiles()
  }
  if (currentView === 'paradigms') {
    flushDraft()
    document.getElementById('templateLibrary').replaceChildren()
  }
  if (view !== "recording") detailWave.clear()
  currentView = view
  document.querySelectorAll('.view').forEach(function (x) {
    x.classList.add('hidden')
  })
  var page = document.getElementById('view-' + view)
  if (!page) {
    navigate('overview')
    return
  }
  page.classList.remove('hidden')
  app.classList.toggle('upload-mode', view === 'upload')
  var navView = view === 'upload' || view === 'recording' ? 'recordings' : view
  document.querySelectorAll('.nav button').forEach(function (x) {
    x.classList.toggle('active', x.getAttribute('data-view') === navView)
  })
  var nav = document.querySelector('.nav button[data-view="' + navView + '"]')
  crumb.textContent = nav?.querySelector('.label').textContent || '管理后台'
  if (view === 'admin') {
    renderAdmin(tab, accountInfo)
    return
  }
  if (view === 'paradigms') {
    openFlowEditor(fileId)
    return
  }
  if (view === 'reports') loadReports()
  if (projectId) {
    var project = folders.find(function (f) {
      return Number(f.id) === Number(projectId)
    })
    if (project) {
      folder.value = String(project.id)
      folderFilter.value = String(project.id)
      renderFiles()
      crumb.textContent = '脑电数据 / ' + project.name
      if (view === 'upload')
        uploadProjectHint.textContent =
          '项目：' + project.name + ' · 选择文件后自动上传'
      else
        requestAnimationFrame(function () {
          fileTable.scrollIntoView({ behavior: 'smooth', block: 'start' })
        })
    } else
      showMsg('uploadmsg', '项目不存在或已删除，请从项目列表重新打开。', true)
  } else if (view === 'upload')
    uploadProjectHint.textContent = '选择 EEG 文件后自动上传'
  if (view === 'recording' && fileId) {
    crumb.textContent = '脑电数据 / 记录详情'
    loadRecordingDetails(fileId)
  }
  if ((view === 'processing' || view === 'quality') && selected && Number(lastDetail?.id) !== Number(selected)) {
    selectFile(selected)
    return
  }
  if (view === 'quality' && selected) {
    qualityFile.value = selected
    renderQuality()
  }
  if (view === 'processing' && selected) {
    processFile.value = selected
    renderAnalysisState(analysisByFile[selected] || null)
    loadPreflight()
  }
  if (view === 'results') {
    if (lastAnalysis) showAnalysis(lastAnalysis)
    else if (lastFailureReport) showAnalysisFailure(lastFailureReport)
  }
}
let navigationRevision = 0
async function routeFromLocation (route) {
  const revision = ++navigationRevision
  const editor = document.querySelector('#templateLibrary .te')
  if (currentView === 'paradigms' && editor) {
    const detail = {}
    editor.dispatchEvent(new CustomEvent('template-flush',{detail}))
    const saved = await detail.wait
    if (revision !== navigationRevision) return
    if (saved === false && !window.confirm('草稿未保存，仍要离开并放弃本地修改吗？')) {
      history.replaceState(null,'','#/paradigms')
      return
    }
  }
  if (!accountInfo) return
  if (route) refreshAccount()
  route = route || resolveRoute()
  if (!canOpen(route.name)) {
    const first = ['overview', 'recordings', 'paradigms', 'quality', 'processing', 'reports', 'admin'].find(canOpen)
    if (!first) return renderRoute('unavailable')
    navigateTo(first === 'overview' ? 'home' : first)
    return
  }
  if (route.name === 'results') {
    navigateTo('processing')
    setTimeout(function () {
      var target = document.getElementById('processingResults')
      if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }, 80)
    return
  }
  renderRoute(route.name, route.projectId, route.fileId, route.tab)
}
function navigate (view) {
  if (!canOpen(view)) return
  if (view === 'results') {
    navigateTo('processing')
    setTimeout(function () {
      var target = document.getElementById('processingResults')
      if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }, 80)
    return
  }
  var routes = {
    overview: 'home',
    recordings: 'recordings',
    paradigms: 'paradigms',
    quality: 'quality',
    processing: 'processing',
    reports: 'reports'
  }
  navigateTo(routes[view] || 'home')
}
function navigateProject (id) {
  navigateTo('projects/' + Number(id))
}
function navigateUpload (id) {
  navigateTo(id ? 'projects/' + Number(id) + '/upload' : 'upload')
}
function backToProject () {
  var id = Number(folder.value) || null
  if (id) navigateProject(id)
  else navigate('recordings')
}
function renderUploadSteps (active) {
  var steps = Array.from(document.querySelectorAll('#uploadSteps .wizard-step'))
  steps.forEach(function (step, index) {
    var done = index + 1 < active
    step.classList.toggle('active', index + 1 === active)
    step.classList.toggle('done', done)
    step.querySelector('span').textContent = done ? '✓' : String(index + 1)
  })
  document.querySelectorAll('#uploadSteps>i').forEach(function (line, index) {
    line.classList.toggle('done', index + 1 < active)
  })
}
function updateUploadProgress (progress, message) {
  var track = document.querySelector('.upload-progress-track'),
    bar = document.getElementById('uploadProgressBar'),
    percent = document.getElementById('uploadProgressPercent'),
    title = document.getElementById('uploadingTitle'),
    value = Math.max(0, Math.min(100, Math.round(Number(progress) || 0)))
  if (bar) bar.style.width = value + '%'
  if (track) track.setAttribute('aria-valuenow', String(value))
  if (percent) percent.textContent = value + '%'
  if (title && message) title.textContent = message
}
function navigateFile (id) {
  selected = Number(id)
  navigateTo('files/' + selected)
}
function formatDuration (seconds) {
  if (!Number.isFinite(Number(seconds))) return '未知'
  var value = Math.max(0, Math.floor(Number(seconds))),
    h = Math.floor(value / 3600),
    m = Math.floor((value % 3600) / 60),
    sec = value % 60
  return h
    ? String(h).padStart(2, '0') +
        ':' +
        String(m).padStart(2, '0') +
        ':' +
        String(sec).padStart(2, '0')
    : String(m).padStart(2, '0') + ':' + String(sec).padStart(2, '0')
}
function formatFileSize (bytes) {
  if (!Number.isFinite(Number(bytes)) || Number(bytes) < 0) return '未知'
  var value = Number(bytes)
  return value >= 1024 * 1024
    ? (value / 1024 / 1024).toFixed(2) + ' MB'
    : value >= 1024
    ? (value / 1024).toFixed(1) + ' KB'
    : value + ' B'
}
function displayRecordedAt (value) {
  if (!value) return '未知 / 文件未提供'
  var date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString()
}
const appliedTasks = new Map()
const assessments = new Map()
const taskFields = ['eventLabels','epochStart','epochEnd','baselineStart','baselineEnd']
function taskTitle (plan) {
  const template = plan.config.name || {rest:'静息态',execution:'运动执行',imagery:'运动想象',custom:'自定义流程'}[plan.config.template]
  return template + ' · ' + ({erp:'ERP',erd:'ERD/ERS',continuous:'连续分析'})[plan.config.goal] + ' · 方案 #' + plan.id
}
function showTasks (container, id) {
  const parent = document.getElementById(container)
  parent.replaceChildren()
  if (!can('quality.read') || !(can('recording.read') || can('processing.read'))) {
    parent.textContent = '实验范式与任务适用性需要质量评估及记录或预处理查看权限。'
    return
  }
  const host = document.createElement('section')
  host.className = 'card pg-shortcut'
  const text = document.createElement('div')
  text.textContent = '实验范式与任务适用性'
  const link = document.createElement('button')
  link.textContent = '打开实验流程编辑器'
  link.onclick = () => navigateTo('paradigms/' + id)
  host.append(text, link)
  parent.append(host)
  api('/api/files/' + id + '/paradigms').then(({plans}) => {
    const plan = plans[0]
    if (plan) text.textContent = taskTitle(plan) + (plan.stale ? ' · 事件已变更，请重新核对' :
      ' · 保存时评估为' + ({ready:'可执行',process:'建议处理',review:'需确认',blocked:'当前任务不可执行'})[plan.assessment.status])
  }).catch(e => { text.textContent = e.message })
}
function canOpenRecordPlans () {
  return can('quality.read') && (can('recording.read') || can('processing.read'))
}
function applyRecordPlan (fileId, plan) {
  if (!can('processing.read') || currentView !== 'paradigms') return
  const id = Number(fileId)
  assessments.delete(id)
  appliedTasks.set(id, plan)
  eventModes[id] = plan.config.goal === 'erp' ? 'event' : 'continuous'
  openDataPreprocessing(id)
}
function openFlowEditor (fileId) {
  const library = document.getElementById('templateLibrary')
  const linked = document.getElementById('recordBindings')
  const showLibrary = can('paradigm.read') && (!fileId || !canOpenRecordPlans())
  const back = document.getElementById('libraryHome')
  back.hidden = showLibrary || !can('paradigm.read')
  back.onclick = () => navigateTo('paradigms')
  document.getElementById('flowPicker').classList.toggle('hidden', !canOpenRecordPlans() || !files.length)
  document.getElementById('paradigmHint').textContent = showLibrary
    ? '先设计并发布范式，再为每条脑电记录单独核对事件和参数。'
    : '查看记录关联的范式，或单独编排本次实验流程。'
  library.replaceChildren()
  linked.replaceChildren()
  const picker = document.getElementById('flowFile')
  const host = document.getElementById('flowEditor')
  picker.replaceChildren(new Option('请选择脑电记录', ''), ...files.map(f => new Option('#' + f.id + ' · ' + f.name, f.id)))
  const id = showLibrary ? 0 : Number(fileId ?? selected)
  picker.value = files.some(f => Number(f.id) === id) ? String(id) : ''
  picker.onchange = () => {
    if (picker.value) navigateTo('paradigms/' + picker.value)
    else picker.value = fileId || ''
  }
  host.classList.toggle('hidden', showLibrary)
  library.classList.toggle('hidden', !showLibrary)
  if (showLibrary) {
    host.replaceChildren()
    renderLibrary({can, account:accountInfo, files, navigateTo, onApply:can('processing.read') ? applyRecordPlan : null})
    return
  }
  if (picker.value) {
    selected = id
    if (can('paradigm.bind')) {
      const node = document.createElement('div')
      linked.append(node)
      mountRecordBindings(node,{selectLibraryVersion,fileId:id,onApply:can('processing.read') ? applyRecordPlan : null,navigateTo})
    }
  }
  renderParadigms(host, Number(picker.value), {api, can, onTemplate:v=>{
    selectLibraryVersion(v.template_id,v.id)
    navigateTo('paradigms')
  }, onApply:plan => applyRecordPlan(id,plan)})
}
function displayTask (fileId) {
  const plan = appliedTasks.get(fileId)
  const snapshot=assessments.get(fileId)
  const box=document.getElementById('assessmentInfo')
  box.replaceChildren()
  box.hidden=!can('quality.read')
  if(!box.hidden){
    const link=document.createElement('button')
    link.textContent=snapshot?'重新评估':'质量评估与参数建议'
    link.onclick=()=>navigateTo('quality')
    if(snapshot){
      const clear=document.createElement('button')
      clear.textContent='解除评估范围'
      clear.onclick=()=>{
        if(confirm('解除后将按常规预处理配置执行。确认解除？')){
          assessments.delete(fileId)
          renderPreflight()
        }
      }
      box.append('评估 #'+snapshot.id+' · '+snapshot.scope.map(k=>({clean:'仅清理',erp:'ERP',psd:'连续 PSD',bandpower:'频带功率'})[k]).join('、')+' ',clear,' ')
    }
    box.append(link)
  }
  const panel = document.getElementById('appliedTask')
  panel.classList.toggle('hidden', !plan)
  for (const key of taskFields) document.getElementById(key).readOnly = !!plan
  if (!plan) return
  const config = plan.config
  if (config.goal === 'erp') {
    const values = [Object.keys(config.mapping).join(', '), ...config.epoch, ...config.baseline]
    taskFields.forEach((key,i) => { document.getElementById(key).value = values[i] })
  }
  panel.querySelector('span').textContent = taskTitle(plan) + (config.goal === 'erp'
    ? ' · '+Object.entries(config.mapping).map(([k,v])=>k+' → '+v).join('，') : '') +
    (plan.assessment.status === 'process' ? ' · 建议处理，'+plan.assessment.reasons.join('，') : '')
  panel.querySelector('button').onclick = () => {
    assessments.delete(fileId)
    appliedTasks.delete(fileId)
    delete eventModes[fileId]
    renderPreflight()
  }
}
function renderRecordingDetails (detail) {
  mountAssignment(detail.id, folders, files, can, async () => { await refresh(); return files })
  showTasks('recordTasks',detail.id)
  var meta = detail.metadata || {},
    channels = Array.isArray(meta.channels) ? meta.channels : [],
    unitsList = Array.isArray(meta.units)
      ? Array.from(new Set(meta.units))
      : [],
    labels = Array.isArray(meta.annotation_labels)
      ? meta.annotation_labels
      : [],
    fileName = detail.name || meta.source || '未知记录',
    extension = meta.format || ((meta.source || fileName).match(/\.([^.]+)$/) || [])[1]
  recordTitle.textContent = fileName
  recordStatus.textContent = '已导入 · 原始记录只读'
  recordStatus.className = 'status good'
  recordChannelCount.textContent =
    channels.length + ' 个 EEG 通道 · ' + (meta.samples || '未知') + ' 个样本'
  var eo = labels.filter(function (x) {
      return /\bEO\b|eyes?[_ -]?open|睁眼/i.test(x)
    }),
    ec = labels.filter(function (x) {
      return /\bEC\b|eyes?[_ -]?closed|闭眼/i.test(x)
    }),
    montage =
      meta.montage === 'coordinates_available'
        ? '已提供电极坐标（名称未记录）'
        : meta.montage || '未知 / 文件未提供',
    reference =
      meta.reference && meta.reference !== 'unknown'
        ? meta.reference
        : '未知 / 文件未提供'
  var items = [
    ['项目', folders.find(f => f.id === detail.folder)?.name || '未归档'],
    ['采样点数', meta.samples ?? '未知'],
    ['时间轴（起点至末样点）', meta.time_axis ? meta.time_axis.start_seconds + ' – ' + meta.time_axis.last_sample_seconds + ' 秒' : '未知'],
    ['采样间隔', meta.time_axis ? Number((1000 * meta.time_axis.step_seconds).toPrecision(7)) + ' ms' : '未知'],
    ['原始单位', [...new Set(meta.original_units || [])].join('、') || '未记录'],
    ['坐标覆盖', Object.keys(meta.channel_positions || {}).length + ' / ' + channels.length],
    ['辅助通道', (meta.auxiliary_channels || []).map(c=>c.name+' ('+c.type+')').join('、') || '无 / 未提供'],
    ['采集设备', meta.provenance?.[0]?.device || '未知'],
    ['文件记录的高通 / 低通', [meta.provenance?.[0]?.highpass,meta.provenance?.[0]?.lowpass].map(x=>x==null?'未知':x+' Hz').join(' / ')],
    ['解析器', [meta.provenance?.[0]?.reader,meta.provenance?.[0]?.mne_version].filter(Boolean).join(' ') || '未知'],
    ['文件校验摘要', meta.checksum_sha256?.slice(0,16) || '未知'],
    ['记录时间', displayRecordedAt(meta.recorded_at)],
    ['记录时长', formatDuration(meta.duration_seconds)],
    ['主文件大小', formatFileSize(detail.file_size_bytes)],
    ['EEG 通道', String(channels.length)],
    [
      '采样率',
      meta.sampling_rate_hz != null &&
      Number.isFinite(Number(meta.sampling_rate_hz))
        ? meta.sampling_rate_hz + ' Hz'
        : '未知'
    ],
    ['物理单位', unitsList.length ? unitsList.join('、') : '未知 / 文件未提供'],
    ['电极布局 / Montage', montage],
    ['记录参考方式', reference],
    ['EO 片段', eo.length ? eo.join('、') : '未标注'],
    ['EC 片段', ec.length ? ec.join('、') : '未标注'],
    ['文件格式', extension ? extension.toUpperCase() : '未知'],
    [
      '导入时间',
      detail.created ? new Date(detail.created * 1000).toLocaleString() : '未知'
    ]
  ]
  recordMetrics.innerHTML = items
    .map(function (item) {
      return (
        '<div class="record-metric"><span class="record-metric-label">' +
        esc(item[0]) +
        '</span><strong class="record-metric-value">' +
        esc(item[1]) +
        '</strong></div>'
      )
    })
    .join('')
  const notices = document.getElementById('recordReadWarnings')
  const warnings = [...(meta.read_warnings || [])]
  if (meta.voltage_units_confirmed === false) warnings.push('电压单位尚未确认。请核实采集单位后再执行依赖电压换算的分析。')
  notices.textContent = warnings.join(' · ')
  notices.hidden = !warnings.length
  recordChannels.innerHTML = channels.length
    ? channels
        .map(function (name, index) {
          const xyz = meta.channel_positions?.[name]
          return '<span class="record-channel" title="' + esc(xyz ? '文件坐标 (m) '+xyz.join(', ') : '未记录坐标') + '">' + esc(name) + ' · ' + esc(meta.units?.[index] || '未知') + '</span>'
        })
        .join('')
    : '<span class="record-annotation-empty">文件未提供可识别的 EEG 通道名称。</span>'
  const displayed = detail.displayed_events || []
  recordAnnotationSource.textContent = detail.active_version_id
    ? '生效版本 #' + detail.active_version_id + ' · ' + displayed.length + ' 条'
    : detail.event_status === 'error' ? '解析异常，请核对来源'
    : detail.event_status === 'pending' ? '待核对来源 · 这些事件尚未用于分析'
    : '未检测到事件，可补充事件或进行连续分析'
  const counts = detail.event_counts
  if (counts && detail.event_status !== 'error') recordAnnotationSource.append(' · 内嵌 '+counts.embedded+' · 刺激通道 '+counts.trigger+' · 历史关联 '+counts.linked)
  if (detail.event_status === 'notes') recordAnnotationSource.textContent = '仅检测到坏段或设备标注，无可用实验事件'
  if (detail.event_warnings?.length) recordAnnotationSource.append(' · '+detail.event_warnings.join('，'))
  if (can('event.manage')) {
    const button = document.createElement('button')
    button.textContent = '管理事件'
    button.onclick = () => {
      const manager = document.getElementById('eventAssociationPanel')
      if (manager.parentElement.id === 'detailEventManager' && Number(eventSelectedId) === detail.id) {
        manager.scrollIntoView({block:'start'})
      } else manageRecord(detail.id)
    }
    recordAnnotationSource.append(' ', button)
  }
  const showWave = can('processing.read')
  if (showWave) detailWave.open(detail)
  const screen = document.getElementById('detailScreen')
  screen.hidden = !(can('quality.read') && detail.quality)
  if (!screen.hidden) renderScreenEvidence(document.getElementById('detailEvidence'), detail.quality, showWave)
  eventTable(recordAnnotations, displayed, showWave ? detailWave.locate : undefined)
  recordMessage.classList.add('hidden')
}
function loadRecordingDetails (id) {
  document.getElementById('assignmentDetail').replaceChildren()
  detailWave.clear()
  var fileId = Number(id)
  if (lastDetail && Number(lastDetail.id) === fileId) {
    renderRecordingDetails(lastDetail)
    return
  }
  document.getElementById('recordTasks').replaceChildren()
  recordTitle.textContent = '正在读取记录…'
  document.getElementById('detailScreen').hidden = true
  document.getElementById('recordReadWarnings').hidden = true
  recordStatus.textContent = '读取中'
  recordStatus.className = 'status warn'
  recordMessage.classList.add('hidden')
  recordMetrics.innerHTML = ''
  recordChannels.innerHTML = ''
  recordAnnotationSource.textContent = ''
  recordAnnotations.innerHTML = ''
  api('/api/files/' + fileId)
    .then(function (detail) {
      if (resolveRoute().fileId !== fileId) return
      lastDetail = detail
      lastDetailId = fileId
      selected = fileId
      renderRecordingDetails(detail)
      renderFiles()
      renderSelectors()
    })
    .catch(function (error) {
      if (resolveRoute().fileId !== fileId) return
      recordStatus.textContent = '读取失败'
      recordStatus.className = 'status bad'
      recordMessage.textContent = error.message
      const retry = document.createElement('button')
      retry.textContent = '重新读取'
      retry.onclick = () => loadRecordingDetails(fileId)
      recordMessage.append(' ', retry)
      recordMessage.classList.remove('hidden')
    })
}
function saveRecordSettings () {
  if (!selected) return
  const original = settingsByFile[selected] || {}
  settingsByFile[selected] = {
    low: low.value,
    high: high.value,
    notch: notch.value,
    montage: document.getElementById('montage').value,
    badChannels: document.getElementById('badChannels').value,
    detectFlatChannels: document.getElementById('detectFlatChannels').checked,
    referenceMode: document.getElementById('referenceMode').value,
    referenceChannels: document.getElementById('referenceChannels').value,
    eventLabels: document.getElementById('eventLabels').value,
    epochStart: document.getElementById('epochStart').value,
    epochEnd: document.getElementById('epochEnd').value,
    baselineStart: document.getElementById('baselineStart').value,
    baselineEnd: document.getElementById('baselineEnd').value,
    rejectThreshold: document.getElementById('rejectThreshold').value
  }
  if (appliedTasks.has(Number(selected))) {
    for (const key of taskFields) settingsByFile[selected][key] = original[key]
  }
}
function renderPreflight () {
  if (!lastDetail) return
  var m = lastDetail.metadata || {},
    saved = settingsByFile[selected] || {},
    positions = m.channel_positions || {},
    unitsSummary = Array.from(new Set(m.units || [])).join('、') || '未知'
  processMeta.innerHTML =
    '记录：' +
    esc(lastDetail.name) +
    ' · ' +
    m.channels.length +
    ' 通道 · ' +
    m.sampling_rate_hz +
    ' Hz · ' +
    Number(m.duration_seconds).toFixed(2) +
    ' 秒<br>单位：' +
    esc(unitsSummary) +
    ' · 原记录参考：' +
    esc(m.reference || '未知')
  var montage = document.getElementById('montage'),
    help = document.getElementById('montageHelp')
  montage.value = saved.montage || 'recorded'
  help.textContent = Object.keys(positions).length
    ? '文件包含 ' +
      Object.keys(positions).length +
      ' 个通道坐标；未定位通道：' +
      ((m.channels || [])
        .filter(function (name) {
          return !positions[name]
        })
        .join(', ') || '无') +
      '。'
    : '文件未包含电极坐标；请选择明确匹配通道名称的布局。'
  document.getElementById('badChannels').value = saved.badChannels || ''
  document.getElementById('detectFlatChannels').checked =
    saved.detectFlatChannels !== false
  document.getElementById('referenceMode').value =
    can('processing.reference') ? (saved.referenceMode || 'average') : 'recorded'
  document.getElementById('referenceChannels').value =
    saved.referenceChannels || 'A1,A2'
  document.getElementById('eventLabels').value = saved.eventLabels || ''
  document.getElementById('epochStart').value = saved.epochStart ?? '-0.2'
  document.getElementById('epochEnd').value = saved.epochEnd ?? '0.8'
  document.getElementById('baselineStart').value = saved.baselineStart ?? '-0.2'
  document.getElementById('baselineEnd').value = saved.baselineEnd ?? '0'
  document.getElementById('rejectThreshold').value =
    saved.rejectThreshold ?? '150'
  var ny = Number(m.sampling_rate_hz) / 2
  preflight.innerHTML =
    '<div class="quality-row"><b>采样率 / 单位</b><span class="status good">' +
    esc(m.sampling_rate_hz + ' Hz · ' + unitsSummary) +
    '</span></div><div class="quality-row"><b>Nyquist 频率</b><span class="status">' +
    esc(ny + ' Hz') +
    '</span></div><div class="quality-row"><b>电极坐标</b><span class="status ' +
    (Object.keys(positions).length ? 'good' : 'warn') +
    '">' +
    Object.keys(positions).length +
    ' 个通道已记录</span></div><div class="quality-row"><b>原始文件</b><span class="status good">只读保护启用</span></div>'
  const fileId = Number(selected), mode = document.getElementById('eventMode')
  const info = document.getElementById('eventInfo'), table = document.getElementById('processingEvents')
  displayTask(fileId)
  const seq = ++preflightEventRequest
  mode.disabled = true
  info.textContent = '正在读取事件标注…'
  table.replaceChildren()
  mode.value = 'continuous'
  mode.options[1].disabled = true
  mode.onchange = () => { eventModes[fileId] = mode.value; updateProcessingChecks() }
  delete eventCacheByFile[fileId]
  api('/api/files/' + fileId + '/events').then(data => {
    if (Number(selected) !== fileId || seq !== preflightEventRequest) return
    eventCacheByFile[fileId] = data
    renderRawEegAnnotations()
    mode.disabled = appliedTasks.has(fileId)
    mode.options[1].disabled = !data.active_version_id || !can('analysis.erp')
    if (!mode.options[1].disabled) mode.value = eventModes[fileId] || 'event'
    info.textContent = data.active_version_id
      ? '已确认版本 #' + data.active_version_id + ' · 共 ' + data.events.length + ' 条，点击事件行定位波形'
      : data.status === 'error' ? '事件解析异常，可继续连续分析'
      : data.status === 'notes' ? '仅检测到非实验标注，可进行连续分析'
      : data.status === 'pending' ? '事件尚未确认，暂时仅支持连续分析' : '无事件，可进行连续分析'
    if (can('event.manage') && can('recording.read')) {
      const button = document.createElement('button')
      button.textContent = '管理事件'
      button.onclick = () => manageRecord(fileId)
      info.append(' ', button)
    }
    eventTable(table, data.events, locateEvent)
    updateProcessingChecks()
  }).catch(error => {
    if (Number(selected) === fileId && seq === preflightEventRequest) {
      mode.disabled = appliedTasks.has(fileId)
      info.textContent = '事件读取失败，仅可连续分析。' + error.message
      updateProcessingChecks()
    }
  })
  updateProcessingChecks()
}
const eventModes = {}
let preflightEventRequest = 0
function locateEvent (t) {
  const slider = document.getElementById('rawEegTime')
  slider.value = Math.max(0, t - 1)
  loadRawEegWindow()
  slider.scrollIntoView({block:'center'})
}
function useEvents () {
  return can('analysis.erp') && document.getElementById('eventMode').value === 'event' && !!eventCacheByFile[selected]?.active_version_id
}
function loadPreflight () {
  if (!can('processing.read')) return
  if (lastDetail && Number(lastDetail.id) === Number(selected)) {
    renderPreflight()
    initializeRawEeg(selected, lastDetail.metadata || {})
  }
}
function selectFile (id) {
  if (!id) {
    qualityFile.value = processFile.value = selected || ''
    return
  }
  var fileId = Number(id)
  if (fileId === Number(selected) && lastDetail?.id === fileId) return
  if (lastDetail?.id === selected) saveRecordSettings()
  document.getElementById('processingEvents').replaceChildren()
  document.getElementById('eventInfo').textContent = '正在读取事件…'
  document.getElementById('eventMode').value = 'continuous'
  document.getElementById('eventMode').options[1].disabled = true
  ++preflightEventRequest
  selected = fileId
  lastDetail = null
  lastDetailId = null
  document.getElementById('qualityTasks').replaceChildren()
  qualityPanel.textContent = '正在读取所选记录的质量评估…'
  document.getElementById('appliedTask').classList.add('hidden')
  processFile.value = String(fileId)
  var settings = settingsByFile[fileId] || {}
  low.value = settings.low ?? '0.5'
  high.value = settings.high ?? '45'
  notch.value = settings.notch || ''
  document.getElementById('montage').value = settings.montage || 'recorded'
  document.getElementById('badChannels').value = settings.badChannels || ''
  document.getElementById('detectFlatChannels').checked =
    settings.detectFlatChannels !== false
  document.getElementById('referenceMode').value =
    can('processing.reference') ? (settings.referenceMode || 'average') : 'recorded'
  document.getElementById('referenceChannels').value =
    settings.referenceChannels || 'A1,A2'
  document.getElementById('eventLabels').value = settings.eventLabels || ''
  document.getElementById('epochStart').value = settings.epochStart || '-0.2'
  document.getElementById('epochEnd').value = settings.epochEnd || '0.8'
  document.getElementById('baselineStart').value =
    settings.baselineStart || '-0.2'
  document.getElementById('baselineEnd').value = settings.baselineEnd || '0'
  document.getElementById('rejectThreshold').value =
    settings.rejectThreshold || '150'
  renderFiles()
  renderSelectors()
  renderAnalysisState(analysisByFile[fileId] || null)
  runAnalysis.disabled = true
  processMeta.textContent = '正在读取所选记录的元数据…'
  api('/api/files/' + fileId)
    .then(function (d) {
      if (Number(selected) !== fileId) return
      lastDetail = d
      lastDetailId = fileId
      if (currentView === 'quality') navigate('quality')
      else if (currentView === 'processing') navigate('processing')
    })
    .catch(function (e) {
      if (Number(selected) !== fileId) return
      processMeta.textContent = '记录读取失败：' + e.message
      qualityPanel.textContent = processMeta.textContent
      showMsg('procmsg', '读取记录详情失败：' + e.message, true)
    })
}
var QUALITY_METRIC_LABELS = {
  completeness: '数据完整性',
  flat_channels: '平坦通道',
  extreme_amplitude: '极端幅值',
  amplitude_outliers: '异常幅值',
  line_noise: '工频噪声',
  high_frequency_noise: '高频噪声'
}
function qualityMetricLabel (id) {
  return QUALITY_METRIC_LABELS[id] || id || '质量指标'
}
function qualityMetricStatus (status) {
  return ({ assessed: '已评估', not_assessable: '无法评估', not_assessed: '未评估' })[status] || status || '状态未知'
}
function qualityConfigLabel (version) {
  return String(version || '未知').replace(/^draft-(.+)$/i, '草案 $1')
}
function renderScreenEvidence (host, quality, locate = false) {
  host.replaceChildren()
  const line = text => {
    const node = document.createElement('p')
    node.textContent = text
    host.append(node)
  }
  const complete = quality.items.find(item => item.id === 'completeness')?.metric
  const flat = quality.items.find(item => item.id === 'flat_channels')
  line('可评估权重覆盖率 ' + quality.coverage_percent + '% · 仅供科研初筛，不能据此判定实验适用性。')
  if (complete?.total_samples) line('有限数值样本 ' + complete.finite_samples + ' / ' + complete.total_samples)
  if (!flat || !flat.intervals) return
  if (flat.score == null) return line(flat.reason || '当前记录无法评估平直通道。')
  line('平直检测阈值 ' + flat.threshold_seconds + ' 秒 · 全程平直 ' + (flat.channels.join('、') || '无') +
    ' · 局部平直 ' + (flat.local_channels.join('、') || '无'))
  if (!flat.intervals.length) return
  line('检测到 ' + flat.interval_count + ' 个平直区间。' + (locate ? '波形中以浅黄色标出，点击区间定位。' : '请结合原始波形复核。'))
  let cursor = 0
  const more = document.createElement('button')
  more.textContent = '查看更多区间'
  const next = () => {
    more.remove()
    for (const segment of flat.intervals.slice(cursor, cursor + 20)) {
      const row = document.createElement(locate ? 'button' : 'p')
      row.textContent = segment.channel + ' · ' + segment.start_seconds + ' – ' + segment.end_seconds + ' 秒'
      if (locate) row.onclick = () => detailWave.locate(segment.start_seconds, segment.channel)
      host.append(row, ' ')
      cursor++
    }
    if (cursor < flat.intervals.length) host.append(more)
    else if (cursor < flat.interval_count) line('本次只返回前 ' + cursor + ' 个区间。')
  }
  more.onclick = next
  next()
}
function renderQuality () {
  if (!can('quality.read') || !lastDetail?.quality) return
  showTasks('qualityTasks',lastDetail.id)
  const id=Number(lastDetail.id)
  mountQuality(qualityPanel,{id,api,can,navigateTo,planId:appliedTasks.get(id)?.id,
    params:{highpass:low.value,lowpass:high.value,notch:notch.value},
    onApply:s=>{
      if(currentView!=='quality'||id!==Number(selected))return
      const event=s.scope.includes('erp')
      if(s.plan&&(event||s.plan.config.goal==='continuous'))appliedTasks.set(id,s.plan)
      else appliedTasks.delete(id)
      eventModes[id]=event?'event':'continuous'
      assessments.set(id,s)
      const p=s.input.params
      low.value=p.highpass||''
      high.value=p.lowpass||''
      notch.value=p.notch||''
      saveRecordSettings()
      openDataPreprocessing(id)
    }})
}
function uploadSelection () {
  var mffFiles = Array.from(mff&&mff.files || []),
    normal = Array.from(csv&&csv.files || []),
    directoryMode = mffFiles.length > 0,
    chosen = directoryMode ? mffFiles : normal,
    filesByName = chosen.map(function (f) {
      return { name: f.webkitRelativePath || f.name, file: f }
    }),
    priority = [
      '.csv',
      '.vhdr',
      '.set',
      '.lay',
      '.edf',
      '.bdf',
      '.gdf',
      '.cnt',
      '.fif',
      '.cdt',
      '.egi',
      '.nxe',
      '.data',
      '.nedf',
      '.dat',
      '.snirf',
      '.con',
      '.ns6',
      '.ns5',
      '.ns4',
      '.ns3',
      '.ns2',
      '.ns1'
    ],
    primary = null
  if (directoryMode) {
    var root = (filesByName[0] && filesByName[0].name.split('/')[0]) || ''
    if (root.toLowerCase().endsWith('.mff'))
      primary = { name: root, file: chosen[0] }
  } else {
    for (var i = 0; i < priority.length && !primary; i++) {
      primary =
        filesByName.find(function (x) {
          return x.name.toLowerCase().endsWith(priority[i])
        }) || null
    }
  }
  return {
    chosen: chosen,
    filesByName: filesByName,
    directoryMode: directoryMode,
    primary: primary,
    isCsv: !!primary && primary.name.toLowerCase().endsWith('.csv')
  }
}
function updateFileSelection (source) {
  if (uploadInProgress) return
  activeUploadId = null
  if (source === 'mff' && mff.files.length) csv.value = ''
  if (source === 'files' && csv.files.length) mff.value = ''
  var selection = uploadSelection(),
    chosen = selection.chosen,
    summary = document.getElementById('selectedFiles'),
    dropSummary = fileSelectionSummary
  uploadRetry.classList.add('hidden')
  uploadmsg.classList.add('hidden')
  uploadAutoReady = true
  if (!chosen.length) {
    summary.textContent = '尚未选择文件'
    dropSummary.textContent = '支持多文件格式同时选择主文件和配套文件'
    rate.value = ''
    units.value = ''
    rate.disabled = true
    units.disabled = true
    uploadAutoReady = false
    renderUploadSteps(1)
    return
  }
  var message = selection.directoryMode
    ? '已选择 EGI MFF 文件夹：' +
      selection.filesByName[0].name.split('/')[0] +
      ' · ' +
      chosen.length +
      ' 个文件'
    : '已选择 ' +
      chosen.length +
      ' 个文件：' +
      chosen
        .slice(0, 3)
        .map(function (f) {
          return f.name
        })
        .join('、') +
      (chosen.length > 3 ? ' 等' : '')
  summary.textContent = message
  dropSummary.textContent = message
  if (!selection.primary) {
    rate.value = ''
    units.value = ''
    rate.disabled = true
    units.disabled = true
    uploadAutoReady = false
    renderUploadSteps(2)
    return showMsg(
      'uploadmsg',
      selection.directoryMode
        ? 'EGI MFF 文件夹名称无效，请重新选择 .mff 文件夹。'
        : '没有识别到支持的 EEG 主文件，请重新选择文件。',
      true
    )
  }
  rate.disabled = !selection.isCsv
  units.disabled = !selection.isCsv
  if (selection.isCsv) {
    rate.value = ''
    units.value = ''
    renderUploadSteps(2)
    showMsg(
      'uploadmsg',
      'CSV 需要明确采样率和物理单位；填完两项并离开输入框后自动上传。',
      false
    )
    rate.focus()
    return
  }
  rate.value = ''
  units.value = ''
  renderUploadSteps(3)
  uploadStrict()
}
function uploadPayload (selection) {
  return {
    files: selection.filesByName.map(function (x) {
      return { name: x.name, size: x.file.size }
    }),
    main_file: selection.primary.name,
    name: filename.value.trim() || selection.primary.file.name,
    folder_id: folder.value || null,
    sampling_rate: selection.isCsv ? Number(rate.value) : null,
    units: selection.isCsv ? units.value.trim() : null
  }
}
async function readUploadResponse (response) {
  var data = {}
  try {
    data = await response.json()
  } catch {}
  if (!response.ok) {
    var error = new Error(
      typeof data.detail === 'string' ? data.detail : data.error || '上传失败'
    )
    error.status = response.status
    error.code = data.code
    throw error
  }
  return data
}
const cancelTransfer = document.getElementById('cancelTransfer')
let cancelling = false
let uploadMetadata = ''
cancelTransfer.onclick = () => {
  cancelling = true
  cancelTransfer.disabled = true
  cancelTransfer.textContent = '正在取消…'
}
async function checkCancellation () {
  if (!cancelling) return
  const id = activeUploadId
  activeUploadId = null
  await api('/api/uploads/' + id, {method:'DELETE'})
  throw new Error('上传已取消')
}
async function uploadChunked (selection) {
  var data = uploadPayload(selection)
  if (uploadMetadata !== JSON.stringify(data)) activeUploadId = null
  uploadMetadata = JSON.stringify(data)
  if (!activeUploadId) {
    var created = await api('/api/uploads', {
      method: 'POST',
      body: JSON.stringify(data)
    })
    activeUploadId = created.upload_id
  }
  await checkCancellation()
  var status = await api('/api/uploads/' + encodeURIComponent(activeUploadId))
  var chunkSize = status.chunk_size,
    totalChunks = status.files.reduce(function (sum, item) {
      return sum + item.chunk_count
    }, 0),
    completed = 0,
    totalBytes = selection.chosen.reduce(function (sum, file) { return sum + file.size }, 0),
    sentBytes = 0
  status.files.forEach(function (item, fileIndex) {
    completed += item.received_chunks.length
    item.received_chunks.forEach(function (chunkIndex) {
      sentBytes += Math.max(0, Math.min(chunkSize, selection.chosen[fileIndex].size - chunkIndex * chunkSize))
    })
  })
  updateUploadProgress(totalBytes ? sentBytes / totalBytes * 92 : 5, '正在分片上传并校验 EEG 文件…')
  for (var fileIndex = 0; fileIndex < selection.chosen.length; fileIndex++) {
    var file = selection.chosen[fileIndex],
      serverFile = status.files[fileIndex],
      received = new Set(serverFile.received_chunks)
    for (
      var chunkIndex = 0;
      chunkIndex < serverFile.chunk_count;
      chunkIndex++
    ) {
      await checkCancellation()
      if (received.has(chunkIndex)) continue
      var start = chunkIndex * chunkSize,
        end = Math.min(file.size, start + chunkSize),
        body = file.slice(start, end)
      var response = await fetch(
        '/api/uploads/' +
          encodeURIComponent(activeUploadId) +
          '/files/' +
          fileIndex +
          '/chunks/' +
          chunkIndex,
        {
          method: 'PUT',
          body: body,
          headers: { 'Content-Type': 'application/octet-stream' },
          credentials: 'same-origin'
        }
      )
      await readUploadResponse(response)
      completed++
      sentBytes += body.size
      updateUploadProgress(totalBytes ? sentBytes / totalBytes * 92 : completed / totalChunks * 92,
        sentBytes >= totalBytes ? '上传完成，正在校验 EEG 文件…' : '正在上传 EEG 文件…')
    }
  }
  await checkCancellation()
  cancelTransfer.hidden = true
  updateUploadProgress(95, '正在校验并保存 EEG 记录…')
  var result = await api(
    '/api/uploads/' + encodeURIComponent(activeUploadId) + '/complete',
    { method: 'POST', body: '{}' }
  )
  activeUploadId = null
  return result
}
async function uploadStrict () {
  var selection = uploadSelection()
  if (uploadInProgress) return
  if (!selection.chosen.length)
    return showMsg('uploadmsg', '请先选择 EEG 文件。', true)
  if (!selection.primary)
    return showMsg(
      'uploadmsg',
      '没有识别到支持的 EEG 主文件。请重新选择文件；多文件格式需同时选择配套文件。',
      true
    )
  if (selection.isCsv && (!(Number(rate.value) > 0) || !units.value.trim())) {
    renderUploadSteps(2)
    showMsg(
      'uploadmsg',
      'CSV 需要有效采样率和物理单位；填写完成后会自动上传。',
      false
    )
    return
  }
  var totalSize = selection.chosen.reduce(function (sum, file) {
    return sum + file.size
  }, 0)
  if (totalSize > 1024 * 1024 * 1024)
    return showMsg('uploadmsg', '单次上传总大小不能超过 1 GB。', true)
  uploadInProgress = true
  uploadAutoReady = false
  uploadRetry.classList.add('hidden')
  csv.disabled = true
  mff.disabled = true
  rate.disabled = true
  units.disabled = true
  filename.disabled = true
  folder.disabled = true
  uploadDropzone.classList.add('uploading')
  uploadWorkflow.classList.add('hidden')
  uploadComplete.classList.add('hidden')
  var uploadingState = document.getElementById('uploadingState')
  if (uploadingState) uploadingState.classList.remove('hidden')
  cancelling = false
  cancelTransfer.hidden = false
  cancelTransfer.disabled = false
  cancelTransfer.textContent = '取消上传'
  updateUploadProgress(1, '正在初始化分片上传…')
  renderUploadSteps(3)
  var uploadSucceeded = false
  try {
    var result = await uploadChunked(selection)
    uploadSucceeded = true
    csv.value = ''
    mff.value = ''
    rate.value = ''
    units.value = ''
    filename.value = ''
    selected = result.id
    uploadCompleteText.textContent =
      '已导入“' +
      (result.name || selection.primary.file.name) +
      '”，识别到 ' +
      result.metadata.channels.length +
      ' 个 EEG 通道。'
    await refresh()
    document.getElementById('uploadedDetail').onclick = () => navigateFile(result.id)
    renderUploadSteps(4)
    if (uploadingState) uploadingState.classList.add('hidden')
    uploadWorkflow.classList.add('hidden')
    uploadComplete.classList.remove('hidden')
  } catch (e) {
    renderUploadSteps(2)
    if (uploadingState) uploadingState.classList.add('hidden')
    uploadWorkflow.classList.remove('hidden')
    showMsg(
      'uploadmsg',
      uploadSucceeded
        ? '文件已导入，但列表刷新失败；请刷新页面确认记录状态，避免重复上传。'
        : e.message + ' 文件未能完成导入；可手动重试。',
      true
    )
    if (e.message === '上传已取消') showMsg('uploadmsg','已取消，未生成记录。',false)
    if (!uploadSucceeded) uploadRetry.classList.remove('hidden')
  } finally {
    uploadInProgress = false
    csv.disabled = false
    mff.disabled = false
    rate.disabled = !selection.isCsv
    units.disabled = !selection.isCsv
    filename.disabled = false
    folder.disabled = false
    uploadDropzone.classList.remove('uploading')
  }
}
function autoUploadCsv () {
  if (uploadInProgress || !uploadAutoReady) return
  var selection = uploadSelection()
  if (selection.isCsv && Number(rate.value) > 0 && units.value.trim())
    uploadStrict()
}
function uploadAnother () {
  if (uploadInProgress) return
  activeUploadId = null
  uploadAutoReady = false
  uploadComplete.classList.add('hidden')
  uploadWorkflow.classList.remove('hidden')
  uploadmsg.classList.add('hidden')
  uploadRetry.classList.add('hidden')
  csv.value = ''
  mff.value = ''
  rate.value = ''
  units.value = ''
  filename.value = ''
  rate.disabled = true
  units.disabled = true
  filename.disabled = false
  csv.disabled = false
  mff.disabled = false
  document.getElementById('selectedFiles').textContent = '尚未选择文件'
  fileSelectionSummary.textContent = '支持多文件格式同时选择主文件和配套文件'
  updateUploadProgress(0, '正在上传并校验 EEG 文件…')
  renderUploadSteps(1)
}
function updateProcessingChecks () {
  if (!lastDetail || Number(lastDetail.id) !== Number(selected)) return false
  var m = lastDetail.metadata || {},
    ny = Number(m.sampling_rate_hz) / 2,
    unitsSummary = Array.from(new Set(m.units || [])).join('、') || '未知',
    duration = Number(m.duration_seconds),
    lo = low.value.trim() === '' ? null : Number(low.value),
    hi = high.value.trim() === '' ? null : Number(high.value),
    nt = notch.value.trim() === '' ? null : Number(notch.value),
    layout = document.getElementById('montage').value,
    positions = Object.keys(m.channel_positions || {}),
    bad = document
      .getElementById('badChannels')
      .value.split(',')
      .map(function (x) {
        return x.trim()
      })
      .filter(Boolean),
    flatItem = ((lastDetail.quality && lastDetail.quality.items) || []).find(
      function (item) {
        return item.id === 'flat_channels'
      }
    ),
    flatChannels = (flatItem && flatItem.channels) || [],
    ref = document.getElementById('referenceMode').value,
    refs = document
      .getElementById('referenceChannels')
      .value.split(',')
      .map(function (x) {
        return x.trim()
      })
      .filter(Boolean),
    tmin = Number(document.getElementById('epochStart').value),
    tmax = Number(document.getElementById('epochEnd').value),
    bmin = Number(document.getElementById('baselineStart').value),
    bmax = Number(document.getElementById('baselineEnd').value),
    threshold = Number(document.getElementById('rejectThreshold').value),
    events =
      (eventCacheByFile[selected] && eventCacheByFile[selected].events) || [],
    labels = Array.from(
      new Set(
        events.map(function (e) {
          return e.label
        })
      )
    ),
    chosen = appliedTasks.get(Number(selected))?.config.goal === 'erp'
      ? Object.keys(appliedTasks.get(Number(selected)).config.mapping)
      : document
      .getElementById('eventLabels')
      .value.split(',')
      .map(function (x) {
        return x.trim()
      })
      .filter(Boolean),
    checks = [],
    errors = []
  checks.push([
    '采样率 / 单位',
    m.sampling_rate_hz + ' Hz · ' + unitsSummary,
    Number.isFinite(ny)
  ])
  checks.push([
    '电极定位',
    layout === 'none'
      ? '明确选择不应用布局'
      : layout === 'recorded'
      ? positions.length + ' 个文件坐标'
      : layout,
    layout === 'none' || layout !== 'recorded' || positions.length > 0
  ])
  checks.push([
    '事件标注',
    useEvents() ? events.length + ' 条 · ' + labels.length + ' 种标签' : '连续分析，不使用事件',
    !useEvents() || events.length > 0
  ])
  checks.push(['原始文件', '只读保护已启用', true])
  if (lo !== null && (!Number.isFinite(lo) || lo <= 0 || lo >= ny))
    errors.push('高通频率必须大于 0 且低于 Nyquist 频率。')
  if (hi !== null && (!Number.isFinite(hi) || hi <= 0 || hi >= ny))
    errors.push('低通频率必须大于 0 且低于 Nyquist 频率。')
  if (lo === null && hi === null) errors.push('至少设置一个高通或低通频率。')
  if (can('processing.ica') && hi !== null && hi <= Math.max(1, lo || 1))
    errors.push('ICA 拟合使用至少 1 Hz 高通；低通频率必须高于拟合高通。')
  if (lo !== null && hi !== null && lo >= hi)
    errors.push('高通频率必须低于低通频率。')
  if (nt !== null && (!Number.isFinite(nt) || nt <= 0 || nt >= ny))
    errors.push('陷波频率必须大于 0 且低于 Nyquist 频率。')
  if ((can('analysis.psd') || can('analysis.bandpower')) && duration < 2) errors.push('记录至少需要 2 秒数据才能计算 Welch 功率谱。')
  if (layout === 'recorded' && !positions.length)
    errors.push(
      '记录没有电极坐标；请选择一个与通道标签匹配的标准布局，或明确选择不应用布局。'
    )
  if (
    layout === 'none' &&
    (bad.length ||
      (document.getElementById('detectFlatChannels').checked &&
        flatChannels.length))
  )
    errors.push(
      '当前记录存在待插值坏导，但选择了不应用布局；请选择可匹配的电极布局。'
    )
  if (
    bad.some(function (name) {
      return !(m.channels || []).includes(name)
    })
  )
    errors.push('手动坏导列表中包含当前记录不存在的通道。')
  if (
    ref === 'linked_mastoids' &&
    (refs.length < 2 ||
      refs.some(function (name) {
        return !(m.channels || []).includes(name)
      }))
  )
    errors.push('连接乳突参考需填写至少两个当前记录中存在的通道名。')
  const snapshot=assessments.get(Number(selected))
  if(snapshot){
    const p=snapshot.input.params
    if(p.highpass!==(lo??0)||p.lowpass!==(hi??0)||p.notch!==(nt??0)||snapshot.scope.includes('erp')!==useEvents())
      errors.push('参数或模式已改变，请重新评估或解除评估范围。')
  }
  const bound = appliedTasks.get(Number(selected))
  if (!eventCacheByFile[selected] && !bound && document.getElementById('eventMode').disabled) errors.push('正在读取事件，请稍候。')
  if (bound?.config.goal === 'erp' && (!useEvents() || eventCacheByFile[selected]?.active_version_id !== bound.event_version_id)) {
    errors.push('已应用的方案与当前事件版本不一致，请解除方案或重新配置。')
  }
  document.getElementById('epochInputs').classList.toggle('hidden', !useEvents())
  if (useEvents()) {
    if (!Number.isFinite(tmin) || !Number.isFinite(tmax) || tmin >= tmax)
      errors.push('事件分段开始时间必须是小于结束时间的有效数值。')
    if (
      !Number.isFinite(bmin) ||
      !Number.isFinite(bmax) ||
      bmin < tmin ||
      bmax > tmax ||
      bmin >= bmax
    )
      errors.push('基线范围必须位于事件分段内，且开始早于结束。')
    if (!Number.isFinite(threshold) || threshold <= 0)
      errors.push('坏段峰峰值阈值必须是正数。')
    if (
      chosen.some(function (label) {
        return !labels.includes(label)
      })
    )
      errors.push('筛选事件标签中有标签不存在于当前记录。')
  }
  if (
    (m.units || []).length &&
    new Set(
      m.units.map(function (unit) {
        return String(unit).trim().toLowerCase()
      })
    ).size > 1
  )
    errors.push('当前通道单位不一致；请先统一单位后再使用同一坏段阈值。')
  var valid = !errors.length
  preflight.innerHTML =
    checks
      .map(function (x) {
        return (
          '<div class="quality-row"><b>' +
          esc(x[0]) +
          '</b><span class="status ' +
          (x[2] ? 'good' : 'warn') +
          '">' +
          esc(x[1]) +
          '</span></div>'
        )
      })
      .join('') +
    (errors.length
      ? '<div class="callout warning processing-validation">' +
        errors.map(esc).join('<br>') +
        '</div>'
      : '<div class="callout processing-validation-ok">参数检查通过。' +
        (!useEvents() ? '连续分析将跳过 ERP。' : events.length
          ? '参与分段 '+events.filter(e=>!chosen.length || chosen.includes(e.label)).length+' / '+events.length+' 条。'
          : '当前没有可用事件，运行后仍可查看预处理和频谱结果，但不会生成 ERP。') +
        '</div>')
  runAnalysis.disabled =
    !can('analysis.run') || !valid ||
    !!(
      analysisByFile[selected] && analysisByFile[selected].status === 'running'
    )
  return valid
}
async function analyze (icaExclude) {
  if (!can('analysis.run')) return showMsg('procmsg', '当前账号没有运行分析权限。', true)
  if (!selected) return showMsg('procmsg', '请先选择一条记录。', true)
  if (!updateProcessingChecks())
    return showMsg('procmsg', '请先修正运行前检查中标出的参数问题。', true)
  var fileId = Number(selected)
  saveRecordSettings()
  var startedAt = Date.now()
  var state = {
    status: 'running',
    stage: 'queued',
    progress: 0,
    message: '正在提交分析任务…',
    startedAt: startedAt
  }
  analysisByFile[fileId] = state
  renderAnalysisState(state)
  var progress = document.getElementById('analysisProgress'),
    bar = document.getElementById('analysisProgressBar'),
    percent = document.getElementById('analysisProgressPercent'),
    title = document.getElementById('analysisProgressTitle'),
    message = document.getElementById('analysisProgressMessage'),
    elapsed = document.getElementById('analysisElapsed')
  var tick = setInterval(function () {
    if (
      Number(selected) === fileId &&
      analysisByFile[fileId] &&
      analysisByFile[fileId].status === 'running'
    ) {
      elapsed.textContent =
        '已用时 ' + Math.floor((Date.now() - startedAt) / 1000) + ' 秒'
    }
  }, 500)
  function updateState (next) {
    analysisByFile[fileId] = next
    if (Number(selected) === fileId) renderAnalysisState(next)
    if (currentView === 'reports' && next.status === 'complete') loadReports()
  }
  try {
    var job = await api('/api/files/' + fileId + '/analyze', {
      method: 'POST',
      body: JSON.stringify({
        background: true,
        ica_exclude: can('processing.ica') && Array.isArray(icaExclude) ? icaExclude : [],
        low_hz: low.value.trim() ? Number(low.value) : null,
        high_hz: high.value.trim() ? Number(high.value) : null,
        notch_hz: notch.value.trim() ? Number(notch.value) : null,
        layout: document.getElementById('montage').value,
        bad_channels: document
          .getElementById('badChannels')
          .value.split(',')
          .map(function (x) {
            return x.trim()
          })
          .filter(Boolean),
        detect_flat_channels:
          document.getElementById('detectFlatChannels').checked,
        reference: can('processing.reference') ? document.getElementById('referenceMode').value : 'recorded',
        reference_channels: !can('processing.reference') ? [] : document
          .getElementById('referenceChannels')
          .value.split(',')
          .map(function (x) {
            return x.trim()
          })
          .filter(Boolean),
        analysis_mode: useEvents() ? 'event' : 'continuous',
        event_version_id: useEvents() ? eventCacheByFile[selected].active_version_id : null,
        assessment_snapshot_id: assessments.get(fileId)?.id,
        paradigm_id: appliedTasks.get(fileId)?.id,
        event_labels: !useEvents() ? [] : appliedTasks.has(fileId)
          ? Object.keys(appliedTasks.get(fileId).config.mapping) : document
          .getElementById('eventLabels')
          .value.split(',')
          .map(function (x) {
            return x.trim()
          })
          .filter(Boolean),
        epoch_tmin: Number(document.getElementById('epochStart').value),
        epoch_tmax: Number(document.getElementById('epochEnd').value),
        baseline_tmin: Number(document.getElementById('baselineStart').value),
        baseline_tmax: Number(document.getElementById('baselineEnd').value),
        reject_peak_to_peak: Number(
          document.getElementById('rejectThreshold').value
        )
      })
    })
    if (job?.derived_version) {
      updateState({
        status: 'complete',
        stage: 'complete',
        progress: 100,
        message: '分析完成；原始记录未修改。',
        result: job,
        finishedAt: Date.now()
      })
      if (currentView === 'processing' && Number(selected) === fileId) navigate('results')
      return
    }
    if (!job || !job.job_id) {
      throw new Error(
        (job && job.detail) || '分析接口未返回任务编号或可用结果。'
      )
    }
    while (job.status === 'queued' || job.status === 'running') {
      state = {
        status: 'running',
        stage: job.stage || 'queued',
        progress: Math.max(0, Math.min(100, Number(job.progress) || 0)),
        message: job.message || '正在处理 EEG 记录。',
        startedAt: startedAt
      }
      updateState(state)
      bar.style.width = state.progress + '%'
      percent.textContent = state.progress + '%'
      title.textContent =
        job.status === 'queued'
          ? '等待分析任务'
          : '分析进行中 · ' + (job.stage || '运行中')
      message.textContent = state.message
      await new Promise(function (resolve) {
        setTimeout(resolve, 650)
      })
      job = await api('/api/analysis-jobs/' + encodeURIComponent(job.job_id))
      if (job.summary_only) {
        await refreshAccount()
        return
      }
    }
    if (job.status === 'complete') {
      updateState({
        status: 'complete',
        stage: 'complete',
        progress: 100,
        message: job.message || '分析完成；原始记录未修改。',
        jobId: job.job_id,
        result: job.result,
        finishedAt: Date.now()
      })
    } else {
      var failure = {
        status: 'failed',
        file_id: fileId,
        stage: job.stage || 'unknown',
        error: job.error || job.message || '服务未返回失败原因。',
        source_metadata:
          job.source_metadata ||
          (lastDetail &&
            Number(lastDetail.id) === fileId &&
            lastDetail.metadata) ||
          null,
        partial_result: job.partial_result || {},
        created_at: new Date().toISOString()
      }
      updateState({
        status: 'failed',
        stage: failure.stage,
        progress: Number(job.progress) || 0,
        message:
          '分析失败（阶段：' + (job.stage || '未知') + '）：' + failure.error,
        failure: failure,
        finishedAt: Date.now()
      })
    }
    if (currentView === 'processing' && Number(selected) === fileId) navigate('results')
  } catch (e) {
    var failure = {
      status: 'failed',
      file_id: fileId,
      stage: 'submit',
      error: e.message,
      source_metadata:
        lastDetail && Number(lastDetail.id) === fileId
          ? lastDetail.metadata
          : null,
      partial_result: {},
      created_at: new Date().toISOString()
    }
    updateState({
      status: 'failed',
      stage: 'submit',
      progress: 0,
      message: '分析失败（提交阶段）：' + e.message,
      failure: failure,
      finishedAt: Date.now()
    })
    if (currentView === 'processing' && Number(selected) === fileId) navigate('results')
  } finally {
    clearInterval(tick)
    if (Number(selected) === fileId) {
      runAnalysis.disabled = false
      updateProcessingChecks()
    }
  }
}
function renderPreprocessingSummary (d) {
  var prep = d.preprocessing || {},
    event = d.event_related || {}
  if (!Object.keys(prep).length && !Object.keys(event).length) return
  var groups = event.groups || {},
    accepted = 0,
    rejected = 0
  Object.keys(groups).forEach(function (label) {
    accepted += Number(groups[label].accepted_epochs) || 0
    rejected += Number(groups[label].rejected_epochs) || 0
  })
  var located = (prep.positioned_channels || []).length,
    total = located + (prep.unpositioned_channels || []).length,
    refs = (prep.reference_channels || []).length
      ? '（' + prep.reference_channels.join(', ') + '）'
      : '',
    summary =
      (d.paradigm ? taskTitle(d.paradigm) + ' · ' : '') +
      '布局 ' +
      (prep.layout || '未提供') +
      ' · 坐标通道 ' +
      located +
      '/' +
      total +
      ' · 坏导插值 ' +
      ((prep.interpolated_channels || []).join(', ') || '无') +
      ' · 重参考 ' +
      (prep.reference || '未提供') +
      refs +
      (d.event_context?.analysis_mode === 'continuous' ? ' · 连续分析，已跳过 ERP' :
       d.event_context?.event_version_id ? ' · 事件版本 #' + d.event_context.event_version_id + ' · 选中 ' + d.event_context.selected_count + ' · 过滤 ' + (d.event_context.source_count - d.event_context.selected_count) : '') +
      (can('analysis.erp') && d.event_context?.analysis_mode !== 'continuous' ? ' · ERP 通过/拒绝 ' + accepted + '/' + rejected + ' 段' : '') +
      (can('processing.ica') ? ' · ICA ' + (prep.ica
        ? prep.ica.components + ' 成分 / 排除 ' + (prep.ica.excluded_components || []).length + ' 个'
        : '未完成') : '')
  document
    .getElementById('resultProvenance')
    .insertAdjacentHTML(
      'afterbegin',
      '<article class="result-provenance-step"><strong>预处理摘要</strong><span>' +
        esc(summary) +
        '</span></article>'
    )
}
function renderEventRelated (data) {
  var eventSelect = document.getElementById('erpEvent'),
    channelSelect = document.getElementById('erpChannel'),
    meta = document.getElementById('erpMeta'),
    canvas = document.getElementById('erpCanvas'),
    groups = (data && data.groups) || {},
    labels = Object.keys(groups)
  eventSelect.innerHTML = ''
  channelSelect.innerHTML = ''
  if (canvas) {
    var ctx = canvas.getContext('2d')
    ctx.clearRect(0, 0, canvas.width, canvas.height)
  }
  if (!data) {
    meta.textContent = '尚无事件分析结果。'
    return
  }
  var totals = labels.reduce(
    function (sum, label) {
      var group = groups[label] || {}
      sum.accepted += Number(group.accepted_epochs) || 0
      sum.rejected += Number(group.rejected_epochs) || 0
      return sum
    },
    { accepted: 0, rejected: 0 }
  )
  meta.textContent =
    (data.message || '事件相关结果') +
    ' · 窗 ' +
    (data.epoch_seconds || []).join('～') +
    ' s · 基线 ' +
    (data.baseline_seconds || []).join('～') +
    ' s · 通过 ' +
    totals.accepted +
    ' 段 · 拒绝 ' +
    totals.rejected +
    ' 段 · 峰峰值阈值 ' +
    (data.rejection_peak_to_peak ?? '—') +
    ' ' +
    (data.rejection_unit || '')
  if (!labels.length) {
    eventSelect.innerHTML = '<option value="">无可用事件</option>'
    channelSelect.innerHTML = '<option value="">无可用通道</option>'
    return
  }
  eventSelect.innerHTML = labels
    .map(function (label) {
      return (
        '<option value="' +
        esc(label) +
        '">' +
        esc(label) +
        ' · ' +
        (Number(groups[label].accepted_epochs) || 0) +
        ' 段</option>'
      )
    })
    .join('')
  var first = groups[labels[0]] || {},
    channels = Object.keys(first.channels || {})
  channelSelect.innerHTML = channels
    .map(function (name) {
      return '<option value="' + esc(name) + '">' + esc(name) + '</option>'
    })
    .join('')
  if (!channels.length) {
    channelSelect.innerHTML = '<option value="">无可用 ERP 波形</option>'
    return
  }
  changeERPSelection()
}
function changeERPSelection () {
  var data =
      (lastAnalysis && lastAnalysis.event_related) ||
      (lastFailureReport &&
        lastFailureReport.partial_result &&
        lastFailureReport.partial_result.event_related),
    label = document.getElementById('erpEvent').value,
    channel = document.getElementById('erpChannel').value,
    group = data && data.groups && data.groups[label],
    values = group && group.channels && group.channels[channel]
  if (data && values)
    drawERP(data.time_seconds || [], values, data.rejection_unit || 'unit')
}
function drawERP (times, values, unit) {
  var c = document.getElementById('erpCanvas'),
    g = c.getContext('2d'),
    w = c.width,
    h = c.height,
    left = 70,
    right = 24,
    top = 24,
    bottom = 48,
    plotW = w - left - right,
    plotH = h - top - bottom,
    n = Math.min(times.length, values.length),
    xmin = n ? Number(times[0]) : -0.2,
    xmax = n ? Number(times[n - 1]) : 0.8,
    maxAbs = 0
  g.clearRect(0, 0, w, h)
  for (var i = 0; i < n; i++)
    if (Number.isFinite(values[i]))
      maxAbs = Math.max(maxAbs, Math.abs(values[i]))
  if (!maxAbs) maxAbs = 1
  maxAbs *= 1.12
  g.font = '13px sans-serif'
  g.fillStyle = '#716a80'
  g.strokeStyle = '#e8e3ef'
  g.lineWidth = 1
  for (var j = 0; j < 5; j++) {
    var y = top + (j * plotH) / 4
    g.beginPath()
    g.moveTo(left, y)
    g.lineTo(w - right, y)
    g.stroke()
    g.fillText((maxAbs - (2 * maxAbs * j) / 4).toPrecision(3), 8, y + 4)
  }
  var zeroX = left + ((0 - xmin) / (xmax - xmin)) * plotW
  g.strokeStyle = '#b9afc9'
  g.setLineDash([5, 4])
  g.beginPath()
  g.moveTo(zeroX, top)
  g.lineTo(zeroX, h - bottom)
  g.stroke()
  g.setLineDash([])
  g.strokeStyle = '#7138f5'
  g.lineWidth = 2
  g.beginPath()
  for (var k = 0; k < n; k++) {
    var px = left + ((Number(times[k]) - xmin) / (xmax - xmin)) * plotW,
      py = top + ((maxAbs - Number(values[k])) / (2 * maxAbs)) * plotH
    if (k === 0) g.moveTo(px, py)
    else g.lineTo(px, py)
  }
  g.stroke()
  g.fillStyle = '#716a80'
  g.fillText(xmin.toFixed(2) + ' s', left, h - 14)
  g.fillText('0 s', zeroX - 10, h - 14)
  g.fillText(xmax.toFixed(2) + ' s', w - right - 54, h - 14)
  g.fillText('振幅（' + unit + '）', 8, 15)
  g.fillText('时间（秒）', w / 2 - 30, h - 4)
}
function renderResultDiagnostics (d) {
  var q = d.quality || {},
    coverage = q.coverage_percent
  document.getElementById('resultQualityCoverage').textContent =
    coverage == null ? '覆盖率未知' : '检查覆盖率 ' + coverage + '%'
  document.getElementById('resultQualityNote').textContent =
    (q.interpretation || '科研初筛指标') +
    ' · 配置 ' +
    qualityConfigLabel(q.config_version)
  var items = Array.isArray(q.items) ? q.items : []
  document.getElementById('resultQualityItems').innerHTML =
    items
      .map(function (item) {
        var assessed = item.score != null,
          status = assessed ? Number(item.score).toFixed(1) + ' 分' : '未评估',
          detail =
            item.reason ||
            (item.channels && item.channels.length
              ? '涉及通道：' + item.channels.join(', ')
              : '')
        return (
          '<article class="result-quality-item"><div><strong>' +
          esc(qualityMetricLabel(item.id)) +
          '</strong><span class="status ' +
          (assessed ? 'good' : 'warn') +
          '">' +
          esc(status) +
          '</span></div><small>' +
          esc(
            detail ||
              (assessed ? '已纳入覆盖率计算' : '当前规则未配置或不可评估')
          ) +
          '</small></article>'
        )
      })
      .join('') || '<div class="empty">接口未返回质量检查明细。</div>'
  var provenance = Array.isArray(d.provenance) ? d.provenance : []
  document.getElementById('resultProvenance').innerHTML = provenance.length
    ? provenance
        .map(function (step) {
          var params = step.parameters || {}
          return (
            '<article class="result-provenance-step"><strong>' +
            esc(step.step || '处理步骤') +
            '</strong><span>' +
            esc(
              Object.keys(params).length
                ? Object.entries(params)
                    .map(function (x) {
                      return x[0] + '=' + x[1]
                    })
                    .join(' · ')
                : '未提供参数'
            ) +
            '</span></article>'
          )
        })
        .join('')
    : '<div class="callout">当前结果未提供处理步骤元数据。</div>'
}
function showAnalysis (d) {
  resultEmpty.classList.add('hidden')
  resultPanel.classList.remove('hidden')
  document.getElementById('resultFailure').classList.add('hidden')
  resultVersion.textContent = '版本 ' + d.derived_version
  var channels = d.channel_bandpower || [],
    specSelect = document.getElementById('spectrumChannel')
  specSelect.innerHTML = channels
    .map(function (item) {
      return (
        '<option value="' +
        esc(item.channel) +
        '">' +
        esc(item.channel) +
        '</option>'
      )
    })
    .join('')
  if (d.spectrum) {
    specSelect.value = d.spectrum.channel
    spectrumMeta.textContent =
      d.spectrum.method +
      ' · 通道 ' +
      d.spectrum.channel +
      ' · ' +
      d.spectrum.unit +
      ' · ' +
      d.spectrum.window_seconds +
      ' s Hann 窗 / ' +
      Math.round(d.spectrum.overlap * 100) +
      '% 重叠'
    draw(
      'specCanvas',
      d.spectrum.frequencies_hz,
      d.spectrum.psd,
      'Hz',
      Math.min(40, d.spectrum.frequencies_hz.at(-1))
    )
  }
  var quality = d.quality || {},
    meta = d.source_metadata || {}
  renderResultDiagnostics(d)
  renderPreprocessingSummary(d)
  renderEventRelated(d.event_related)
  document.getElementById('resultSummary').innerHTML = [
    ['通道数', meta.channels?.length ?? (channels.length || '未知')],
    [
      '采样率',
      (meta.sampling_rate_hz || '未知') + (meta.sampling_rate_hz ? ' Hz' : '')
    ],
    ['记录时长', formatDuration(meta.duration_seconds)],
    [
      '质量检查覆盖率',
      quality.coverage_percent == null ? '未知' : quality.coverage_percent + '%'
    ],
    ['质量分数', quality.score == null ? '未计算' : quality.score + ' / 100']
  ]
    .filter(x => can('quality.read') || !x[0].startsWith('质量'))
    .map(function (x) {
      return (
        '<article class="result-kpi"><span>' +
        esc(x[0]) +
        '</span><strong>' +
        esc(x[1]) +
        '</strong></article>'
      )
    })
    .join('')
  var bands = Object.entries(d.bandpower?.bands || {})
  bandCards.innerHTML = bands
    .map(function (x) {
      var p = x[1].power
      return (
        '<article class="result-band"><span>' +
        esc(x[0]) +
        '</span><strong>' +
        (p == null ? '无法计算' : Number(p).toPrecision(5)) +
        '</strong><small>' +
        x[1].range_hz.join('–') +
        ' Hz · ' +
        esc((d.spectrum?.unit || channels[0]?.unit || '').replace('/Hz', '')) +
        '</small></article>'
      )
    })
    .join('')
  var heads = bands
    .map(function (x) {
      return (
        '<th>' +
        esc(x[0]) +
        '<small>' +
        x[1].range_hz.join('–') +
        ' Hz</small></th>'
      )
    })
    .join('')
  var rows = channels
    .map(function (item) {
      return (
        '<tr><th>' +
        esc(item.channel) +
        '</th>' +
        bands
          .map(function (x) {
            var val = item.bands?.[x[0]]?.power
            return (
              '<td>' +
              (val == null ? '—' : Number(val).toPrecision(5)) +
              '</td>'
            )
          })
          .join('') +
        '</tr>'
      )
    })
    .join('')
  document.getElementById('bandTable').innerHTML =
    '<thead><tr><th>通道</th>' +
    heads +
    '</tr></thead><tbody>' +
    rows +
    '</tbody>'
  changeSpectrumChannel()
}
function showAnalysisFailure (report) {
  resultEmpty.classList.add('hidden')
  resultPanel.classList.remove('hidden')
  document.getElementById('resultFailure').classList.remove('hidden')
  document.getElementById('resultStatusTitle').textContent =
    '分析失败 · 已完成内容仍可查看'
  document.getElementById('resultFailureMessage').textContent =
    report.error || '任务未能完成。'
  var partial = report.partial_result || {},
    meta = report.source_metadata || {},
    spectrum = partial.spectrum || null,
    channels = partial.channel_bandpower || []
  resultVersion.textContent = '失败阶段：' + (report.stage || '未知')
  document.getElementById('resultFailureDetails').innerHTML =
    '<span>阶段：' +
    esc(report.stage || '未知') +
    '</span><span>通道：' +
    esc((meta.channels || []).length || channels.length || '未知') +
    '</span><span>采样率：' +
    esc(meta.sampling_rate_hz ? meta.sampling_rate_hz + ' Hz' : '未知') +
    '</span><span>时长：' +
    esc(
      meta.duration_seconds ? formatDuration(meta.duration_seconds) : '未知'
    ) +
    '</span>'
  var checks = partial.preprocessing_checks || {}
  if (Object.keys(checks).length)
    document
      .getElementById('resultFailureDetails')
      .insertAdjacentHTML(
        'beforeend',
        '<span>已完成检查：记录 ' +
          (checks.record_loaded ? '已载入' : '未完成') +
          ' · 通道 ' +
          esc(checks.channel_count || '—') +
          ' · 内嵌/关联事件 ' +
          esc(
            (checks.embedded_event_count || 0) +
              '/' +
              (checks.linked_event_count || 0)
          ) +
          '</span>'
      )
  document.getElementById('resultSummary').innerHTML = [
    ['状态', '失败'],
    ['失败阶段', report.stage || '未知'],
    ['通道数', (meta.channels || []).length || channels.length || '未知'],
    ['采样率', meta.sampling_rate_hz ? meta.sampling_rate_hz + ' Hz' : '未知'],
    [
      '记录时长',
      meta.duration_seconds ? formatDuration(meta.duration_seconds) : '未知'
    ]
  ]
    .filter(x => can('quality.read') || !x[0].startsWith('质量'))
    .map(function (x) {
      return (
        '<article class="result-kpi"><span>' +
        esc(x[0]) +
        '</span><strong>' +
        esc(x[1]) +
        '</strong></article>'
      )
    })
    .join('')
  renderResultDiagnostics({
    quality: partial.quality || {},
    provenance: partial.provenance || []
  })
  renderPreprocessingSummary(partial)
  renderEventRelated(partial.event_related)
  var specSelect = document.getElementById('spectrumChannel')
  specSelect.innerHTML = channels.length
    ? channels
        .map(function (item) {
          return (
            '<option value="' +
            esc(item.channel) +
            '">' +
            esc(item.channel) +
            '</option>'
          )
        })
        .join('')
    : '<option>' +
      esc(
        (spectrum && spectrum.channel) || partial.selected_channel || 'channel'
      ) +
      '</option>'
  specSelect.value =
    (spectrum && spectrum.channel) ||
    partial.selected_channel ||
    (channels[0] && channels[0].channel) ||
    ''
  if (spectrum && spectrum.frequencies_hz && spectrum.psd) {
    spectrumMeta.textContent =
      '部分结果 · ' +
      esc(spectrum.method || 'PSD') +
      ' · ' +
      esc(spectrum.channel || partial.selected_channel || '')
    draw(
      'specCanvas',
      spectrum.frequencies_hz,
      spectrum.psd,
      'Hz',
      Math.min(40, spectrum.frequencies_hz.at(-1))
    )
    var bands = Object.entries((partial.bandpower || {}).bands || {})
    bandCards.innerHTML =
      bands
        .map(function (x) {
          return (
            '<article class="result-band"><span>' +
            esc(x[0]) +
            '</span><strong>' +
            esc(
              x[1].power == null
                ? '无法计算'
                : Number(x[1].power).toPrecision(5)
            ) +
            '</strong><small>' +
            esc((x[1].range_hz || []).join('–')) +
            ' Hz</small></article>'
          )
        })
        .join('') || '<div class="empty">失败前尚未完成频带功率计算。</div>'
  } else {
    bandCards.innerHTML = '<div class="empty">失败前未生成可用功率谱。</div>'
    spectrumMeta.textContent = '未完成'
  }
  document.getElementById('bandTable').innerHTML = channels.length
    ? '<thead><tr><th>通道</th><th>已完成频带</th></tr></thead><tbody>' +
      channels
        .map(function (item) {
          return (
            '<tr><th>' +
            esc(item.channel) +
            '</th><td>' +
            esc(Object.keys(item.bands || {}).join(', ') || '未完成') +
            '</td></tr>'
          )
        })
        .join('') +
      '</tbody>'
    : '<tbody><tr><td>失败前没有完成通道汇总。</td></tr></tbody>'
  changeSpectrumChannel()
}
function changeSpectrumChannel () {
  var data =
    lastAnalysis ||
    (lastFailureReport && lastFailureReport.partial_result) ||
    null
  if (!data) return
  var selectedChannel = document.getElementById('spectrumChannel').value,
    item = (data.channel_bandpower || []).find(function (x) {
      return x.channel === selectedChannel
    })
  if (item) {
    if (item.psd && item.frequencies_hz?.length) {
      var spectrum = data.spectrum || {},
        windowSeconds = spectrum.window_seconds || 2,
        overlap = spectrum.overlap == null ? 0.5 : spectrum.overlap
      spectrumMeta.textContent =
        (lastAnalysis ? 'Welch' : '部分结果 · Welch') +
        ' · 通道 ' +
        item.channel +
        ' · ' +
        item.unit +
        ' · ' +
        windowSeconds +
        ' s Hann 窗 / ' +
        Math.round(overlap * 100) +
        '% 重叠'
      draw(
        'specCanvas',
        item.frequencies_hz,
        item.psd,
        'Hz',
        Math.min(40, item.frequencies_hz.at(-1))
      )
    }
    var bands = Object.entries(item.bands || {})
    bandCards.innerHTML =
      bands
        .map(function (x) {
          var value = x[1].power
          return (
            '<article class="result-band"><span>' +
            esc(x[0]) +
            '</span><strong>' +
            (value == null ? '无法计算' : Number(value).toPrecision(5)) +
            '</strong><small>' +
            esc((x[1].range_hz || []).join('–')) +
            ' Hz · ' +
            esc((item.unit || '').replace('/Hz', '')) +
            '</small></article>'
          )
        })
        .join('') || '<div class="empty">该通道尚未完成频带功率计算。</div>'
    return
  }
  if (data.spectrum && data.spectrum.channel === selectedChannel) {
    draw(
      'specCanvas',
      data.spectrum.frequencies_hz,
      data.spectrum.psd,
      'Hz',
      Math.min(40, data.spectrum.frequencies_hz.at(-1))
    )
    if (data.bandpower && data.bandpower.bands) {
      var summary = Object.entries(data.bandpower.bands)
      bandCards.innerHTML = summary
        .map(function (x) {
          return (
            '<article class="result-band"><span>' +
            esc(x[0]) +
            '</span><strong>' +
            (x[1].power == null
              ? '无法计算'
              : Number(x[1].power).toPrecision(5)) +
            '</strong><small>' +
            esc((x[1].range_hz || []).join('–')) +
            ' Hz</small></article>'
          )
        })
        .join('')
    }
  }
}
function draw (id, x, y, xlabel, xmax) {
  var c = document.getElementById(id),
    g = c.getContext('2d'),
    w = c.width,
    h = c.height
  g.clearRect(0, 0, w, h)
  var lim = Math.min(xmax || x[x.length - 1], x[x.length - 1]),
    max = Math.max.apply(
      null,
      y.filter(function (v, i) {
        return x[i] <= lim
      })
    )
  if (!isFinite(max) || max === 0) max = 1
  g.font = '12px sans-serif'
  g.strokeStyle = '#eeeaf3'
  g.fillStyle = '#716a80'
  for (var j = 0; j < 5; j++) {
    var yy = 20 + (j * (h - 55)) / 4
    g.beginPath()
    g.moveTo(52, yy)
    g.lineTo(w - 18, yy)
    g.stroke()
  }
  g.strokeStyle = '#7138f5'
  g.lineWidth = 1.7
  g.beginPath()
  var started = false
  for (var i = 0; i < x.length && x[i] <= lim; i++) {
    var px = 52 + (x[i] / lim) * (w - 70),
      py = 24 + (h - 62) * (1 - y[i] / max)
    if (!started) {
      g.moveTo(px, py)
      started = true
    } else g.lineTo(px, py)
  }
  g.stroke()
  g.fillText('0', 50, h - 10)
  g.fillText(lim.toFixed(0) + ' ' + xlabel, w - 90, h - 10)
  g.fillText('功率密度', 8, 15)
}
function initializeRawEeg (fileId, meta) {
  if (!fileId || !meta.channels || !meta.channels.length) return
  fileId = Number(fileId)
  if (rawEegFileId === fileId) return
  rawEegFileId = fileId
  rawEegData = null
  rawEegOrder = meta.channels.slice()
  rawEegVisible = rawEegOrder.slice()
  rawEegDuration = Number(meta.duration_seconds) || 0
  var host = document.getElementById('rawEegChannels'),
    unit = document.getElementById('rawEegUnit'),
    slider = document.getElementById('rawEegTime')
  if (!host) return
  host.innerHTML = meta.channels
    .map(function (name) {
      return (
        '<button type="button" class="raw-eeg-channel active" data-channel="' +
        esc(name) +
        '">' +
        esc(name) +
        '</button>'
      )
    })
    .join('')
  host.querySelectorAll('button').forEach(function (button) {
    button.addEventListener('click', function () {
      var name = button.dataset.channel
      if (rawEegVisible.includes(name)) {
        if (rawEegVisible.length === 1) return
        rawEegVisible = rawEegVisible.filter(function (x) {
          return x !== name
        })
        button.classList.remove('active')
      } else {
        rawEegVisible = rawEegOrder.filter(function (channel) {
          return rawEegVisible.includes(channel) || channel === name
        })
        button.classList.add('active')
      }
      loadRawEegWindow()
    })
  })
  unit.textContent = (meta.units || []).length
    ? Array.from(new Set(meta.units)).join(' / ')
    : '数据单位'
  slider.max = Math.max(
    0,
    rawEegDuration - Number(document.getElementById('rawEegWindow').value)
  )
  slider.value = 0
  document.getElementById('rawEegMeta').textContent =
    meta.channels.length +
    ' 个通道 · ' +
    meta.sampling_rate_hz +
    ' Hz · ' +
    (meta.units || []).join(', ') +
    ' · 原始信号只读显示'
  loadRawEegWindow()
}
function loadRawEegWindow () {
  if (!selected || !rawEegFileId) return
  var fileId = Number(selected),
    start = Number(document.getElementById('rawEegTime').value) || 0,
    windowSeconds = Number(document.getElementById('rawEegWindow').value) || 10,
    end = Math.min(rawEegDuration, start + windowSeconds),
    channels = rawEegVisible.slice(),
    filtered = can('processing.filter') && document
      .getElementById('rawEegFiltered')
      .classList.contains('active'),
    hp = filtered ? document.getElementById('rawEegHighpass').value : '',
    lp = filtered ? document.getElementById('rawEegLowpass').value : '',
    notchValue = filtered ? document.getElementById('rawEegNotch').value : '',
    reference = can('processing.reference') ? document.getElementById('rawEegMontage').value : 'recorded'
  document.getElementById('rawEegRange').textContent =
    start.toFixed(1) +
    '–' +
    end.toFixed(1) +
    ' 秒 / ' +
    rawEegDuration.toFixed(1) +
    ' 秒'
  document.getElementById('rawEegMeta').textContent =
    (filtered
      ? '滤波预览 · 高通 ' +
        (hp || '关闭') +
        ' Hz · 低通 ' +
        (lp || '关闭') +
        ' Hz · 陷波 ' +
        (notchValue || '关闭') +
        ' Hz · '
      : '原始信号 · ') + '只影响显示，不修改记录'
  var query =
    'channels=' +
    encodeURIComponent(channels.join(',')) +
    '&start=' +
    start +
    '&end=' +
    end +
    '&points=1800&reference=' +
    reference
  if (hp) query += '&highpass=' + encodeURIComponent(hp)
  if (lp) query += '&lowpass=' + encodeURIComponent(lp)
  if (notchValue) query += '&notch=' + encodeURIComponent(notchValue)
  api('/api/files/' + fileId + '/signal?' + query)
    .then(function (data) {
      if (Number(selected) !== fileId || Number(rawEegFileId) !== fileId) return
      rawEegData = data
      drawRawEeg()
      drawRawEegMarkers()
    })
    .catch(function (error) {
      if (Number(selected) === fileId)
        document.getElementById('rawEegMeta').textContent =
          '信号预览失败：' + error.message
    })
}
var rawEegLocalAnnotations = {}
function renderRawEegAnnotations () {
  var events =
      (eventCacheByFile[selected] && eventCacheByFile[selected].events) || [],
    local = rawEegLocalAnnotations[selected] || [],
    host = document.getElementById('rawEegAnnotations')
  if (!host) return
  host.innerHTML = '<strong>已确认事件 '+events.length+' 条 · 临时标注 '+local.length+' 条（不参与分析）</strong><div class="event-list-table"></div>'
  eventTable(host.lastElementChild, events.concat(local.map(e=>({...e,source:'临时标注'}))).sort((a,b)=>a.onset_seconds-b.onset_seconds), locateEvent)
  var er =
      (lastAnalysis && lastAnalysis.event_related) ||
      (lastFailureReport &&
        lastFailureReport.partial_result &&
        lastFailureReport.partial_result.event_related) ||
      {},
    rejected = er.rejected_events || []
  document.getElementById('rawEegRejectedCount').textContent = rejected.length
    ? '（' + rejected.length + ' 个分段被拒绝）'
    : '（分析后显示拒绝结果）'
  document.getElementById('rawEegEventHint').textContent =
    events.length + ' 条记录事件'
  drawRawEegMarkers()
}
function drawRawEegMarkers () {
  var canvas = document.getElementById('rawEegCanvas'),
    data = rawEegData
  if (!canvas || !data) return
  var g = canvas.getContext('2d'),
    left = 66,
    right = 14,
    plotW = canvas.width - left - right,
    start = Number(data.start_seconds),
    end = Number(data.end_seconds),
    height = canvas.height
  if (document.getElementById('rawEegShowEvents').checked) {
    var events = (
      (eventCacheByFile[selected] && eventCacheByFile[selected].events) ||
      []
    ).concat(rawEegLocalAnnotations[selected] || [])
    events.forEach(function (event) {
      var onset = Number(event.onset_seconds)
      if (onset < start || onset > end) return
      var x = left + ((onset - start) / (end - start)) * plotW
      g.strokeStyle = '#7138f5'
      g.lineWidth = 1
      g.beginPath()
      g.moveTo(x, 8)
      g.lineTo(x, height - 24)
      g.stroke()
      g.fillStyle = '#7138f5'
      g.textAlign = 'left'
      g.fillText(String(event.label || '事件'), x + 3, 18)
    })
  }
  if (document.getElementById('rawEegShowRejected').checked) {
    var er =
        (lastAnalysis && lastAnalysis.event_related) ||
        (lastFailureReport &&
          lastFailureReport.partial_result &&
          lastFailureReport.partial_result.event_related) ||
        {},
      rejected = er.rejected_events || []
    rejected.forEach(function (event) {
      var onset = Number(event.onset_seconds),
        tmin = Number((er.epoch_seconds || [-0.2, 0.8])[0]),
        tmax = Number((er.epoch_seconds || [-0.2, 0.8])[1]),
        lo = onset + tmin,
        hi = onset + tmax
      if (hi < start || lo > end) return
      var x1 = left + Math.max(0, (lo - start) / (end - start)) * plotW,
        x2 = left + Math.min(1, (hi - start) / (end - start)) * plotW
      g.fillStyle = 'rgba(239,68,68,.16)'
      g.fillRect(x1, 8, Math.max(1, x2 - x1), height - 32)
    })
  }
}
function drawRawEeg () {
  var canvas = document.getElementById('rawEegCanvas'),
    data = rawEegData
  if (!canvas || !data) return
  var channels = rawEegVisible,
    traces = data.traces.filter(function (trace) {
      return channels.includes(trace.channel)
    }),
    width = Math.max(640, canvas.clientWidth || 1100),
    rowHeight = 34,
    height = traces.length * rowHeight + 42
  canvas.width = width
  canvas.height = height
  var g = canvas.getContext('2d'),
    left = 66,
    right = 14,
    top = 8,
    plotW = width - left - right
  g.clearRect(0, 0, width, height)
  g.font = '12px sans-serif'
  var scale = Number(document.getElementById('rawEegSensitivity').value) || 70
  if (!(scale > 0)) scale = 70
  var colors = ['#45516a', '#594c67', '#405e69', '#664c4c']
  traces.forEach(function (trace, index) {
    var y = top + index * rowHeight + rowHeight / 2
    g.strokeStyle = '#ece8f1'
    g.beginPath()
    g.moveTo(left, y + rowHeight / 2)
    g.lineTo(width - right, y + rowHeight / 2)
    g.stroke()
    g.fillStyle = '#39445a'
    g.textAlign = 'right'
    g.fillText(trace.channel, left - 8, y + 4)
    g.strokeStyle = colors[index % colors.length]
    g.lineWidth = 1
    g.beginPath()
    var values = trace.values,
      n = values.length
    for (var j = 0; j < n; j++) {
      var x = left + (j / Math.max(1, n - 1)) * plotW,
        py =
          y -
          (Math.max(-scale, Math.min(scale, Number(values[j]))) / scale) *
            (rowHeight * 0.43)
      if (j === 0) g.moveTo(x, py)
      else g.lineTo(x, py)
    }
    g.stroke()
  })
  g.textAlign = 'center'
  g.fillStyle = '#687286'
  g.strokeStyle = '#ddd8e5'
  for (var tick = 0; tick <= 10; tick++) {
    var x = left + (plotW * tick) / 10
    g.beginPath()
    g.moveTo(x, top)
    g.lineTo(x, height - 24)
    g.stroke()
    g.fillText(
      (
        Number(data.start_seconds) +
        ((Number(data.end_seconds) - Number(data.start_seconds)) * tick) / 10
      ).toFixed(1),
      x,
      height - 8
    )
  }
  g.textAlign = 'left'
  g.fillText('时间（秒）', left, height - 8)
}
function clearRawEegView () {
  rawEegFileId = null
  rawEegData = null
  rawEegVisible = []
  rawEegOrder = []
  rawEegDuration = 0
  var canvas = document.getElementById('rawEegCanvas'),
    host = document.getElementById('rawEegChannels'),
    slider = document.getElementById('rawEegTime')
  if (canvas) {
    canvas.width = 0
    canvas.height = 0
  }
  if (host) host.innerHTML = ''
  if (slider) {
    slider.value = 0
    slider.max = 0
  }
  document.getElementById('rawEegMeta').textContent =
    '正在读取所选记录的信号信息…'
  document.getElementById('rawEegRange').textContent = '0–0 秒'
}
processFile.addEventListener('change', clearRawEegView)
function scheduleRawEegLoad () {
  if (rawEegTimer) clearTimeout(rawEegTimer)
  rawEegTimer = setTimeout(loadRawEegWindow, 180)
}
document
  .getElementById('rawEegTime')
  ?.addEventListener('input', scheduleRawEegLoad)
document
  .getElementById('rawEegWindow')
  ?.addEventListener('change', function () {
    var slider = document.getElementById('rawEegTime')
    slider.max = Math.max(0, rawEegDuration - Number(this.value))
    slider.value = Math.min(Number(slider.value), Number(slider.max))
    loadRawEegWindow()
  })
document
  .getElementById('rawEegSensitivity')
  ?.addEventListener('input', function () {
    drawRawEeg()
    drawRawEegMarkers()
  })
;['rawEegHighpass', 'rawEegLowpass', 'rawEegNotch', 'rawEegMontage'].forEach(
  function (id) {
    document.getElementById(id).addEventListener('change', scheduleRawEegLoad)
  }
)
;['rawEegOriginal', 'rawEegFiltered'].forEach(function (id) {
  document.getElementById(id).addEventListener('click', function () {
    document
      .getElementById('rawEegOriginal')
      .classList.toggle('active', id === 'rawEegOriginal')
    document
      .getElementById('rawEegFiltered')
      .classList.toggle('active', id === 'rawEegFiltered')
    loadRawEegWindow()
  })
})
;['rawEegShowRejected', 'rawEegShowEvents'].forEach(function (id) {
  document.getElementById(id).addEventListener('change', function () {
    drawRawEeg()
    drawRawEegMarkers()
  })
})
document
  .getElementById('rawEegAnnotate')
  .addEventListener('click', function () {
    if (!selected) return
    var label = prompt('输入当前时刻的事件/伪迹标签：')
    if (!label || !label.trim()) return
    var start = Number(document.getElementById('rawEegTime').value) || 0
    ;(
      rawEegLocalAnnotations[selected] ||
      (rawEegLocalAnnotations[selected] = [])
    ).push({ label: label.trim(), onset_seconds: start, duration_seconds: 0 })
    renderRawEegAnnotations()
  })
document.getElementById('rawEegPrev')?.addEventListener('click', function () {
  var slider = document.getElementById('rawEegTime'),
    win = Number(document.getElementById('rawEegWindow').value)
  slider.value = Math.max(0, Number(slider.value) - win)
  loadRawEegWindow()
})
document.getElementById('rawEegNext')?.addEventListener('click', function () {
  var slider = document.getElementById('rawEegTime'),
    win = Number(document.getElementById('rawEegWindow').value)
  slider.value = Math.min(Number(slider.max), Number(slider.value) + win)
  loadRawEegWindow()
})
window.addEventListener('resize', function () {
  drawRawEeg()
  drawRawEegMarkers()
})
const reportsUI = createReports({can,esc,user:()=>accountInfo,hasAnalysis:()=>!!(lastAnalysis||lastFailureReport)})
const loadReports = reportsUI.load
document.getElementById('resultReportButton').onclick = () => reportsUI.open(selected,analysisByFile[selected]?.jobId)
document.addEventListener('click', e => {
  const btn=e.target.closest('[data-generate-file]')
  if(btn) reportsUI.open(btn.dataset.generateFile)
})

async function canExport () {
  try {
    const user = await api('/api/me', { cache: 'no-store' })
    if (user.id === accountInfo.id && user.permissions.join() === accountInfo.permissions.join() && user.permissions.includes('analysis.export')) return true
    applyAccount(user)
    alert('当前账号没有导出分析明细的权限。')
  } catch (err) { alert(err.message) }
  return false
}
async function downloadJSON () {
  if (!await canExport()) return
  var output = lastAnalysis || lastFailureReport
  if (!output) {
    if (reportMsg) reportMsg.textContent = '尚无分析结果。'
    return
  }
  var blob = new Blob([JSON.stringify(output, null, 2)], {
      type: 'application/json'
    }),
    a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download =
    'eeg-analysis-' +
    (selected || output.file_id || 'result') +
    (lastFailureReport ? '-partial' : '') +
    '.json'
  a.click()
  URL.revokeObjectURL(a.href)
  if (reportMsg) reportMsg.textContent = '已导出当前分析结果 JSON。'
}
async function downloadBandCSV () {
  if (!can('analysis.bandpower') || !await canExport()) return
  var data = lastAnalysis || lastFailureReport
  if (!data) {
    if (reportMsg) reportMsg.textContent = '尚无分析结果。'
    return
  }
  var rows = [['channel', 'band', 'low_hz', 'high_hz', 'power', 'unit']],
    items =
      data.channel_bandpower ||
      (data.partial_result && data.partial_result.channel_bandpower) ||
      []
  items.forEach(function (item) {
    Object.entries(item.bands || {}).forEach(function (entry) {
      var b = entry[1]
      rows.push([
        item.channel,
        entry[0],
        (b.range_hz || [])[0] ?? '',
        (b.range_hz || [])[1] ?? '',
        b.power ?? '',
        (item.unit || '').replace('/Hz', '')
      ])
    })
  })
  var csv = rows
    .map(function (row) {
      return row
        .map(function (cell) {
          return '"' + String(cell).replace(/"/g, '""') + '"'
        })
        .join(',')
    })
    .join('\r\n')
  var a = document.createElement('a')
  a.href = URL.createObjectURL(
    new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' })
  )
  a.download =
    'eeg-bandpower-' + (selected || data.file_id || 'result') + '.csv'
  a.click()
  URL.revokeObjectURL(a.href)
  if (reportMsg)
    reportMsg.textContent = items.length
      ? '已导出频带功率 CSV。'
      : '当前没有可导出的频带功率数据；CSV 仅包含表头。'
}
var dropzone = document.getElementById('uploadDropzone')
;['dragenter', 'dragover'].forEach(function (type) {
  dropzone.addEventListener(type, function (event) {
    event.preventDefault()
    dropzone.classList.add('dragover')
  })
})
;['dragleave', 'drop'].forEach(function (type) {
  dropzone.addEventListener(type, function (event) {
    event.preventDefault()
    dropzone.classList.remove('dragover')
  })
})
dropzone.addEventListener('drop', function (event) {
  var transfer = new DataTransfer()
  Array.from(event.dataTransfer.files || []).forEach(function (file) {
    transfer.items.add(file)
  })
  csv.files = transfer.files
  document.getElementById('mff').value = ''
  updateFileSelection('files')
})
updateFileSelection()
var eventDropzone = document.getElementById('eventFileDropzone')
if (eventDropzone) {
  ;['dragenter', 'dragover'].forEach(function (type) {
    eventDropzone.addEventListener(type, function (event) {
      event.preventDefault()
      eventDropzone.classList.add('dragover')
    })
  })
  ;['dragleave', 'drop'].forEach(function (type) {
    eventDropzone.addEventListener(type, function (event) {
      event.preventDefault()
      eventDropzone.classList.remove('dragover')
    })
  })
  eventDropzone.addEventListener('drop', function (event) {
    var file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0]
    if (!file) return
    var transfer = new DataTransfer()
    transfer.items.add(file)
    document.getElementById('eventSourceFile').files = transfer.files
    readEventSourceFile(file)
  })
}
rate.addEventListener('change', autoUploadCsv)
units.addEventListener('change', autoUploadCsv)
;[low, high, notch].forEach(function (input) {
  input.addEventListener('input', function () {
    saveRecordSettings()
    updateProcessingChecks()
  })
})
;[
  'montage',
  'badChannels',
  'detectFlatChannels',
  'referenceMode',
  'referenceChannels',
  'eventLabels',
  'epochStart',
  'epochEnd',
  'baselineStart',
  'baselineEnd',
  'rejectThreshold'
].forEach(function (id) {
  var el = document.getElementById(id)
  el.addEventListener(
    el.type === 'checkbox' || el.tagName === 'SELECT' ? 'change' : 'input',
    function () {
      saveRecordSettings()
      updateProcessingChecks()
    }
  )
})
initRouter(routeFromLocation)
api('/api/me')
  .then(function (x) {
    start(x)
  })
  .catch(function () {
    auth.classList.remove('hidden')
  })

Object.assign(window, {
  authAction,
  start,
  logout,
  esc,
  showMsg,
  refresh,
  fileName,
  renderFolderOptions,
  renderSelectors,
  fileRows,
  renderFiles,
  resetRecordingsPage,
  changeRecordingsPage,
  changeRecordingsPageTo,
  changeRecordingsPageSize,
  jumpRecordingsPage,
  toggleEventRecord,
  openFileDetail,
  openDataPreprocessing,
  readEventSourceFile,
  renderProjects,
  startUpload,
  openProject,
  newFolder,
  closeFolderDialog,
  createFolderFromDialog,
  renderRoute,
  routeFromLocation,
  navigate,
  navigateProject,
  navigateUpload,
  navigateFile,
  backToProject,
  renderUploadSteps,
  uploadAnother,
  selectFile,
  renderQuality,
  renderPreflight,
  loadPreflight,
  updateFileSelection,
  uploadStrict,
  analyze,
  updateProcessingChecks,
  manageRecord,
  showAnalysis,
  showAnalysisFailure,
  renderResultDiagnostics,
  renderPreprocessingSummary,
  renderEventRelated,
  changeERPSelection,
  drawERP,
  changeSpectrumChannel,
  draw,
  openICAComponent,
  closeICAComponent,
  applyICAExclusions,
  downloadJSON,
  downloadBandCSV
})
