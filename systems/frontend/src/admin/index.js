import '../styles/admin.css'
import { renderPurchases } from '../purchases.js'
import { mountAudit } from './audit.js'
import { mountPermissions } from './permissions.js'
import { mountPlans } from './plans.js'
import { mountTemplates } from './templates.js'
import { mountUsers } from './users.js'

const tabs = {
  users: '用户管理',
  permissions: '系统接口管理',
  packages: '套餐管理',
  orders: '购买记录',
  plans: '软件版本等级',
  templates: '报告模板',
  audit: '操作日志'
}

const hints = {
  users:
    '列表显示当前生效的授权。购买期间使用套餐指定的版本，授权结束后恢复手动设置。',
  permissions:
    '按模块查看接口、依赖关系和各版本配置。请在软件版本等级中调整功能。界面操作仅控制按钮显示。',
  plans:
    '勾选每个版本允许的功能。自定义报告模板还需在「报告模板」中选择授权版本。修改版本将同步影响已分配用户和购买该版本的用户。'
}

export function renderAdmin (tab, me) {
  const host = document.getElementById('view-admin')
  if (me.role !== 'admin') return
  const users = tab === 'users'
  const versions = tab === 'plans'
  const templates = tab === 'templates'
  const subject = users ? '用户' : '软件版本等级'
  host.innerHTML = `<div class="pagehead"><h1>管理后台</h1><a href="#/home">返回分析工作区</a></div>
    <div class="admin-shell"><nav class="card admin-nav" aria-label="后台导航">
    ${Object.entries(tabs)
      .map(
        ([key, label]) =>
          `<a href="#/admin/${key}" ${
            key === tab ? 'aria-current="page"' : ''
          }>${label}</a>`
      )
      .join('')}
    </nav><section class="card admin-main">
    <div class="admin-bar"><h2>${
      tabs[tab]
    }</h2><div class="admin-inline"><button data-refresh>刷新</button>
    ${
      templates ? '<button class="primary" data-add disabled>上传模板</button>' : users || versions
        ? `<button class="primary" data-add disabled>新增${subject}</button>`
        : ''
    }</div></div>
    <div class="admin-flash" role="status"></div>
    ${hints[tab] ? `<p class="admin-note">${hints[tab]}</p>` : ''}
    ${
      versions || templates || tab === 'permissions'
        ? ''
        : `<form class="admin-filters"><input aria-label="搜索" name="q" maxlength="128" placeholder="${
            users ? '搜索用户名或编号' : '搜索操作者、目标或原因'
          }">
      ${
        users
          ? `<select name="plan" aria-label="软件版本等级"><option value="">全部软件版本等级</option></select>
      <select name="status" aria-label="状态"><option value="">全部状态</option><option value="active">已生效</option><option value="pending">未生效</option><option value="expired">已到期</option><option value="disabled">已停用</option></select>`
          : ''
      }
      <button class="primary">查询</button><button type="reset">重置</button></form>`
    }
    <div data-list aria-live="polite"></div></section></div>
    ${
      users || versions || templates ? '<dialog aria-labelledby="adminTitle"></dialog>' : ''
    }`
  if (tab === 'packages' || tab === 'orders') {
    const main = host.querySelector('.admin-main')
    main.replaceChildren()
    return renderPurchases(tab, main)
  }
  const dialog = host.querySelector('dialog')
  if (dialog)
    dialog.onclose = () => {
      if (!dialog.open) dialog.replaceChildren()
    }
  const ctx = {
    list: host.querySelector('[data-list]'),
    form: host.querySelector('form'),
    dialog,
    flash: host.querySelector('.admin-flash'),
    add: host.querySelector('[data-add]'),
    refresh: host.querySelector('[data-refresh]')
  }
  if (tab === 'users') return mountUsers(ctx)
  if (tab === 'plans') return mountPlans(ctx)
  if (templates) return mountTemplates(ctx)
  if (tab === 'permissions') return mountPermissions(ctx)
  if (tab === 'audit') return mountAudit(ctx)
}
