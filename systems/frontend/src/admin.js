import { api } from './api/client.js'
import './styles/admin.css'
import { renderPurchases } from './purchases.js'

const tabs = { users: '用户管理', roles: '角色管理', permissions: '权限列表', packages: '套餐管理', orders: '购买记录', plans: '软件版本等级', audit: '操作日志' }
const actions = {
  'create-plan': '新增软件版本等级', 'edit-plan': '修改软件版本等级', 'delete-plan': '删除软件版本等级',
  'create-package': '新增套餐', 'set-package-active': '调整上下架', 'create-order': '确认购买', 'refund-order': '确认退款',
  bootstrap: '初始化管理员', plan: '调整软件版本等级', status: '修改状态', 'revoke-sessions': '强制下线',
  'create-user': '新增用户', 'edit-user': '修改用户', 'delete-user': '删除用户',
  'create-permission': '新增角色', 'edit-permission': '修改角色', 'delete-permission': '删除角色'
}
const escape = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')
const date = value => value ? new Date(value * 1000).toLocaleString('zh-CN', { hour12: false }) : '未记录'
const status = u => ({ active: '已启用', disabled: '已停用', deleted: '已删除' })[u.status]
const role = u => u.role === 'admin' ? '管理员' : '普通用户'
const accountPeriod = u => (u.starts_at ? date(u.starts_at) + ' 起，' : '') +
  (u.expires_at ? date(u.expires_at) + ' 截止' : '长期有效')
