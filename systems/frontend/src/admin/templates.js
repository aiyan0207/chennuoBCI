import { api } from '../api/client.js'
import { date, escape, table } from './shared.js'

const endpoint = '/api/admin/report-templates'
const categories = {
  quality: '数据质量', preprocessing: '预处理', resting: '静息态脑电',
  erp: 'ERP 分析', comprehensive: '综合分析', custom: '自定义科研'
}
const states = { draft: '草稿', validated: '已验证', enabled: '已启用', disabled: '已停用' }
const options = (items, selected) => Object.entries(items).map(([key, label]) =>
  `<option value="${key}" ${key === selected ? 'selected' : ''}>${label}</option>`).join('')
const title = item => `${item.name}（#${item.id} · v${item.version}）`
const actions = { enable: '启用', disable: '停用', default: '设为默认', delete: '删除' }

export function mountTemplates ({ list, dialog, flash, add, refresh }) {
  let items = []
  let plans = []
  let revision = 0
  let category = ''
  let status = ''
  const planName = id => plans.find(p => p.id === id)?.name || id

  function row (item) {
    const builtin = item.format === 'builtin'
    const enabled = item.status === 'enabled'
    const blocked = item.reference_count ? '仍有报告引用' : item.status !== 'disabled' ? '请先停用' : ''
    const button = (action, label, reason = '') =>
      `<button data-action="${action}" ${reason ? `disabled title="${escape(reason)}"` : ''}
        class="${action === 'delete' ? 'admin-danger' : ''}">${label}</button>`
    const missing = item.file_ok ? '' : '请先恢复模板文件'
    return `<tr data-id="${Number(item.id)}">
      <td class="admin-wrap"><strong>${escape(item.name)}</strong>
        <div class="sub">#${item.id} · v${item.version} · ${builtin ? '内置' : 'DOCX'}</div>
        ${categories[item.category]}</td>
      <td>${states[item.status]}${item.is_default ? '<div class="validity">默认</div>' : ''}</td>
      <td class="admin-wrap">${builtin ? '全部版本' : escape(item.plan_ids.map(planName).join('、') || '未授权')}</td>
      <td>${item.reference_count} 份</td>
      <td class="admin-wrap">${item.file_ok ? '正常' :
        `<span class="admin-error">${escape(item.file_error || '文件异常')}，请从备份恢复同版文件 ${escape(item.relative_path || '')}</span>`}</td>
      <td>${builtin ? '—' : date(item.previewed_ok_at)}</td>
      <td><div class="template-actions">
      ${enabled && !item.is_default ? button('default', actions.default, missing) : ''}
      ${builtin ? '系统内置' : `
        ${button('preview', '试渲染', missing)}
        ${!enabled ? button('enable', '启用', missing || (!item.previewed_ok_at ? '请先通过双场景试渲染' : '')) : ''}
        ${item.status !== 'disabled' ? button('disable', '停用') : ''}
        ${button('plans', '授权版本', !enabled && !item.plan_ids.length ? '启用后可授权' : '')}
        ${button('upload', '上传新版')}
        ${!missing ? `<a href="${endpoint}/${item.id}/download" download>下载源文件</a>` : ''}
        ${button('delete', '删除', blocked)}
      `}</div></td></tr>`
  }

  function renderRows () {
    const filtered = items.filter(t => (!category || t.category === category) && (!status || t.status === status))
    list.querySelector('[data-rows]').innerHTML = filtered.length
      ? table(['模板 / 类型', '状态', '授权软件版本', '引用', '文件健康', '最近验证', '操作'], filtered.map(row).join(''))
      : '<p class="admin-empty">没有符合条件的模板</p>'
  }

  async function load () {
    const ticket = ++revision
    add.disabled = true
    list.textContent = '正在读取模板…'
    try {
      const [data, versions] = await Promise.all([api(endpoint), api('/api/admin/plans')])
      if (ticket !== revision || !list.isConnected) return
      items = data.items
      plans = versions
      const current = items.find(t => t.is_default)
      list.innerHTML = `<div class="admin-note"><strong>当前默认模板　${current ? escape(title(current)) : '未设置'}</strong>
        <div>已启用 ${data.active_count} 个模板。切换默认只影响新建报告，历史报告继续使用原模板。</div></div>
        <div class="admin-filters">
        <select aria-label="模板类型"><option value="">全部类型</option>${options(categories, category)}</select>
        <select aria-label="模板状态"><option value="">全部状态</option>${options(states, status)}</select>
        </div><div data-rows></div>`
      const [type, state] = list.querySelectorAll('select')
      type.onchange = () => { category = type.value; renderRows() }
      state.onchange = () => { status = state.value; renderRows() }
      renderRows()
      add.disabled = false
    } catch (error) {
      if (ticket === revision) list.innerHTML = `<p class="admin-error">${escape(error.message)}，请刷新重试。</p>`
    }
  }

  function panel (heading, html, wide = false) {
    dialog.classList.toggle('template-preview', wide)
    dialog.innerHTML = `<div class="admin-bar"><h2 id="adminTitle">${escape(heading)}</h2><button data-close>关闭</button></div>
      <div data-panel>${html}<p class="admin-error" role="alert"></p></div>`
    dialog.querySelector('[data-close]').onclick = () => dialog.close()
    if (!dialog.open) dialog.showModal()
    dialog.scrollTop = 0
    return dialog.querySelector('[data-panel]')
  }

  function submit (content, handler) {
    const form = content.querySelector('form')
    const error = content.querySelector('[role="alert"]')
    form.onsubmit = async event => {
      event.preventDefault()
      if (form.inert) return
      form.inert = true
      error.textContent = ''
      try {
        const message = await handler(new FormData(form))
        if (!message) return
        if (content.isConnected) dialog.close()
        flash.textContent = message
        await load()
      } catch (err) {
        error.textContent = err.message
      } finally {
        form.inert = false
      }
    }
  }

  function upload (item) {
    const content = panel(item ? '上传新版' : '上传模板', `<form class="template-upload">
      <p class="admin-note">${item ? `沿用 ${escape(title(item))} 所属系列，历史版本保持不变。` : '上传后自动使用两组模拟数据试渲染。'}仅限 5 MB 以内的 DOCX 文件。</p>
      <label>模板文件<input type="file" name="file" required accept=".docx"></label>
      <label>模板名称<input name="name" required maxlength="64" value="${escape(item?.name || '')}"></label>
      <label>报告类型<select name="category">${options(categories, item?.category || 'comprehensive')}</select></label>
      <label>版本说明<textarea name="note" maxlength="300"></textarea></label>
      <div class="admin-actions"><button class="primary">上传并试渲染</button></div></form>`)
    submit(content, async body => {
      const file = body.get('file')
      if (!/\.docx$/i.test(file.name) || file.size > 5 * 1024 * 1024 || !file.size) throw new Error('请选择有效的 DOCX 文件，大小不超过 5 MB')
      if (item) body.set('family_id', item.family_id)
      const uploaded = await api(endpoint, { method: 'POST', body })
      category = status = ''
      load()
      if (content.isConnected && dialog.open) preview(uploaded.id, uploaded.validation_summary || uploaded.scan || uploaded)
    })
  }

  async function preview (id, scan) {
    const content = panel('模板试渲染 · #' + id, `
      <details ${scan ? 'open' : ''}><summary>占位符与校验结果</summary><pre>${escape(JSON.stringify(scan || {}, null, 2))}</pre></details>
      <div data-result role="status">正在生成完整样例和最小权限样例…</div>`, true)
    const result = content.querySelector('[data-result]')
    try {
      const sample = await api(`${endpoint}/${id}/preview`, { method: 'POST' })
      load()
      if (!content.isConnected || !dialog.open) return
      result.innerHTML = `<p class="admin-note">双场景模拟验证通过。${escape((sample.warnings || []).join('；'))}</p>
        <div class="admin-inline"><button data-key="full">完整样例</button><button data-key="minimal">最小权限样例</button>
        <a target="_blank" rel="noopener">单独打开</a></div><iframe title="模拟报告预览"></iframe>`
      const buttons = result.querySelectorAll('button')
      const frame = result.querySelector('iframe')
      let url
      function show (key) {
        const bytes = Uint8Array.from(atob(sample[key]), char => char.charCodeAt(0))
        if (url) URL.revokeObjectURL(url)
        url = URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' }))
        frame.src = result.querySelector('a').href = url
        buttons.forEach(btn => btn.classList.toggle('primary', btn.dataset.key === key))
      }
      const cleanup = () => {
        if (url) URL.revokeObjectURL(url)
        observer.disconnect()
        dialog.removeEventListener('close', cleanup)
      }
      const observer = new MutationObserver(() => { if (!content.isConnected) cleanup() })
      observer.observe(dialog.parentNode, { childList: true, subtree: true })
      dialog.addEventListener('close', cleanup)
      buttons.forEach(btn => { btn.onclick = () => show(btn.dataset.key) })
      show('full')
    } catch (err) {
      result.innerHTML = `<p class="admin-error">${escape(err.message)}</p><button>重新试渲染</button>`
      result.querySelector('button').onclick = () => preview(id, scan)
    }
  }

  function authorize (item) {
    const content = panel('授权软件版本', `<p>${escape(title(item))}</p>
      <p class="admin-note">客户还需在软件版本等级中获得自定义模板权限。撤销授权将影响已生成报告的访问。</p>
      <form><div data-grants><section>${plans.map(plan =>
        `<label><input type="checkbox" name="plan" value="${escape(plan.id)}" ${item.plan_ids.includes(plan.id) ? 'checked' : ''}>
        ${escape(plan.name)}${!plan.active ? '（停用）' : !plan.grants.includes('report.custom_template') ? '（未开通模板功能）' : ''}</label>`
      ).join('')}</section></div><div class="admin-actions"><button class="primary">查看影响并保存</button></div></form>`)
    submit(content, async body => {
      const path = `${endpoint}/${item.id}/plans`
      const request = { method: 'PUT', body: JSON.stringify({ plan_ids: body.getAll('plan') }) }
      const check = await api(path + '?dry_run=true', request)
      if (!content.isConnected || !dialog.open || !confirm(`本次更新将影响 ${check.affected_count} 份历史报告，确认保存？`)) return
      await api(path, request)
      return '模板授权已更新'
    })
  }

  function change (action, item) {
    const note = {
      default: '只影响后续报告，无权使用此模板的客户将使用内置模板。',
      enable: '启用后，已获授权的版本可选择此模板。',
      disable: '不再允许新建，已有报告继续按权限访问。' + (item.is_default ? '默认模板将恢复为内置科研版。' : ''),
      delete: '删除后将清理该版本文件，此操作不可撤销。'
    }
    const content = panel(actions[action] + '模板', `<form><p>${escape(title(item))}</p><p>${note[action]}</p>
      <button class="${action === 'delete' ? 'admin-danger' : 'primary'}">确认${actions[action]}</button></form>`)
    submit(content, async () => {
      const path = endpoint + '/' + item.id
      if (action === 'delete') await api(path, { method: 'DELETE' })
      else await api(path + '/' + action, { method: 'POST' })
      return '模板已' + actions[action]
    })
  }

  list.onclick = event => {
    const button = event.target.closest('button[data-action]')
    if (!button) return
    const item = items.find(t => String(t.id) === button.closest('tr').dataset.id)
    const action = button.dataset.action
    flash.textContent = ''
    if (action === 'upload') upload(item)
    else if (action === 'preview') preview(item.id, item.validation_summary)
    else if (action === 'plans') authorize(item)
    else change(action, item)
  }
  add.onclick = () => upload()
  refresh.onclick = load
  load()
}
