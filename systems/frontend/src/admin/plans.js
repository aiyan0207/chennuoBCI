import { api } from '../api/client.js'
import { escape, table, grantTree, loadMeta } from './shared.js'

export function mountPlans ({ list, dialog, flash, add, refresh }) {
  let seq = 0
  let perms = { items: [], dependencies: {} }
  let plans = []
  let plan = id => id
  let labels = codes => codes.join('、') || '无'

  const historyCodes = ['analysis.read', 'report.read', 'report.download']

  function planRow (p) {
    const blocked =
      p.builtin || p.user_count || p.package_count || p.order_count || p.template_count
    return `<tr><td class="admin-wrap"><strong>${escape(
      p.name
    )}</strong><div class="sub">${escape(p.code)} · ${
      p.active ? '启用' : '停用'
    }</div>
      ${
        p.builtin
          ? '<div class="sub">' +
            (p.id === 'basic' ? '内置 · 默认版本' : '内置版本') +
            '</div>'
          : ''
      }</td>
      <td class="admin-wrap">${escape(labels(p.grants))}
        ${p.id === 'basic' && historyCodes.some(c => !p.grants.includes(c)) ? '<div class="admin-error">到期回落后，历史摘要或 PDF 下载受限。可在修改中补齐。</div>' : ''}
        ${p.grants.includes('report.download') && !p.grants.includes('report.generate') ? '<div class="sub">仅可下载已生成的报告</div>' : ''}
      </td>
      <td class="admin-wrap">当前生效 ${p.effective_users} 人<div class="sub">手动关联 ${p.user_count} 人 · ${p.package_count} 个套餐 · ${
      p.order_count
    } 笔订单 · ${p.template_count} 个模板</div></td>
      <td><div class="admin-inline"><button data-id="${escape(
        p.id
      )}" data-action="edit">修改</button>
      <button class="admin-danger" data-id="${escape(
        p.id
      )}" data-action="delete" ${blocked ? 'disabled' : ''}>删除</button></div>
      ${
        blocked
          ? '<div class="sub">' +
            (p.builtin ? '内置版本不可删除' : '仍有关联记录') +
            '</div>'
          : ''
      }</td></tr>`
  }

  async function load () {
    const ticket = ++seq
    add.disabled = true
    list.textContent = '加载中…'
    try {
      const meta = await loadMeta()
      if (ticket !== seq || !list.isConnected) return
      perms = meta.perms
      plans = meta.plans
      plan = meta.plan
      labels = meta.labels
      add.disabled = false
      const newReportCodes = perms.items.map(item => item.code).filter(code =>
        code.startsWith('report.') && !['report.read', 'report.download'].includes(code))
      const reportChanges = newReportCodes.length ? `<details class="admin-note">
        <summary>报告功能升级 · 查看各版本授权差异</summary>
        <p>原有的报告列表与 PDF 下载授权保留。新增权限默认关闭，请逐个修改软件版本并确认。</p>
        ${plans.map(plan => `<p><strong>${escape(plan.name)}</strong><br>
          新功能已授权　${escape(labels(newReportCodes.filter(code => plan.grants.includes(code))))}<br>
          新功能未授权　${escape(labels(newReportCodes.filter(code => !plan.grants.includes(code))))}</p>`).join('')}
      </details>` : ''
      list.innerHTML =
        reportChanges +
        table(
          ['软件版本等级', '允许的页面与操作', '关联记录', '操作'],
          plans.map(planRow).join('')
        ) +
        '<p class="admin-note">手动设置的版本到期后恢复为默认版本「' +
        escape(plan('basic')) +
        '」。套餐到期后恢复手动设置，账号截止时间独立生效。</p>'
    } catch (err) {
      if (ticket === seq)
        list.innerHTML = `<p class="admin-error">${escape(
          err.message
        )}，请刷新重试。</p>`
    }
  }

  refresh.onclick = () => load()
  add.onclick = () => open('create')
  list.onclick = e => {
    const btn = e.target.closest('button')
    if (!btn || !btn.dataset.id) return
    open(btn.dataset.action, btn.dataset.id)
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
      const u = !id ? {} : plans.find(p => p.id === id)
      if (!info.isConnected || !dialog.open) return
      const editing = action === 'edit' || action === 'create'
      const deleting = action === 'delete'
      const title = {
        create: '新增软件版本等级',
        edit: '修改软件版本等级',
        delete: '删除软件版本等级'
      }[action]
      dialog.querySelector('h2').textContent = title
      const message = deleting
        ? '删除后无法再为用户或套餐选择此版本。'
        : '所有设备均需重新登录。'
      info.innerHTML = `<form autocomplete="off">
        ${
          editing
            ? `<label>版本名称<input name="groupName" maxlength="64" required></label>
          <label>版本编码<input name="code" maxlength="32" placeholder="留空自动生成" ${
            id ? 'readonly' : ''
          }></label>
          <label>版本状态<select name="active" ${
            u.id === 'basic' ? 'disabled' : ''
          }><option value="1">启用</option><option value="0">停用</option></select></label>
          <fieldset><legend>版本功能</legend>
          <div class="admin-inline grant-actions"><button type="button" data-all>全选</button><button type="button" data-clear>清空</button></div>
          <div data-grants></div></fieldset>
          <p class="admin-note">系统会同步勾选依赖的权限，取消上级权限会一并取消下级权限。全部留空将关闭所有工作区功能。${
            id ? '保存后会同步更新所有使用此版本的用户权限。' : ''
          }</p><section class="admin-note" data-impact aria-live="polite"></section>`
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
      let grants
      if (editing) {
        el.groupName.value = u.name || ''
        el.code.value = u.code || ''
        el.active.value = !id || u.active ? '1' : '0'
        grants = grantTree(
          edit.querySelector('[data-grants]'),
          perms.items,
          perms.dependencies,
          u.grants || []
        )
        const impact = edit.querySelector('[data-impact]')
        const preview = () => {
          const before = u.grants || []
          const selected = grants()
          const removed = before.filter(code => !selected.includes(code))
          const added = selected.filter(code => !before.includes(code))
          const missing = historyCodes.filter(code => !selected.includes(code))
          impact.innerHTML = `<strong>影响预览 · 已选 ${selected.length} 项</strong>
            <div>新增功能　${escape(labels(added))}</div>
            <div>移除功能　${escape(labels(removed))}</div>
            ${id ? `<div>当前生效 ${u.effective_users} 人 · 套餐 ${u.package_count} 个 · 生效订单 ${u.current_orders} 笔 · 待生效订单 ${u.future_orders} 笔</div>` : ''}
            ${u.id === 'basic' && missing.length ? `<div class="admin-error">回落基础版后，历史摘要或 PDF 下载可能受限。缺少${escape(labels(missing))}。</div><button type="button" data-history>勾选历史摘要与下载权限</button>` : ''}
            ${!selected.length ? '<div class="admin-error">该版本将没有可用工作区功能。</div>' : ''}
            ${removed.length && id ? '<button type="button" data-restore>恢复原有勾选</button>' : ''}`
          const history = impact.querySelector('[data-history]')
          if (history) history.onclick = () => {
            for (const code of missing) {
              const box = edit.querySelector('[data-grants] input[data-permission="' + code + '"]')
              if (box && !box.checked) box.click()
            }
          }
          const restore = impact.querySelector('[data-restore]')
          if (restore) restore.onclick = () => toggle(null)
        }
        const toggle = checked => {
          edit.querySelector('[data-cascade]')?.remove()
          edit.querySelectorAll('[data-grants] input').forEach(box => {
            box.checked = checked ?? u.grants.includes(box.dataset.permission)
          })
          preview()
        }
        edit.querySelector('[data-grants]').addEventListener('change', preview)
        edit.querySelector('[data-all]').onclick = () => toggle(true)
        edit.querySelector('[data-clear]').onclick = () => toggle(false)
        preview()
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
        if (editing) {
          body.name = el.groupName.value.trim()
          if (el.code.value.trim()) body.code = el.code.value.trim()
          body.active = el.active.value === '1'
          if (!body.name) {
            error.textContent = '请填写版本名称'
            return
          }
          body.grants = grants()
          if (id) body.impact_token = u.impact_token
        }
        const controls = dialog.querySelectorAll('button,input,textarea,select')
        const enabled = [...controls].filter(b => !b.disabled)
        controls.forEach(b => {
          b.disabled = true
        })
        dialog.oncancel = event => event.preventDefault()
        try {
          const suffix = editing || deleting ? '' : '/' + action
          await api('/api/admin/plans' + (id ? '/' + id : '') + suffix, {
            method: deleting ? 'DELETE' : !id ? 'POST' : 'PATCH',
            body: JSON.stringify(body)
          })
          dialog.close()
          flash.textContent = title + '已完成'
          load()
        } catch (err) {
          error.textContent = err.message
          if (id && err.message.includes('已变更')) {
            try {
              const latest = await api('/api/admin/plans')
              const current = latest.find(p => p.id === id)
              if (!current || !edit.isConnected) return
              const reload = document.createElement('button')
              reload.type = 'button'
              reload.textContent = '放弃本次修改，载入最新版本'
              reload.onclick = () => {
                plans = latest
                open(action, id)
              }
              const diff = document.createElement('p')
              diff.textContent = `最新版本「${current.name}」修订 ${current.revision}，当前生效 ${current.effective_users} 人。其他管理员新增功能 ${labels(current.grants.filter(c => !u.grants.includes(c)))}，移除功能 ${labels(u.grants.filter(c => !current.grants.includes(c)))}。`
              error.append(diff, reload)
            } catch {
              error.append(' 获取最新版本失败，请刷新列表。')
            }
          }
        } finally {
          enabled.forEach(b => {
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