function accountBadge (u) {
  const state = u.account_state
  if (state !== 'active') return { pending: '未生效', expired: '已到期', disabled: '已停用' }[state] || status(u)
  const days = Math.ceil((u.expires_at * 1000 - Date.now()) / 86400000)
  if (!u.expires_at) return '正常'
  if (days <= 0) return '已到期'
  return `<span class="validity ${days <= 3 ? 'urgent' : days <= 7 ? 'soon' : ''}">剩余 ${days} 天</span>`
}
const resources = {
  'project.read': 'GET /folders', 'project.create': 'POST /folders',
  'recording.read': 'GET /files、/files/{id}', 'recording.upload': 'POST /files、分片上传 /uploads',
  'event.manage': 'POST /files/{id}/events、/events/import', 'quality.read': 'GET /files/{id}（质量）',
  'processing.read': 'GET /files/{id}/signal、/events', 'analysis.read': 'GET /analysis-jobs/{id}',
  'analysis.run': 'POST /files/{id}/analyze', 'analysis.export': '浏览器生成 JSON、CSV',
  'report.read': 'GET /reports', 'report.download': 'GET /reports/{id}/pdf'
}
const expiry = u => u.purchase ? date(u.purchase.expires_at) : u.plan_expires_at ? date(u.plan_expires_at) + (u.plan !== u.effective_plan ? '（已到期）' : '') : '长期有效'
function localDate (stamp) {
  if (!stamp) return ''
  const d = new Date(stamp * 1000)
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 19)
}
function table (headers, body) {
  return `<div class="tablewrap"><table><thead><tr>${headers.map(h => `<th>${h}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>`
}
function grantTree (container, catalog, dependencies, selected) {
  const boxes = new Map()
  for (const [code, label] of Object.entries(catalog)) {
    const row = document.createElement('label')
    const box = document.createElement('input')
    box.type = 'checkbox'
    box.checked = selected.includes(code)
    row.append(box, label)
    container.append(row)
    boxes.set(code, box)
  }
  function set (code, enabled) {
    boxes.get(code).checked = enabled
    for (const [key, box] of boxes) {
      const linked = enabled ? dependencies[code]?.includes(key) : dependencies[key]?.includes(code)
      if (linked && box.checked !== enabled) set(key, enabled)
    }
  }
  for (const [key, box] of boxes) box.onchange = () => set(key, box.checked)
  return () => [...boxes.keys()].filter(k => boxes.get(k).checked)
}

export function renderAdmin (tab, me) {
  const host = document.getElementById('view-admin')
  if (me.role !== 'admin') return
  const users = tab === 'users'
  const groups = tab === 'roles'
  const versions = tab === 'plans'
  const subject = users ? '用户' : versions ? '软件版本等级' : '角色'
  const hint = {
    users: '列表显示当前生效的授权。购买期间使用套餐角色，授权结束后恢复手动设置。',
    roles: '工作区只开放角色与软件版本等级共同允许的功能。修改角色会影响所有使用该角色的用户，包括套餐用户。内置角色只读。',
    permissions: '按角色查看页面、按钮和对应接口。需要调整权限时，请前往角色管理。系统管理员身份单独授予。',
    plans: '勾选每个版本允许的功能。用户只能使用版本与业务角色共同开放的功能。修改版本将同步影响已分配用户和购买该版本的用户。'
  }
  host.innerHTML = `<div class="pagehead"><h1>管理后台</h1><a href="#/home">返回分析工作区</a></div>
    <div class="admin-shell"><nav class="card admin-nav" aria-label="后台导航">
    ${Object.entries(tabs).map(([key, label]) => `<a href="#/admin/${key}" ${key === tab ? 'aria-current="page"' : ''}>${label}</a>`).join('')}
    </nav><section class="card admin-main">
    <div class="admin-bar"><h2>${tabs[tab]}</h2><div class="admin-inline"><button data-refresh>刷新</button>
    ${users || groups || versions ? `<button class="primary" data-add disabled>新增${subject}</button>` : ''}</div></div>
    <div class="admin-flash" role="status"></div>
    ${hint[tab] ? `<p class="admin-note">${hint[tab]}</p>` : ''}
    ${tab === 'plans' || tab === 'permissions' ? '' :
      `<form class="admin-filters"><input aria-label="搜索" name="q" maxlength="128" placeholder="${users ? '搜索用户名或编号' : groups ? '搜索角色名称' : '搜索操作者、目标或原因'}">
      ${users ? `<select name="plan" aria-label="软件版本等级"><option value="">全部软件版本等级</option></select>
      <select name="status" aria-label="状态"><option value="">全部状态</option><option value="active">已生效</option><option value="pending">未生效</option><option value="expired">已到期</option><option value="disabled">已停用</option></select>
      <select name="permission_id" aria-label="角色"><option value="">全部角色</option></select>` : ''}
      <button class="primary">查询</button><button type="reset">重置</button></form>`}
    <div data-list aria-live="polite"></div></section></div>
    ${users || groups || versions ? '<dialog aria-labelledby="adminTitle"></dialog>' : ''}`
  if (tab === 'packages' || tab === 'orders') {
    const main = host.querySelector('.admin-main')
    main.replaceChildren()
    return renderPurchases(tab, main)
  }
  const form = host.querySelector('form')
  const list = host.querySelector('[data-list]')
  const dialog = host.querySelector('dialog')
  if (dialog) dialog.onclose = () => { if (!dialog.open) dialog.replaceChildren() }
  const flash = host.querySelector('.admin-flash')
  const add = host.querySelector('[data-add]')
  let page = 1
  let seq = 0
  let perms
  let plans = []
  const plan = id => plans.find(p => p.id === id)?.name ?? id
  const groupName = id => id == null ? '默认角色' : perms.items.find(g => g.id === id)?.name || '#' + id
  const labels = codes => codes.map(k => perms.catalog[k] || k).join('、') || '无'
  function summary (u) {
    if (!u || !Object.keys(u).length) return '无'
    if (u.order_no) return [u.order_no, u.package_name, date(u.starts_at), date(u.expires_at), u.refunded_at ? '已退款' : ''].filter(Boolean).join(' · ')
    if (u.days) return [u.name, plan(u.plan), u.days + ' 天', u.active ? '上架' : '下架'].join(' · ')
    if (u.grants) return u.name + ' · ' + labels(u.grants)
    return [u.username, role(u), plan(u.plan), u.plan_expires_at ? date(u.plan_expires_at) : '长期有效',
      status(u), accountPeriod(u), u.permission_id != null ? '角色 #' + u.permission_id : '默认角色'].filter(Boolean).join(' · ')
  }
  function userRow (u) {
    return `<tr><td class="admin-wrap"><strong>${escape(u.username)}</strong><div class="sub">#${u.id} · ${role(u)}</div></td>
      <td class="admin-wrap">${escape(plan(u.effective_plan))}${u.purchase ? '<div class="sub">' + escape(u.purchase.package_name) + '</div>' : ''}</td><td class="admin-wrap">${escape(u.role_name ?? u.purchase?.role_name ?? groupName(u.permission_id))}</td><td class="admin-wrap">${accountPeriod(u)}</td>
      <td>${accountBadge(u)}</td><td>${date(u.last_login_at)}</td>
      <td><div class="admin-inline"><button data-id="${u.id}" data-action="detail">详情</button>
      ${u.role === 'admin' || u.status === 'deleted' ? '' : `<button data-id="${u.id}" data-action="edit">修改</button>
      <button class="admin-danger" data-id="${u.id}" data-action="delete">删除</button>`}</div></td></tr>`
  }
  function groupRow (g) {
    return `<tr><td class="admin-wrap"><strong>${escape(g.name)}</strong></td>
      <td class="admin-wrap">${escape(labels(g.grants))}</td><td>${g.user_count} 人</td>
      <td><div class="admin-inline">${g.builtin ? '<span class="badge">内置角色</span>' : `<button data-id="${g.id}" data-action="edit">修改</button>
      <button class="admin-danger" data-id="${g.id}" data-action="delete" ${g.user_count || g.linked_package ? 'disabled' : ''}>删除</button>`}</div>
       ${g.builtin ? '' : g.linked_package ? '<div class="sub">有关联套餐或未结束订单</div>' : g.user_count ? '<div class="sub">先解除用户分配</div>' : ''}</td></tr>`
  }
  function planRow (p) {
    const blocked = p.builtin || p.user_count || p.package_count || p.order_count
    return `<tr><td class="admin-wrap"><strong>${escape(p.name)}</strong>
      ${p.builtin ? '<div class="sub">' + (p.id === 'basic' ? '内置 · 默认版本' : '内置版本') + '</div>' : ''}</td>
      <td class="admin-wrap">${escape(labels(p.grants))}</td>
      <td>${p.user_count} 人 · ${p.package_count} 个套餐 · ${p.order_count} 笔订单</td>
      <td><div class="admin-inline"><button data-id="${escape(p.id)}" data-action="edit">修改</button>
      <button class="admin-danger" data-id="${escape(p.id)}" data-action="delete" ${blocked ? 'disabled' : ''}>删除</button></div>
      ${blocked ? '<div class="sub">' + (p.builtin ? '内置版本不可删除' : '仍有关联记录') + '</div>' : ''}</td></tr>`
  }
  function auditRow (a) {
    return `<tr><td>${date(a.created_at)}</td><td class="admin-wrap">${escape(a.actor)} → ${escape(a.target)}</td>
      <td>${escape(actions[a.action] || a.action)}</td><td class="admin-wrap">${a.action === 'revoke-sessions' ? '已撤销全部会话' : escape(summary(a.before) + ' → ' + summary(a.after))}</td>
      <td class="admin-wrap">${escape(a.reason)}</td></tr>`
  }
  async function load (next = page) {
    const ticket = ++seq
    page = next
    if (add) add.disabled = true
    list.textContent = '加载中…'
    try {
      const params = form ? new URLSearchParams(new FormData(form)) : new URLSearchParams()
      if (!params.get('permission_id')) params.delete('permission_id')
      params.set('page', page)
      const [permissions, data, versionsList] = await Promise.all([
        api('/api/admin/roles'), groups || versions || tab === 'permissions' ? null : api(`/api/admin/${tab}?${params}`),
        users || versions || tab === 'audit' ? api('/api/admin/plans') : []
      ])
      if (ticket !== seq || !list.isConnected) return
      perms = permissions
      plans = versionsList
      if (users) {
        const version = form.elements.plan
        version.replaceChildren(new Option('全部软件版本等级', ''), ...plans.map(p => new Option(p.name, p.id)))
        version.value = params.get('plan') || ''
        if (version.selectedIndex < 0) { version.value = ''; return load(1) }
        const select = form.elements.permission_id
        const selected = select.value
        select.replaceChildren(new Option('全部角色', ''),
          ...perms.items.map(g => new Option(g.name, g.id)))
        select.value = selected
        if (select.selectedIndex < 0) { select.value = ''; return load(1) }
      }
      if (add) add.disabled = false
      if (versions) {
        list.innerHTML = table(['软件版本等级', '允许的页面与操作', '关联记录', '操作'], plans.map(planRow).join('')) +
          '<p class="admin-note">手动设置的版本到期后恢复为默认版本「' + escape(plan('basic')) + '」。套餐到期后恢复手动设置，账号截止时间独立生效。</p>'
        return
      }
      if (tab === 'permissions') {
        list.innerHTML = table(['权限', '类型', '关联接口（/api）', ...perms.items.map(g => escape(g.name))],
          Object.entries(perms.catalog).map(([key, label]) => `<tr><td>${escape(label)}<div class="sub">${escape(key)}</div></td>
          <td>${key.endsWith('.read') ? '页面' : '按钮'}</td><td class="admin-wrap">${escape(resources[key] || '—')}</td>
          ${perms.items.map(g => `<td>${g.grants.includes(key) ? '<span class="badge">开放</span>' : '—'}</td>`).join('')}</tr>`).join(''))
        return
      }
      const matches = groups ? perms.items.filter(g => g.name.toLowerCase().includes(params.get('q').trim().toLowerCase())) : null
      const items = groups ? matches.slice((page - 1) * 15, page * 15) : data.items
      const total = groups ? matches.length : data.total
      if (!items.length && page > 1) return load(1)
      const headers = users ? ['账号', '软件版本等级', '业务角色', '账号有效期', '状态', '最后登录', '操作'] :
        groups ? ['角色', '页面与按钮权限', '手动分配', '操作'] : ['时间', '操作者与目标', '操作', '变更内容', '原因']
      list.innerHTML = items.length ? table(headers, items.map(users ? userRow : groups ? groupRow : auditRow).join('')) +
        `<div class="admin-page">共 ${total} 条 <button data-prev ${page === 1 ? 'disabled' : ''}>上一页</button>${page} / ${Math.ceil(total / 15)}<button data-next ${page * 15 >= total ? 'disabled' : ''}>下一页</button></div>` :
        '<div class="admin-empty">暂无匹配记录</div>'
    } catch (err) {
      if (ticket === seq) list.innerHTML = `<p class="admin-error">${escape(err.message)}，请刷新重试。</p>`
    }
  }
  host.querySelector('[data-refresh]').onclick = () => load()
  if (add) add.onclick = () => open('create')
  if (form) {
    form.onsubmit = e => { e.preventDefault(); load(1) }
    form.onreset = () => queueMicrotask(() => load(1))
  }
  list.onclick = e => {
    const btn = e.target.closest('button')
    if (!btn) return
    if (btn.dataset.id) open(btn.dataset.action, versions ? btn.dataset.id : Number(btn.dataset.id))
    else load(page + (btn.hasAttribute('data-prev') ? -1 : 1))
  }
  load()

  async function open (action, id) {
    flash.textContent = ''
    dialog.innerHTML = '<div class="admin-bar"><h2 id="adminTitle">加载中…</h2><button data-close>关闭</button></div><div data-info></div>'
    dialog.querySelector('[data-close]').onclick = () => dialog.close()
    const info = dialog.querySelector('[data-info]')
    if (!dialog.open) dialog.showModal()
    dialog.scrollTop = 0
    try {
      const u = !id ? {} : versions ? plans.find(p => p.id === id) : groups ? perms.items.find(g => g.id === id) : await api('/api/admin/users/' + id)
      if (!info.isConnected || !dialog.open) return
      const active = u.status === 'active'
      const title = { create: '新增' + subject, edit: '修改' + subject, delete: '删除' + subject,
        detail: '用户详情', status: active ? '停用账号' : '恢复账号', 'revoke-sessions': '强制下线' }[action]
      dialog.querySelector('h2').textContent = title
      if (action === 'detail') {
        const fields = [
          ['用户名', u.username], ['编号', '#' + u.id], ['系统身份', role(u)], ['状态', status(u)],
          ['软件版本等级', plan(u.effective_plan)], ['软件版本或套餐有效期', expiry(u)], ['账号有效期', accountPeriod(u)], ['角色', u.role_name ?? u.purchase?.role_name ?? groupName(u.permission_id)],
          ...(u.purchase ? [['购买套餐', u.purchase.package_name], ['生效时间', date(u.purchase.starts_at)], ['订单号', u.purchase.order_no]] : []),
          ['注册时间', date(u.created_at)], ['最后登录', date(u.last_login_at)], ['开放功能', labels(u.permissions)]
        ]
        info.innerHTML = '<dl>' + fields.map(([k, v]) => `<dt>${k}</dt><dd>${escape(v)}</dd>`).join('') + '</dl>'
        if (u.role === 'admin' || u.status === 'deleted') return
        info.insertAdjacentHTML('beforeend', `<div class="admin-actions">
          <button data-action="edit">修改用户</button><button data-action="status">${active ? '停用账号' : '恢复账号'}</button>
          ${active ? '<button data-action="revoke-sessions">强制下线</button>' : ''}</div>`)
        for (const b of info.querySelectorAll('button')) b.onclick = () => open(b.dataset.action, id)
        return
      }
      const editing = action === 'edit' || action === 'create'
      const deleting = action === 'delete'
      const message = deleting ? (users ? '删除后立即撤销全部会话，保留用户名和历史数据。此操作无法在页面撤销。' : versions ? '删除后无法再为用户或套餐选择此版本。' : '删除后该角色将无法再分配。') :
        action === 'status' ? (active ? '立即撤销全部会话，保留历史数据。' : '恢复后用户可重新登录。') : '所有设备均需重新登录。'
      info.innerHTML = `<form autocomplete="off">
        ${editing ? !users ? `<label>${versions ? "版本名称" : "角色名称"}<input name="groupName" maxlength="64" required></label>
          <fieldset><legend>${versions ? '版本功能' : '页面与按钮权限'}</legend>
          ${versions ? '<div class="admin-inline grant-actions"><button type="button" data-all>全选</button><button type="button" data-clear>清空</button></div>' : ''}
          <div data-grants></div></fieldset>
          <p class="admin-note">系统会同步勾选依赖的权限，取消上级权限会一并取消下级权限。全部留空将关闭所有工作区功能。${id ? versions ? '保存后会同步更新所有使用此版本的用户权限。' : '手动分配人数为 ' + u.user_count + ' 人。' : ''}</p>` :
          `<label>用户名<input name="username" minlength="3" maxlength="128" required placeholder="3 至 128 个字符"></label>
          <label>${id ? '重置密码（留空不修改）' : '初始密码'}<input type="password" name="password" autocomplete="new-password" minlength="8" maxlength="256" ${id ? '' : 'required'} placeholder="8 至 256 个字符"></label>
          <label>手动设置的软件版本等级<select name="plan" required></select></label>
          <label data-expiry>版本到期时间（本地时间，留空长期有效）<input type="datetime-local" name="expiry" step="1"></label>
          <label>手动业务角色<select name="group">${perms.items.map(g => `<option value="${g.id}">${escape(g.name)}</option>`).join('')}</select></label>
          <fieldset><legend>账号有效期（本地时间）</legend>
          <label>生效时间（留空立即生效）<input type="datetime-local" name="starts_at" step="1"></label>
          <label>截止时间（留空长期有效）<input type="datetime-local" name="expires_at" step="1"></label>
          <div class="renewals">${[7,30,90,180,365].map(n => `<button type="button" data-days="${n}">+${n} 天</button>`).join('')}
          <button type="button" data-permanent>永久有效</button></div>
          <p class="admin-note">有效期外禁止登录，包括有套餐的账号。修改期限后须重新登录。</p></fieldset>
          <p class="admin-note" data-hint></p>` :
          `<p><strong>${escape(u.username ?? u.name)}</strong></p><p class="admin-note">${message}</p>`}
        <label>操作原因<textarea name="reason" rows="2" maxlength="300" required placeholder="将记录在操作日志中"></textarea></label>
        <div class="admin-error" role="alert"></div>
        <div class="admin-actions"><button class="${deleting ? 'admin-danger' : 'primary'}" type="submit">确认${title}</button>
        <button type="button">取消</button></div></form>`
      const edit = info.querySelector('form')
      const el = edit.elements
      edit.querySelector('.admin-actions [type=button]').onclick = () => dialog.close()
      let grants
      if (editing && !users) {
        el.groupName.value = u.name || ''
        grants = grantTree(edit.querySelector('[data-grants]'), perms.catalog, perms.dependencies, u.grants || [])
        if (versions) {
          const toggle = checked => edit.querySelectorAll('[data-grants] input').forEach(box => { box.checked = checked })
          edit.querySelector('[data-all]').onclick = () => toggle(true)
          edit.querySelector('[data-clear]').onclick = () => toggle(false)
        }
      } else if (editing) {
        el.username.value = u.username || ''
        el.starts_at.value = localDate(u.starts_at)
        el.expires_at.value = localDate(u.expires_at)
        edit.querySelector('[data-permanent]').onclick = () => { el.starts_at.value = el.expires_at.value = '' }
        edit.querySelectorAll('[data-days]').forEach(button => {
          button.onclick = () => {
            const base = Math.max(Date.now(), Date.parse(el.starts_at.value) || 0, Date.parse(el.expires_at.value) || 0)
            el.expires_at.value = localDate(base / 1000 + Number(button.dataset.days) * 86400)
          }
        })
        for (const p of plans) el.plan.add(new Option(p.name, p.id))
        el.plan.value = u.plan || 'basic'
        if (el.plan.selectedIndex < 0) throw new Error('软件版本等级已变更，请关闭并刷新列表。')
        el.expiry.value = localDate(u.plan_expires_at)
        el.group.value = u.permission_id ?? perms.items.find(g => g.builtin_key === 'default')?.id ?? ''
        if (el.group.selectedIndex < 0) throw new Error('角色已变更，请关闭并刷新列表。')
        el.plan.onchange = el.group.onchange = el.expiry.oninput = () => {
          const basic = el.plan.value === 'basic'
          edit.querySelector('[data-expiry]').hidden = basic
          el.expiry.disabled = basic
          const group = perms.items.find(g => g.id === Number(el.group.value))
          const expired = !basic && el.expiry.value && new Date(el.expiry.value).getTime() <= Date.now()
          const version = plans.find(p => p.id === (expired ? 'basic' : el.plan.value))
          const effective = group.grants.filter(key => version.grants.includes(key))
          edit.querySelector('[data-hint]').textContent = (expired ? '手动版本已到期，使用默认版本「' + plan('basic') + '」。' : '') +
            (u.purchase ? '正在使用套餐「' + u.purchase.package_name + '」。按当前手动配置可用功能为' :
              u.status === 'disabled' ? '恢复账号后可用功能为' : '该版本与角色共同开放的功能为') + labels(effective) + '。'
        }
        el.plan.onchange()
      }
      edit.querySelector('input,textarea').focus()
      edit.onsubmit = async e => {
        e.preventDefault()
        const error = edit.querySelector('[role=alert]')
        const body = { reason: el.reason.value.trim() }
        if (id) body.revision = u.revision
        if (!body.reason) { error.textContent = '请填写操作原因'; return }
        if (action === 'status') body.status = active ? 'disabled' : 'active'
        if (editing && !users) {
          body.name = el.groupName.value.trim()
          if (!body.name) { error.textContent = versions ? '请填写版本名称' : '请填写角色名称'; return }
          body.grants = grants()
        } else if (editing) {
          body.username = el.username.value.trim()
          for (const key of ['starts_at', 'expires_at']) {
            body[key] = el[key].value ? Date.parse(el[key].value) / 1000 : null
          }
          if (body.starts_at != null && body.expires_at != null && body.starts_at >= body.expires_at) {
            error.textContent = '截止时间必须晚于生效时间'
            return
          }
          if (body.username.length < 3) { error.textContent = '用户名至少 3 个字符'; return }
          if (el.password.value) body.password = el.password.value
          body.plan = el.plan.value
          body.permission_id = el.group.value ? Number(el.group.value) : null
          body.plan_expires_at = body.plan !== 'basic' && el.expiry.value ? new Date(el.expiry.value).getTime() / 1000 : null
          if (body.plan !== 'basic' && body.plan === u.plan && el.expiry.value === localDate(u.plan_expires_at)) {
            body.plan_expires_at = u.plan_expires_at
          } else if (body.plan_expires_at !== null && !(body.plan_expires_at > Date.now() / 1000)) {
            error.textContent = '到期时间应晚于当前时间'
            return
          }
        }
        const controls = dialog.querySelectorAll('button,input,textarea,select')
        controls.forEach(b => { b.disabled = true })
        dialog.oncancel = event => event.preventDefault()
        try {
          const suffix = editing || deleting ? '' : '/' + action
          await api('/api/admin/' + tab + (id ? '/' + id : '') + suffix, {
            method: deleting ? 'DELETE' : !id || action === 'revoke-sessions' ? 'POST' : 'PATCH', body: JSON.stringify(body)
          })
          dialog.close()
          flash.textContent = title + '已完成'
          if (id || versions) load()
          else form.reset()
        } catch (err) {
          error.textContent = err.message
        } finally {
          controls.forEach(b => { b.disabled = false })
          dialog.oncancel = null
        }
      }
    } catch (err) { info.textContent = err.message }
  }
}
