import { api } from '../api/client.js'
import { escape, date, role, status, accountPeriod, table, pager, loadMeta } from './shared.js'

export const actions = {
  'create-plan': '新增软件版本等级',
  'edit-plan': '修改软件版本等级',
  'delete-plan': '删除软件版本等级',
  'create-package': '新增套餐',
  'set-package-active': '调整上下架',
  'create-order': '确认购买',
  'refund-order': '确认退款',
  bootstrap: '初始化管理员',
  plan: '调整软件版本等级',
  status: '修改状态',
  'revoke-sessions': '强制下线',
  'create-user': '新增用户',
  'edit-user': '修改用户',
  'delete-user': '删除用户',
  'create-permission': '新增角色',
  'edit-permission': '修改角色',
  'delete-permission': '删除角色'
}

export function mountAudit ({ list, form, refresh }) {
  let page = 1
  let seq = 0
  let plan = id => id
  let labels = codes => codes.join('、') || '无'

  function summary (u) {
    if (!u || !Object.keys(u).length) return '无'
    if (u.order_no)
      return [
        u.order_no,
        u.package_name,
        date(u.starts_at),
        date(u.expires_at),
        u.refunded_at ? '已退款' : ''
      ]
        .filter(Boolean)
        .join(' · ')
    if (u.days)
      return [u.name, plan(u.plan), u.days + ' 天', u.active ? '上架' : '下架'].join(
        ' · '
      )
    if (u.grants)
      return [
        u.name,
        u.code,
        u.active == null ? '' : u.active ? '启用' : '停用',
        labels(u.grants)
      ]
        .filter(Boolean)
        .join(' · ')
    return [
      u.username,
      role(u),
      plan(u.plan),
      u.plan_expires_at ? date(u.plan_expires_at) : '长期有效',
      status(u),
      accountPeriod(u),
      u.password_reset ? '已重置密码' : ''
    ]
      .filter(Boolean)
      .join(' · ')
  }

  function auditRow (a) {
    return `<tr><td>${date(a.created_at)}</td><td class="admin-wrap">${escape(
      a.actor
    )} → ${escape(a.target)}</td>
      <td>${escape(actions[a.action] || a.action)}</td><td class="admin-wrap">${
      a.action === 'revoke-sessions'
        ? '已撤销全部会话'
        : escape(summary(a.before) + ' → ' + summary(a.after))
    }</td>
      <td class="admin-wrap">${escape(a.reason)}<details><summary>${a.result === 'success' ? '成功' : '失败'} · 请求编号</summary>${escape(a.request_id)}</details></td></tr>`
  }

  async function load (next = page) {
    const ticket = ++seq
    page = next
    list.textContent = '加载中…'
    try {
      const params = new URLSearchParams(new FormData(form))
      params.set('page', page)
      const [data, meta] = await Promise.all([
        api(`/api/admin/audit?${params}`),
        loadMeta()
      ])
      if (ticket !== seq || !list.isConnected) return
      plan = meta.plan
      labels = meta.labels
      const { items, total } = data
      if (!items.length && page > 1) return load(1)
      list.innerHTML = items.length
        ? table(
            ['时间', '操作者与目标', '操作', '变更内容', '原因'],
            items.map(auditRow).join('')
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
  form.onsubmit = e => {
    e.preventDefault()
    load(1)
  }
  form.onreset = () => queueMicrotask(() => load(1))
  list.onclick = e => {
    const btn = e.target.closest('button')
    if (!btn || btn.dataset.id) return
    load(page + (btn.hasAttribute('data-prev') ? -1 : 1))
  }
  load()
}
