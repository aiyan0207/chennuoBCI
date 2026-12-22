import { api } from '../api/client.js'
import {
  escape,
  date,
  status,
  role,
  accountPeriod,
  accountBadge,
  expiry,
  localDate,
  table,
  pager,
  loadMeta
} from './shared.js'

export function mountUsers ({ list, form, dialog, flash, add, refresh }) {
  let page = 1
  let seq = 0
  let plans = []
  let plan = id => id
  let labels = codes => codes.join('、') || '无'

  function userRow (u) {
    return `<tr><td class="admin-wrap"><strong>${escape(
      u.username
    )}</strong><div class="sub">#${u.id} · ${role(u)}</div></td>
      <td class="admin-wrap">${escape(plan(u.effective_plan))}${
      u.purchase
        ? '<div class="sub">' + escape(u.purchase.package_name) + '</div>'
        : ''
    }</td><td class="admin-wrap">${accountPeriod(u)}</td>
      <td>${accountBadge(u)}</td><td>${date(u.last_login_at)}</td>
      <td><div class="admin-inline"><button data-id="${
        u.id
      }" data-action="detail">详情</button>
      ${
        u.role === 'admin' || u.status === 'deleted'
          ? ''
          : `<button data-id="${u.id}" data-action="edit">修改</button>
      <button class="admin-danger" data-id="${u.id}" data-action="delete">删除</button>`
      }</div></td></tr>`
  }

  async function load (next = page) {
    const ticket = ++seq
    page = next
    add.disabled = true
    list.textContent = '加载中…'
    try {
      const params = new URLSearchParams(new FormData(form))
      params.set('page', page)
      const [data, meta] = await Promise.all([
        api(`/api/admin/users?${params}`),
        loadMeta()
      ])
      if (ticket !== seq || !list.isConnected) return
      plans = meta.plans
      plan = meta.plan
      labels = meta.labels
      const version = form.elements.plan
      version.replaceChildren(
        new Option('全部软件版本等级', ''),
        ...plans.map(p => new Option(p.name, p.id))
      )
      version.value = params.get('plan') || ''
      if (version.selectedIndex < 0) {
        version.value = ''
        return load(1)
      }
      add.disabled = false
      const { items, total } = data
      if (!items.length && page > 1) return load(1)
      list.innerHTML = items.length
        ? table(
            ['账号', '软件版本等级', '账号有效期', '状态', '最后登录', '操作'],
            items.map(userRow).join('')
          ) + pager(total, page)
        : '<div class="admin-empty">暂无匹配记录</div>'
    } catch (err) {
      if (ticket === seq)
        list.innerHTML = `<p class="admin-error">${escape(
          err.message
        )}，请刷新重试。</p>`
    }
  }

  refresh.onclick = () => load()
  add.onclick = () => open('create')
  form.onsubmit = e => {
    e.preventDefault()
    load(1)
  }
  form.onreset = () => queueMicrotask(() => load(1))
  list.onclick = e => {
    const btn = e.target.closest('button')
    if (!btn) return
    if (btn.dataset.id) open(btn.dataset.action, Number(btn.dataset.id))
    else load(page + (btn.hasAttribute('data-prev') ? -1 : 1))
  }
  load()

  async function open (action, id) {
    flash.textContent = ''
    dialog.innerHTML =
      '<div class="admin-bar"><h2 id="adminTitle">加载中…</h2><button data-close>关闭</button></div><div data-info></div>'
    dialog.querySelector('[data-close]').onclick = () => dialog.close()
    const info = dialog.querySelector('[data-info]')
    if (!dialog.open) dialog.showModal()
    dialog.scrollTop = 0
    try {
      const u = !id ? {} : await api('/api/admin/users/' + id)
      if (!info.isConnected || !dialog.open) return
      const active = u.status === 'active'
      const title = {
        create: '新增用户',
        edit: '修改用户',
        delete: '删除用户',
        detail: '用户详情',
        status: active ? '停用账号' : '恢复账号',
        'revoke-sessions': '强制下线'
      }[action]
      dialog.querySelector('h2').textContent = title
      if (action === 'detail') {
        const fields = [
          ['用户名', u.username],
          ['编号', '#' + u.id],
          ['系统身份', role(u)],
          ['状态', status(u)],
          ['软件版本等级', plan(u.effective_plan)],
          ['软件版本或套餐有效期', expiry(u)],
          ['账号有效期', accountPeriod(u)],
          ...(u.purchase
            ? [
                ['购买套餐', u.purchase.package_name],
                ['生效时间', date(u.purchase.starts_at)],
                ['订单号', u.purchase.order_no]
              ]
            : []),
          ['注册时间', date(u.created_at)],
          ['最后登录', date(u.last_login_at)],
          ['开放功能', labels(u.permissions)]
        ]
        info.innerHTML =
          '<dl>' +
          fields
            .map(([k, v]) => `<dt>${k}</dt><dd>${escape(v)}</dd>`)
            .join('') +
          '</dl>'
        if (u.role === 'admin' || u.status === 'deleted') return
        info.insertAdjacentHTML(
          'beforeend',
          `<div class="admin-actions">
          <button data-action="edit">修改用户</button><button data-action="status">${
            active ? '停用账号' : '恢复账号'
          }</button>
          ${
            active
              ? '<button data-action="revoke-sessions">强制下线</button>'
              : ''
          }</div>`
        )
        for (const b of info.querySelectorAll('button'))
          b.onclick = () => open(b.dataset.action, id)
        return
      }
      const editing = action === 'edit' || action === 'create'
      const deleting = action === 'delete'
      const message = deleting
        ? '删除后立即撤销全部会话，保留用户名和历史数据。此操作无法在页面撤销。'
        : action === 'status'
        ? active
          ? '立即撤销全部会话，保留历史数据。'
          : '恢复后用户可重新登录。'
        : '所有设备均需重新登录。'
      info.innerHTML = `<form autocomplete="off">
        ${
          editing
            ? `<label>用户名<input name="username" minlength="3" maxlength="128" required placeholder="3 至 128 个字符"></label>
          <label>${
            id ? '重置密码（留空不修改）' : '初始密码'
          }<input type="password" name="password" autocomplete="new-password" minlength="8" maxlength="256" ${
                  id ? '' : 'required'
                } placeholder="8 至 256 个字符"></label>
          <label>手动设置的软件版本等级<select name="plan" required></select></label>
          <label data-expiry>版本到期时间（本地时间，留空长期有效）<input type="datetime-local" name="expiry" step="1"></label>
          <fieldset><legend>账号有效期（本地时间）</legend>
          <label>生效时间（留空立即生效）<input type="datetime-local" name="starts_at" step="1"></label>
          <label>截止时间（留空长期有效）<input type="datetime-local" name="expires_at" step="1"></label>
          <div class="renewals">${[7, 30, 90, 180, 365]
            .map(
              n => `<button type="button" data-days="${n}">+${n} 天</button>`
            )
            .join('')}
          <button type="button" data-permanent>永久有效</button></div>
          <p class="admin-note">有效期外禁止登录，包括有套餐的账号。修改期限后须重新登录。</p></fieldset>
          <p class="admin-note" data-hint></p>`
            : `<p><strong>${escape(
                u.username ?? u.name
              )}</strong></p><p class="admin-note">${message}</p>`
        }
        <label>操作原因<textarea name="reason" rows="2" maxlength="300" required placeholder="将记录在操作日志中"></textarea></label>
        <div class="admin-error" role="alert"></div>
        <div class="admin-actions"><button class="${
          deleting ? 'admin-danger' : 'primary'
        }" type="submit">确认${title}</button>
        <button type="button">取消</button></div></form>`
      const edit = info.querySelector('form')
      const el = edit.elements
      edit.querySelector('.admin-actions [type=button]').onclick = () =>
        dialog.close()
      if (editing) {
        el.username.value = u.username || ''
        el.starts_at.value = localDate(u.starts_at)
        el.expires_at.value = localDate(u.expires_at)
        edit.querySelector('[data-permanent]').onclick = () => {
          el.starts_at.value = el.expires_at.value = ''
        }
        edit.querySelectorAll('[data-days]').forEach(button => {
          button.onclick = () => {
            const base = Math.max(
              Date.now(),
              Date.parse(el.starts_at.value) || 0,
              Date.parse(el.expires_at.value) || 0
            )
            el.expires_at.value = localDate(
              base / 1000 + Number(button.dataset.days) * 86400
            )
          }
        })
        for (const p of plans.filter(p => p.active))
          el.plan.add(new Option(p.name, p.id))
        el.plan.value = u.plan || 'basic'
        if (el.plan.selectedIndex < 0)
          throw new Error('软件版本等级已变更，请关闭并刷新列表。')
        el.expiry.value = localDate(u.plan_expires_at)
        el.plan.onchange = el.expiry.oninput = () => {
          const basic = el.plan.value === 'basic'
          edit.querySelector('[data-expiry]').hidden = basic
          el.expiry.disabled = basic
          const expired =
            !basic &&
            el.expiry.value &&
            new Date(el.expiry.value).getTime() <= Date.now()
          const version = plans.find(
            p => p.id === (expired ? 'basic' : el.plan.value)
          )
          edit.querySelector('[data-hint]').textContent =
            (expired
              ? '手动版本已到期，使用默认版本「' + plan('basic') + '」。'
              : '') +
            (u.purchase
              ? '正在使用套餐「' +
                u.purchase.package_name +
                '」。按当前手动配置可用功能为'
              : u.status === 'disabled'
              ? '恢复账号后可用功能为'
              : '该版本开放的功能为') +
            labels(version.grants) +
            '。'
        }
        el.plan.onchange()
      }
      edit.querySelector('input,textarea').focus()
      edit.onsubmit = async e => {
        e.preventDefault()
        const error = edit.querySelector('[role=alert]')
        const body = { reason: el.reason.value.trim() }
        if (id) body.revision = u.revision
        if (!body.reason) {
          error.textContent = '请填写操作原因'
          return
        }
        if (action === 'status') body.status = active ? 'disabled' : 'active'
        if (editing) {
          body.username = el.username.value.trim()
          for (const key of ['starts_at', 'expires_at']) {
            body[key] = el[key].value ? Date.parse(el[key].value) / 1000 : null
          }
          if (
            body.starts_at != null &&
            body.expires_at != null &&
            body.starts_at >= body.expires_at
          ) {
            error.textContent = '截止时间必须晚于生效时间'
            return
          }
          if (body.username.length < 3) {
            error.textContent = '用户名至少 3 个字符'
            return
          }
          if (el.password.value) body.password = el.password.value
          body.plan = el.plan.value
          body.plan_expires_at =
            body.plan !== 'basic' && el.expiry.value
              ? new Date(el.expiry.value).getTime() / 1000
              : null
          if (
            body.plan !== 'basic' &&
            body.plan === u.plan &&
            el.expiry.value === localDate(u.plan_expires_at)
          ) {
            body.plan_expires_at = u.plan_expires_at
          } else if (
            body.plan_expires_at !== null &&
            !(body.plan_expires_at > Date.now() / 1000)
          ) {
            error.textContent = '到期时间应晚于当前时间'
            return
          }
        }
        const controls = dialog.querySelectorAll('button,input,textarea,select')
        controls.forEach(b => {
          b.disabled = true
        })
        dialog.oncancel = event => event.preventDefault()
        try {
          const suffix = editing || deleting ? '' : '/' + action
          await api('/api/admin/users' + (id ? '/' + id : '') + suffix, {
            method: deleting
              ? 'DELETE'
              : !id || action === 'revoke-sessions'
              ? 'POST'
              : 'PATCH',
            body: JSON.stringify(body)
          })
          dialog.close()
          flash.textContent = title + '已完成'
          if (id) load()
          else form.reset()
        } catch (err) {
          error.textContent = err.message
        } finally {
          controls.forEach(b => {
            b.disabled = false
          })
          dialog.oncancel = null
        }
      }
    } catch (err) {
      info.textContent = err.message
    }
  }
}
