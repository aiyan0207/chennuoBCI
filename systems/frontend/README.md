# EEG Lab 前端

前端使用 Vite 构建，FastAPI 继续提供 API 和生产静态页面。页面沿用 `systems/UI设计规范.md` 中的令牌与交互规则。

## 开发与构建

```powershell
npm ci
npm run dev
npm run build
```

开发服务器地址为 `http://127.0.0.1:5173`，`/api` 请求会代理到 `http://127.0.0.1:8001`。生产构建输出到 `dist/`；启动 FastAPI 前需先完成构建，FastAPI 会提供 `dist/index.html` 与 `dist/assets/`。如果尚无构建产物，根页面回退到源 HTML，仅适用于 Vite 开发调试。

## 目录约定

```text
src/
  api/client.js       统一 API 请求、会话凭据与错误转换
  router.js           hash 路由定义、解析和导航
  app.js              页面状态、交互与 API 调用编排
  main.js             应用入口和样式入口
  pages/              各路由页面的 HTML 模板与挂载入口
  styles/
    tokens.css        全局设计令牌
    base.css          基础元素、焦点态、动效
    layout.css        工作区外壳、导航与内容区
    components.css    通用卡片、表格、表单、状态和对话框
    pages/            页面专属样式
    responsive.css    响应式及减少动态效果规则
```

### 路由规范

路由统一在 `src/router.js` 登记，采用 hash 模式以便由 FastAPI 单一根路径托管和直接刷新。资源路径只携带资源 ID，不代表授权；后端仍负责会话和资源权限校验。导航统一调用 `navigateTo()`，不在页面处理器中自行拼接或改写地址。

| 页面 | 路由 |
|---|---|
| 项目总览 | `#/home` |
| 脑电数据 | `#/recordings` |
| 项目数据 | `#/projects/:id` |
| 项目上传 | `#/projects/:id/upload` |
| 记录详情 | `#/files/:id` |
| 质量评估 | `#/quality` |
| 处理流程 | `#/processing` |
| 分析结果 | `#/results` |
| 报告导出 | `#/reports` |

### 样式规范

- 颜色、字体、字号、间距、圆角与阴影只在 `tokens.css` 维护。
- 通用元素与跨页组件分别放入 `base.css`、`components.css`；页面专属规则以页面名命名并放入 `styles/pages/`。
- 响应式断点统一放在 `responsive.css`，动效需保留 `prefers-reduced-motion` 支持。
- HTML 使用语义化 class；避免页面中新增内联样式。新页面需同步登记路由、页面样式入口和空/载入/失败/完成状态。
- 页面结构放在 `src/pages/<page>.html`，并在 `src/pages/index.js` 登记挂载；不要把新页面内容堆回根 `index.html`。
- 不得更改现有设计令牌来实现单页视觉偏差；如需规范变更，先同步更新 `systems/UI设计规范.md`。

## 当前页面行为边界

上传页保留参考界面中的分步状态布局，并适配当前服务端支持的 EEG 格式。选中标准 EEG 文件或 MFF 文件夹后立即自动上传；CSV 需要用户填写采样率和物理单位，填写完成后自动上传。导入成功后直接打开 `#/files/:id`，展示后端读取的记录时间、时长、文件大小、通道、采样率、单位、参考方式、电极坐标状态和文件事件标注。未写入文件的采集时间、montage 名称和 EO/EC 片段显示未知/未标注，不从文件名或通道名推断。系统定位于科研与工程分析，不提供临床诊断结论。

累计文件大小达到 16 MiB 时使用分片接口：客户端按服务端返回的 8 MiB 分片大小顺序上传，并在重试时查询已收到分片、只续传缺失部分；小文件使用 multipart 表单，如果服务端无法解析则自动切换为分片模式。服务端合并后再校验主文件、配套文件和元数据，单次总量上限为 1 GiB。未完成的分片任务会在后续创建上传任务时清理超过 24 小时的临时数据。
