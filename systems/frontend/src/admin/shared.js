import { api } from '../api/client.js'

export const escape = value =>
  String(value)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')

export const date = value =>
  value
    ? new Date(value * 1000).toLocaleString('zh-CN', { hour12: false })
    : '未记录'

export const status = u =>
  ({ active: '已启用', disabled: '已停用', deleted: '已删除' }[u.status])

export const role = u => (u.role === 'admin' ? '管理员' : '客户')

export const accountPeriod = u =>
  (u.starts_at ? date(u.starts_at) + ' 起，' : '') +
  (u.expires_at ? date(u.expires_at) + ' 截止' : '长期有效')

export function accountBadge (u) {
  const state = u.account_state
  if (state !== 'active')
    return (
      { pending: '未生效', expired: '已到期', disabled: '已停用' }[state] ||
      status(u)
    )
  const days = Math.ceil((u.expires_at * 1000 - Date.now()) / 86400000)
  if (!u.expires_at) return '正常'
  if (days <= 0) return '已到期'
  return `<span class="validity ${
    days <= 3 ? 'urgent' : days <= 7 ? 'soon' : ''
  }">剩余 ${days} 天</span>`
}

export const expiry = u =>
  u.purchase
    ? date(u.purchase.expires_at)
    : u.plan_expires_at
    ? date(u.plan_expires_at) +
      (u.plan !== u.effective_plan ? '（已到期）' : '')
    : '长期有效'

export function localDate (stamp) {
  if (!stamp) return ''
  const d = new Date(stamp * 1000)
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 19)
}

export function table (headers, body) {
  return `<div class="tablewrap"><table><thead><tr>${headers
    .map(h => `<th>${h}</th>`)
    .join('')}</tr></thead><tbody>${body}</tbody></table></div>`
}

export function pager (total, page) {
  return `<div class="admin-page">共 ${total} 条 <button data-prev ${
    page === 1 ? 'disabled' : ''
  }>上一页</button>${page} / ${Math.ceil(
    total / 15
  )}<button data-next ${
    page * 15 >= total ? 'disabled' : ''
  }>下一页</button></div>`
}

export function grantTree (container, items, dependencies, selected) {
  const boxes = new Map()
  const sections = new Map()
  for (const { code, name: label, module } of items) {
    if (!sections.has(module)) {
      const section = document.createElement('section')
      const heading = document.createElement('strong')
      heading.textContent = module
      section.append(heading)
      sections.set(module, section)
      container.append(section)
    }
    const row = document.createElement('label')
    const box = document.createElement('input')
    box.type = 'checkbox'
    box.dataset.permission = code
    box.checked = selected.includes(code)
    row.append(box, label)
    sections.get(module).append(row)
    boxes.set(code, box)
  }
  function set (code, enabled) {
    boxes.get(code).checked = enabled
    for (const [key, box] of boxes) {
      const linked = enabled
        ? dependencies[code]?.includes(key)
        : dependencies[key]?.includes(code)
      if (linked && box.checked !== enabled) set(key, enabled)
    }
  }
  for (const [key, box] of boxes) {
    box.onchange = () => {
      const enabled = box.checked
      const previous = new Map([...boxes].map(([k, b]) => [k, k === key ? !enabled : b.checked]))
      set(key, enabled)
      const linked = items.filter(i => i.code !== key && previous.get(i.code) !== boxes.get(i.code).checked)
      if (linked.length) {
        const undo = document.createElement('button')
        undo.type = 'button'
        undo.textContent = '撤销本次联动'
        const note = document.createElement('p')
        note.className = 'admin-note'
        note.dataset.cascade = ''
        note.append((enabled ? '同步勾选前置功能' : '同步关闭依赖功能') + ' · ' + linked.map(i => i.name).join('、') + ' ', undo)
        undo.onclick = () => {
          for (const [k, value] of previous) boxes.get(k).checked = value
          note.remove()
          container.dispatchEvent(new Event('change', { bubbles: true }))
        }
        container.querySelector('[data-cascade]')?.remove()
        container.prepend(note)
      } else container.querySelector('[data-cascade]')?.remove()
    }
  }
  return () => [...boxes.keys()].filter(k => boxes.get(k).checked)
}

// 后台页面共用的元数据：功能权限目录 + 软件版本等级列表。
export async function loadMeta () {
  const [permissions, plans] = await Promise.all([
    api('/api/admin/permissions'),
    api('/api/admin/plans')
  ])
  const plan = id => plans.find(p => p.id === id)?.name ?? id
  const labels = codes =>
    codes.map(k => permissions.catalog[k] || k).join('、') || '无'
  return { perms: permissions, plans, plan, labels }
}
