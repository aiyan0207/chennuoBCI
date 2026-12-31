# EEG LAB 报告生成交互与存储规划（修订版）

本文定义报告业务、权限和数据契约。[模板方案](../需求/EEG系统报告模板方案.md)负责模板管理与渲染。以下为开发规格，文末原稿仅供追溯。数据库版本与产品迭代分别管理。

## 1. 分析与报告分开保存

### 1.1 首版来源分流

以下规则扩展原有分析快照路径。后文仅接受成功任务及要求 job_id 的条款限定于分析报告。

- **独立评估报告**　以已保存的 assessment_snapshot_id 为唯一主来源，无需分析 job_id。报告列表按来源区分，提供「可导出的评估」。创建、预览和下载分别检查评估读取权、项目记录归属、模板及对应报告操作权限。封面固定「适用性评估 · 未执行分析计算」，列出目标、依据、适用性、问题、建议和未计算原因，不呈现计算图表。
- **混合报告**　以完整成功的分析快照为主来源，固定关联同一方案修订的评估快照，分章展示。拒绝拼入不相干或无权读取的来源。MI 与 ME 跨记录比较同时校验两侧权限。生成与下载均校验，降权后禁止复用含无权内容的缓存。
- **数据契约**　报告主来源类型与主来源 ID 成对保存，分析和评估主来源互斥。旧记录默认分析来源。列表、详情、生成、缓存与审计均携带来源类型和版本。仅导出评估时可以排队渲染 PDF，不创建分析任务。

### 1.2 分析报告快照

- 分析成功自动保存不可变快照 `report_snapshots`（`job_id`、归属、源文件摘要、分析版本、参数、计算结果、`chart_data` 与 `schema_version`）。失败、运行中或仅有部分结果的任务不能生成报告。
- 按[总需求第 17 节](../需求文档.md)区分计算完整性和数据适用性。按规则跳过样本不足的比较并完整记录原因，属于已完成的分析。通过快照校验后允许生成 PDF，预览与下载均须展示条件有效数、最低要求、限制原因及未生成的比较。单条件可计算值标注「仅描述性」，无有效数据时不补零。不可通过取消勾选隐藏与所选结论有关的限制。实际执行失败导致的部分输出仍禁止整次出报。
- 一次分析可生成多份 `reports`，每份独立 `report_id`、`report_no`，各自绑定 `template_id + template_hash`、封面 `cover_json`、章节 `sections_json`、生成时权限摘要。换模板、改标题或调整章节一律新建一份，原报告保留；「另生成一份」复用同一快照，不重跑分析。
- 预览、重复下载、取图不新增记录。旧 `report_snapshots` 行不生成 `reports` 记录，仍只通过旧接口按内置排版提供。
- PDF/图表是可重建缓存，不承诺跨次重建字节一致（详见 5.3）；第三期「正式归档」另存不可变 PDF 原件与摘要（5.4）。

## 2. 入口、界面与状态

### 2.1 入口汇总

| 入口 | 位置 | 行为 | 所需权限 |
|---|---|---|---|
| 生成报告（主入口） | 报告导出页右上「＋ 生成报告」；分析结果工具栏「生成报告」；数据列表行「生成报告」 | 打开「生成报告」对话框：预选当前快照/分析结果，提交后排队生成，有预览权才进入预览页，否则定位到报告列表对应行 | `report.generate` + `analysis.read`（另见模板授权） |
| 报告导出页 | 侧栏「报告导出」 | 上区「可生成的分析」（成功快照：记录、完成时间、参数摘要），下区「已生成报告」列表；搜索/筛选/分页 | `report.read` |
| 预览 | 列表行「预览」「更多 → 预览」、有预览权时生成完成自动跳转 | 新标签页 `/reports/view/{report_id}`（`#/reports/view/{id}`） | `report.preview` |
| 下载 PDF | 列表行/预览页/生成完成提示 | `GET .../pdf`，`attachment` | `report.download` |
| 单图 / 打包 | 列表行「图表」、预览页图表区 | 单张 PNG/SVG、ZIP（需两个下载权限） | `report.chart_download`（+ `report.zip_download`） |
| 更多 | 列表行下拉 | 「另生成一份」（回到生成对话框并预选该报告的快照与模板）、「删除」 | `report.generate` / `report.delete` |
| 归档 | 第三期，列表「归档」徽标与筛选 | 见 5.4 | 归档权限 |
| 旧接口 | 现有「报告导出」旧客户端 | `GET /api/reports`、`GET /api/reports/{job_id}/pdf` 保持原格式与内置排版，直至旧客户端退出 | `report.read` / `report.download` |

### 2.2 报告导出页

```
报告导出
──────────────────────────────────────────────────────────────
[搜索报告名称/编号/受试者编号] [项目筛选] [报告类型] [模板] [状态] [生成时间]
                                          [＋ 生成报告]
可生成的分析（N）
 记录 · 完成时间 · 采样率/通道数/时窗 · 参数摘要 · 分析版本        [生成报告]
已生成报告（M）
 报告名称      报告类型    受试者编号  模板版本   生成时间     状态   操作
 受试者001-ERP ERP 分析报告 S-3f9a21   内置 v1.0  2026-12-22  可用   预览 下载 图表 更多
──────────────────────────────────────────────────────────────
```

- 列表列：报告名称（`cover.title`）、报告类型（模板 `category` 中文名）、受试者编号、模板名称与版本、生成时间、状态（排队/生成中/可用/失败/已归档）、操作。
- 排序：`created_at DESC, report_id DESC`；游标分页（默认 20，上限 100），筛选记录、模板、状态、报告类型、生成时间范围。
- 已删除报告不出现在列表；点「生成报告」后先入队（202），列表顶部出现「生成中」行，完成后自动刷新并可点「预览」。
- 操作按权限显示；无 `report.preview` 时「预览」置灰并提示所需权限；「删除」二次确认，文案说明"仅删除本报告及缓存，不删除分析结果与原始脑电数据；如已归档需先解除保留期"。

### 2.3 生成报告对话框

```
生成报告
──────────────────────────────────────────
脑电记录   [ 选择脑电记录 ▼ ]        分析结果 [ 选择成功分析 ▼ ]（显示完成时间、参数摘要、版本）
报告模板   [ 综合分析报告（内置 v1.0）▼ ]   （仅列当前可选：内置 + 已启用且对当前软件版本授权）
报告名称   [ 默认：{匿名记录名}-{模板类型}        ]  受试者编号 [ S-3f9a21 ]
报告类型   （随模板）   模板版本（只读）   生成时间（提交时服务端生成）
报告内容   ☑ 数据基本信息  ☑ 数据质量评估  ☑ 预处理过程  ☑ ICA 分析
           ☑ ERP 分析      ☑ 功率谱密度    ☑ 频带功率    ☑ 脑地形图
研究人员备注 [                                        ]
项目/实验/机构/受试者信息/采集信息/实验信息  [展开填写（见 2.4，均可留空）]
──────────────────────────────────────────
        [取消]  [预览报告]  [生成报告]
```

- **可选内容自动确定**：每个章节复选框状态由「分析结果是否存在该内容」×「当前版本权限」×「所选模板是否包含该章节」三者决定，禁用时在右侧显示原因（「当前分析结果不包含此内容」/「当前版本未包含此功能」/「当前模板不支持该章节」）。默认勾选 = 三者都满足且属于模板建议章节（`category` 预设，见模板方案 2.3）。
- 至少选一个章节，否则「生成报告」禁用并提示「请至少选择一项报告内容（研究人员备注不计入章节）」；`basic` 未选时封面仍由服务端生成。
- 模板下拉同时显示当前默认模板徽标；切换模板时按模板支持的章节重算复选框（已选但不再支持的给出提示并取消勾选）。
- **预览报告**：`POST /api/reports/preview`，以当前表单同步渲染一份预览 PDF（不创建 `reports` 记录、不写 `report_audit`、不产生 `report_no`，页脚印"预览版·未生成正式报告"），在新标签页打开；缓存键含 `output='draft'`，参与缓存 TTL/LRU。校验与生成完全一致。
- **生成报告**：`POST /api/reports/items`（带 `Idempotency-Key`），202 返回 `report_id/report_no/status=queued`；客户端关闭对话框，可继续操作，列表显示进度；完成后提示"报告已生成"并提供「预览」「下载」。
- 失败时行内展示 `error_message` 与「重试」（仅 `failed` 可重试，沿用原输入并复核权限；`POST /items/{id}/retry`，幂等键不变）。

### 2.4 报告基本信息（封面字段）

全部为纯文本，UTF-8 NFC，长度按字符计；除 `notes` 保留换行外剔除控制字符；服务端不做富文本/公式解析，不参与路径、SQL 或子进程参数。

| 分类 | 字段（中文） | 变量（`cover.*`） | 必填 | 默认值 / 规则 | 上限 |
|---|---|---|---|---|---|
| 报告信息 | 报告名称 | `title` | 是 | 默认 `{匿名记录名}-{模板类型}`；可改 | 80 |
| | 报告编号 | `report_no` | 系统 | `R{YYYYMMDD}-{6位}` 服务端生成，不可改 | — |
| | 生成时间 | `generated_at` | 系统 | 服务端本地时间，库内存 UTC | — |
| | 报告类型 | `report_type` | 系统 | 模板 `category` 中文名 | — |
| | 模板名称/版本 | `template_name` / `template_version` | 系统 | `{name}（#{id}，v{version}）` 或「内置科研版（v1.0）」 | — |
| 项目信息 | 项目名称 / 实验名称 / 研究机构 | `project_name` / `experiment_name` / `institution` | 否 | 空显示「—」 | 40 / 40 / 60 |
| 受试者信息 | 受试者编号 | `subject_code` | 是（默认自动） | 默认匿名编号 `S-{sha256(owner_id:file_id:salt) 前6位}`；可改为机构自有匿名编号；界面提示"请勿填写姓名、证件号等个人身份信息" | 24 |
| | 年龄 / 性别 / 分组 | `age` / `sex` / `group` | 否 | `age` 0–120 整数；`sex` 枚举 `女/男/其他/未说明`；`group` 自由文本 | 3 / 8 / 24 |
| 采集信息 | 采集设备 / 采集时间 | `device` / `recorded_at` | 否 | 文本 / `YYYY-MM-DD[ HH:MM]` | 40 / 16 |
| | 采样率 / 通道数 | （自动取快照，不在表单编辑） | 系统 | 由快照写入 | — |
| 实验信息 | 实验范式 / 睁闭眼状态 / 事件类型 | `paradigm` / `eyes_state` / `event_types` | 否 | `eyes_state` 枚举 `睁眼/闭眼/混合/未说明`；`event_types` 默认取快照事件标签，可编辑文本 | 40 / 12 / 80 |
| 分析信息 | 分析人员 / 算法版本 | `analyst` / `algorithm_version` | 否 / 系统 | `analyst` 默认当前登录名，可改；算法版本取快照 `derived_version`，只读 | 24 / — |
| 备注 | 研究人员备注 | `notes` | 否 | 纯文本，保留换行；显示在 `notes` 章节/封面备注区 | 500 |

- 匿名化：默认只要求匿名受试编号，不提供真实姓名、证件号、联系方式字段；旧文件名与原路径不写入封面与报告。
- 字段校验失败返回 400 并指明字段；未填的选填字段在 PDF 中显示「—」，在模板上下文中为空字符串。
- `cover_json` 固化在 `reports` 行中，修改封面 = 新建一份报告；快照的 `recorded_at`、`sampling_rate_hz`、`channel_count` 等采集事实只读，由服务端补入上下文，不能由表单覆盖。

### 2.5 状态机、幂等与重试

- `reports.status`：`queued` → `generating` → `ready` | `failed`；删除写 `deleted_at`，列表与详情不再返回（404）。仅 `queued`/`generating` 可被删除（删除同时标记取消，执行方在写缓存前复核 `deleted_at` 并丢弃产物）。
- 幂等：`Idempotency-Key`（建议 UUID，对话框打开时生成，重试复用）。同用户、同 key、同 `request_hash` → 返回原 `report_id`（200/202，不重复入队）；同 key 不同 body → 409；未带 key 时按普通新请求处理（每次新报告）。唯一约束 `UNIQUE(owner_id, request_key)`（`request_key IS NULL` 不受限）。
- `request_hash = sha256(canonical(job_id, template_id, sections, cover, 模板 sha256, 权限码排序集))`；重试时权限可能已变化：仍沿用原输入，若当前权限已无 `report.generate`、`analysis.read` 或模板授权 → 拒绝并置 `failed`（`permission_denied`/`template_unauthorized`），不静默换模板。
- 失败原因码（`error_code`）：`snapshot_incomplete`、`empty_content`（章节交集为空）、`no_visible_sections`、`template_unavailable`、`template_unauthorized`、`template_file_missing`、`template_hash_mismatch`、`renderer_unavailable`、`render_failed`、`timeout`、`cancelled`；`error_message` 为可读中文，不含堆栈。
- 每用户同时处于 `queued`/`generating` 的报告 ≤ 3，超出 429「当前生成任务过多，请稍后再试」。
- 生成是异步的：`POST /items` 仅入队，由后台线程按 5.6 的信号量与条目锁执行；同一 `report_id` 的并发请求由条目锁串行且锁内复查。

### 2.6 预览页（新标签页）

- 路由 `/reports/view/{report_id}`（SPA hash 路由 `#/reports/view/{report_id}`），`window.open` 需在点击事件栈内同步调用，被拦截时在按钮旁显示可点击链接。
- 初始化顺序：① `GET /api/me` 取得权限（未登录 401 → 显示"请先登录"与登录入口，仅接受站内回跳）；② `GET /api/reports/items/{report_id}` 取元数据（报告名、编号、类型、模板与版本、状态、生成时间、章节、归档状态）；③ 若状态非 `ready` 显示进度/失败原因与重试；④ `fetch('/api/reports/items/{report_id}/preview', {credentials:'same-origin'})` 校验 `application/pdf` → blob → iframe，页面卸载/重试前 `revokeObjectURL`；⑤ `GET .../charts` 渲染图表区。按钮一律在权限确认后渲染。
- 页面结构：工具栏（报告名 · 编号 · 模板版本 · 生成时间 ·「下载 PDF」`report.download` ·「下载全部图表 ZIP」`report.zip_download`+`report.chart_download` ·「返回报告列表」）；主区 PDF iframe；图表区按分组列图，逐张「PNG」「SVG」下载（`report.chart_download`），不可用项显示原因；第三期归档后显示「已归档」徽标与归档编号。
- 只读预览：无 `report.download` 时隐藏下载按钮；服务端对预览缓存加水印（`watermark=1`，页脚叠加"预览版·仅供 {username} 在线查看 · {时间}"），且不返回可下载的原件。浏览器收到 PDF 后仍可能复制或截图，界面不承诺阻止。
- 错误映射：403 → "当前版本未包含此功能"/"当前版本未授权该模板"；404 → "报告不存在或无权访问"（不重试）；409 → 状态冲突说明（排队中/失败原因/已删除）；503 → 渲染环境不可用说明；500 → "报告渲染失败，请联系管理员" + 重试。不把错误 JSON 塞进 iframe。
- 窄屏：保留「下载 PDF」兜底，单图下载为主，ZIP 可弱化，不横向溢出；iframe 无法内嵌 PDF 时提示改用下载/新窗口。

## 3. 接口与权限

以下路径相对 `/api/reports`；所有新接口同步登记 `api_endpoints`、`permission_endpoints`，并经后台版本配置写入 `plan_permissions`；否则 `check_routes` 启动失败。

### 3.1 权限码

| 权限码 | 中文名 | 覆盖接口/动作 | 类型 | 说明 |
|---|---|---|---|---|
| `report.read` | 查看报告导出 | `GET /items`、`GET /items/{id}` | 现有码保留 | 旧 `GET /api/reports` 仍挂此码；只返回最少元数据，不返回结果正文 |
| `report.generate` | 生成报告 | `GET /sources`、`GET /templates`、`POST /preview`、`POST /items`、`POST /items/{id}/retry` | 新增，默认关 | 另需 `analysis.read`；选自定义模板另需 `report.custom_template` + 模板授权 |
| `report.preview` | 在线预览 | `GET /items/{id}/preview` | 新增，默认关 | 无 `report.download` 时水印预览、隐藏下载 |
| `report.download` | 下载 PDF | `GET /items/{id}/pdf`、旧 `GET /api/reports/{job_id}/pdf` | 现有码语义收窄 | 不再隐含删除/图表/生成 |
| `report.chart_download` | 下载单个图表 | `GET /items/{id}/charts`、`GET /items/{id}/charts/{chart_id}` | 新增，默认关 | 清单与单图只列当前权限可见图 |
| `report.zip_download` | 打包下载图表 | `GET /items/{id}/charts.zip` | 新增，默认关 | 同时要求 `report.chart_download` |
| `report.delete` | 删除报告 | `DELETE /items/{id}` | 新增，默认关 | 仅本人报告；管理员不代删 |
| `report.custom_template` | 使用自定义模板 | 生成/预览时选择非内置模板 | 新增，默认关 | 第二期起与 `report_template_plans` 取交集；首期仅内置，不需要此码 |

权限拆分的动因：原设计把预览、下载、图表、删除都挂在 `report.download` 上，客户取得下载权即获得删除权；拆分后各能力可分别授权，且与 v6.1 的「软件版本—权限码—接口」配置模型兼容。迁移时 6 个新码默认不授予任何 `software_plans`，后台给出差异清单由管理员勾选。

### 3.2 接口清单

| 方法和路径 | 操作权限 | 说明 |
|---|---|---|
| `GET /sources` | `report.generate` | 本人可选的**成功**分析快照：`job_id/file_id/name/finished_at/derived_version/summary/sections_available`（按当前权限标注哪些章节可用及不可用原因）；不含 `result` 正文 |
| `GET /templates` | `report.generate` | 当前可选模板：`id/family_id/version/name/category/format/is_default/sections_supported/chapter_presets`；仅内置 + 已启用且对当前软件版本授权（且具备 `report.custom_template`）的自定义模板 |
| `POST /preview` | `report.generate`（+ `report.preview`） | 以与 `POST /items` 相同 body 渲染草稿预览 PDF（inline，`output='draft'`），不创建记录；返回 `application/pdf` |
| `POST /items` | `report.generate` | body：`job_id, template_id, sections[], cover{}, notes`；Header `Idempotency-Key`；返回 202 `{report_id, report_no, status:'queued'}` 或幂等复用 200/202；错误 400/403/404/409/429 |
| `GET /items` | `report.read` | 游标分页列表：`?cursor=&limit=&file_id=&template_id=&status=&category=&q=&from=&to=`；返回 `{items:[{report_id, report_no, title, subject_code, category, template_name, template_version, status, error_code, created_at, finished_at, archived}], next_cursor, total}`；不返回 `result/cover` 正文（`cover_json` 仅在详情） |
| `GET /items/{report_id}` | `report.read` | 元数据：上述字段 + `job_id/file_id/sections/cover/template_id/template_hash/grants_snapshot/归档信息`；非本人 404 |
| `POST /items/{report_id}/retry` | `report.generate` | 仅 `failed` 且未删除可重试，沿用原输入并复核权限；返回 202；其它状态 409 |
| `GET /items/{report_id}/preview` | `report.preview` | `inline`；有 `report.download` 时与下载同缓存键（无水印），否则 `watermark=1` 预览专用缓存；`Cache-Control: private, no-store`、`nosniff`、`X-Report-Cache: hit\|miss` |
| `GET /items/{report_id}/pdf` | `report.download` | `attachment` + RFC 5987 文件名；其它头同上 |
| `GET /items/{report_id}/charts` | `report.chart_download` | 清单：`{report_id, renderer_version, cache_hit, watermark, charts:[{id, name, group, variant?, variant_label?, formats[], available, reason_code?, reason?, width, height, filename, permission}]}`；只列当前权限可见项 |
| `GET /items/{report_id}/charts/{chart_id}?format=png\|svg&variant=c0` | `report.chart_download` | 单图下载（`attachment`）；`format` 仅 `png/svg`（缺省 png，否则 400）；`chart_id` 按注册表、`variant` 按清单内部键校验（否则 404）；无权限 403；`available:false` 或该格式超限未缓存 409 |
| `GET /items/{report_id}/charts.zip` | `report.zip_download` + `report.chart_download` | 当前可见可用图表全部可下载格式 + `manifest.txt`（报告编号、模板名/版本/摘要、渲染器版本、生成时间、权限摘要、每文件大小与 sha256）；UTF-8 条目名、重名追加序号；无可用图 404 |
| `DELETE /items/{report_id}` | `report.delete` | 软删除、取消未完成任务、清缓存与索引；返回 204/200；已归档且未解除保留期 → 409 |
| 旧 `GET /api/reports` | `report.read` | 保持旧格式（数组），仅返回旧快照对应记录；新客户端改用 `/items` |
| 旧 `GET /api/reports/{job_id}/pdf` | `report.download` | 保持旧行为：按当前权限裁剪 + 内置 Matplotlib 排版；对已迁移的快照不返回任何定制模板内容 |

### 3.3 校验顺序与状态码

1. 登录与会话（401），账号有效。
2. 权限：按 3.1 校验操作码（403），写接口另校验同源 `Origin`/`Referer`（403）。
3. 归属：`reports.owner_id == 当前用户` 或 `report_snapshots.owner == 当前用户`，否则统一 404（不暴露他人资源是否存在）。
4. 状态：`deleted_at IS NOT NULL` → 404；未 `ready` 的预览/下载/取图 → 409（带 `status` 与 `error_code`）。
5. 模板：模板存在、`enabled` 或已绑定但未删除、摘要一致、渲染环境可用；授权关系对当前软件版本有效（否则 403/500 视原因；撤权 403）。
6. 参数：字段长度/枚举/章节 id/`format`/`variant`/游标（400 或 404）。
7. 内容交集：`分析时已保存 ∩ 生成时选中章节 ∩ 当前有效权限 ∩ 模板区块` 为空 → 409 `no_visible_sections`（不生成空白 PDF）。
8. 缓存与渲染：命中且完整性校验通过直接返回；未命中取条目锁、锁内复查、渲染并原子落位；环境缺失且未命中 → 503；其它异常 500 并留日志（带 `report_id/stage`）。
- 响应头统一：`private, no-store`、`X-Content-Type-Options: nosniff`、`X-Report-Cache: hit|miss`；PDF/ZIP/单图 `Content-Disposition` 带 ASCII 回退与 `filename*`；不返回堆栈或内部路径。

### 3.4 内容裁剪规则

- 内容 = 分析时已保存的数据 ∩ 生成时授权并选中的章节 ∩ 访问时当前权限；**新增权限不自动补章**；降级后普通报告按交集重绘并提示被裁剪的章节，若无可见正文则拒绝（不生成空 PDF）。
- 模板内容同理：区块按模板方案 5.4 计算；模板授权的撤销按 3.3 第 5 条拒绝访问，可另选内置模板对同一快照「另生成一份」。
- 归档件禁止裁剪覆盖：归档下载要求当前权限覆盖归档时的全部章节权限，不满足则 403（见 5.4）。

### 3.5 删除与审计

- 删除 = 标记 `deleted_at` + 取消未完成任务 + 删除 `report_pdf_cache` 全部变体与磁盘文件；`report_audit` 记 `delete`；不可恢复；原始脑电与分析快照不受影响（删除记录时的级联检查见 5.5）。
- 审计动作：`create`、`generate`（成功/失败）、`retry`、`download_pdf`、`download_chart`、`download_zip`、`delete`、`archive`、`archive_revoke`。
- 落库策略：`create/generate/retry/delete` 必写；`download_pdf`（仅 `attachment`）、`download_zip`、`download_chart` 写入 `report_audit`；行内预览与草稿预览只打结构化日志、不落库，避免每次打开预览都写表。审计记录只含操作者、归属、报告编号、模板编号、动作、结果、原因码与 `chart_id/variant/format` 等，不写脑电正文与身份资料；写失败只记日志不阻塞业务。

### 权限组合验收补充

- 草稿预览同时校验生成、分析读取和预览权，沿用正式预览的水印规则。只有生成权且具备读取依赖时，生成成功停留在列表，不请求预览文件。
- 任务排队后若客户版本到期，执行和交付前重新核对权限。已删除或已撤权的任务不得发布旧文件。重试沿用原输入，不自动切换模板。
- 数据源授权按图独立保存。仅有 ICA 功能而无重参考权限时，单独保存 ICA 输入与输出的同窗副本供 ICA 对比，不能读取重参考参数或导出重参考图。重参考对比同理保存本步骤输入输出。副本仅在对应图获授权时使用，不加入通用结果接口。

## 4. 图表与数据口径

### 4.1 阶段数据契约

分析管线实际阶段（`core.py`）：`raw` → `repaired`（坏导插值后、滤波前）→ `filtered`（滤波后、重参考前）→ `referenced`（重参考后、ICA 前）→ `cleaned`（最终输出，未执行 ICA 时等于 `referenced`）。每个阶段在计算时截取**相同时窗、相同通道、相同时间轴**的副本并记录是否执行；未执行某步骤时标 `executed:false`，不宣称产生处理效果；不得用最终数据冒充中间阶段。

```jsonc
"chart_data": {
  "schema_version": 1,
  "window": { "start_seconds": 0.0, "seconds": 10.0, "times_seconds": [/* ≤1500 点 */] },
  "channels": ["Cz", "Pz"],                       // 分析通道 + 至多 1 个对照通道
  "stages": {
    "raw":        { "executed": true,  "waveform": { "Cz": [/* … */] } },
    "repaired":   { "executed": true,  "params": { "interpolated_channels": ["Fp1"] }, "waveform": {…} },
    "filtered":   { "executed": true,  "params": { "low_hz": 0.5, "high_hz": 45, "notch_hz": null, "order": 4, "phase": "zero-phase" }, "waveform": {…} },
    "referenced": { "executed": true,  "params": { "method": "average", "reference_channels": [] }, "waveform": {…} },
    "cleaned":    { "executed": true,  "params": { "method": "infomax", "fit_highpass_hz": 1.0, "excluded_components": [2, 5], "n_components": 8 }, "waveform": {…} }
  },
  "stage_psd": {                                  // analysis.psd 具备时保存；各阶段同一参数
    "params": { "window_seconds": 2.0, "overlap": 0.5, "window": "hann", "freq_min_hz": 0.0, "freq_max_hz": 40.0, "unit": "uV^2/Hz" },
    "repaired": { "frequencies_hz": [/* ≤64 点，先全网格计算再等比抽稀 */], "Cz": [/* … */] },
    "filtered": {…}, "referenced": {…}, "cleaned": {…}
  },
  "ica_components": [ /* 最多 8 个成分：index/excluded/variance_percent/weights[{channel,value,topomap_position}]/activity_times_seconds/activity_mean/psd{frequencies_hz,power} */ ]
}
```

- **采集时机与权限**：`_compute_analysis` 在 `preprocess_event_related` 各阶段完成后截取。`raw` 与 `cleaned` 波形随 `processing.read` 保存；`repaired`/`filtered` 及对应 `stage_psd` 需 `processing.filter`；`referenced` 及对应 `stage_psd` 需 `processing.reference`；`stage_psd` 全部需 `analysis.psd`；`ica_components` 需 `processing.ica`。未执行的阶段写 `executed:false`，其输出沿用上一步有效信号。授权允许时保存该阶段输出供下一步作为基线，禁止通过别名读取未授权阶段；分析时缺权 → 不写入对应块，之后升级版本按 `not_captured_at_analysis` 给出原因，不追溯回填。
- **体积**：单份 `chart_data` 目标 ≤ 250 KB（5 阶段 × 2 通道 × ≤1500 点 + 阶段 PSD ≤ 64 点 + ICA 摘要）。
- **比较图 PSD**：必须从对应阶段的全采样率片段按统一参数计算（相同窗长、窗函数、重叠、频率网格、单位），保存参数后再抽稀显示；绘图降采样先抗混叠（分段均值/低通），不得直接步进抽样。
- **历史回读**：旧快照无 `chart_data`；`raw_waveform` 可从本人原始文件按校验和一致时重算片段，其余阶段依赖 `chart_data`，缺失给 `legacy_snapshot`。
- **兜底口径**：`filter_comparison` 只对比 `repaired`（滤波前）与 `filtered`（滤波后），**不混入重参考或 ICA**；重参考效果看 `reref_comparison`（`filtered` vs `referenced`）；ICA 去伪迹看 `ica_comparison`（`referenced` vs `cleaned`）；整体效果看 `overall_comparison`（`raw` vs `cleaned`）。

### 4.2 文件交付与命名

- 展示文件名：`{匿名受试编号}-{报告短编号}-{图名}[ -{条件或通道}]-{YYYYMMDD}.{png|svg}`；报告 PDF：`{匿名受试编号}-{报告编号}-{报告类型}.pdf`；ZIP：`{匿名受试编号}-{报告编号}-图表.zip`。记录名/标题部分清洗路径字符、控制字符、折叠空白、截断 60 字符；清洗后为空用固定词。
- 响应头同时给 ASCII `filename="EEG-{report_id 前 8 位}.{ext}"` 与 RFC 5987 `filename*=UTF-8''...`，总长 ≤ 150 字节；ZIP 条目 UTF-8 标志位、重名追加 `-2`、`-3`。
- 清单项：`id/name/group/variant(c0,c1…)/variant_label/formats/available/reason_code/reason/width/height/filename/permission`；单图 `?variant=` 只接受清单内部键；用户输入不参与磁盘路径，磁盘只使用 `cache_key/report_id/chart_id/variant`。
- 双格式：每图同时产出 PNG（约 150 DPI，用于 PDF/DOCX 嵌入与默认下载）与 SVG（`svg.fonttype='path'`，仅单独下载与 ZIP，不嵌入 PDF/DOCX）；单格式超 5 MB 不缓存、`formats` 缺该格式、该格式单图 409（`format_too_large`）。
- 图注与元数据：每张图带底部图注（匿名显示名、报告编号短码、通道、时窗、单位、关键参数、分析时间/生成时间、算法版本、模板与渲染器版本），PNG 写 `tEXt`，SVG 写 `<title>/<desc>`；图内除受控字段外不渲染任意用户输入。
- **不承诺字节一致**：PDF 转换可能重编码图片、PDF 元数据/字体子集/LibreOffice 版本都会影响文件字节；验收比对数据、坐标、图注与版式，不比对 PDF 字节；缓存条目在有效期内按已存 `sha256` 校验命中，重建后更新摘要。
- 归档（5.4）保存原件字节与摘要，归档下载按归档件自身摘要校验。

### 4.3 图表注册表

期次：**一期**（内置版核心，P0）/ **二期**（DOCX 模板与扩展，P1）/ **三期**（预留，P2，不在一二期实现）。所有图由服务端 `report_charts.py` 用 Matplotlib 从当前权限裁剪后的快照绘制（原始波形优先使用快照，缺失才核验原文件并回读）。

| 图 id | 名称 | 分组 | 数据来源 | 所需权限 | 绘制口径 | 期次 |
|---|---|---|---|---|---|---|
| `raw_waveform` | 原始数据波形图 | 原始与预处理 | 原始文件或快照 `stages.raw`（只读） | `processing.read` | `t0 = max(0, 首个事件 − 1s)`（无事件 0），长 10 s；最多 8 通道纵向堆叠（`selected_channel` 优先）；≤1500 点/通道；图注"原始数据未经滤波，仅作记录查看"；原始文件缺失且无快照片段 → `file_missing` | 一期 |
| `electrode_map` | 电极定位图 | 原始与预处理 | `source_metadata.channel_positions`/`montage` | `recording.read` | 2D 俯视轮廓 + 电极点与通道名；标注未定位通道数量；无坐标 → `no_electrode_coordinates` | 一期 |
| `reref_waveform` | 重参考后代表通道波形图 | 原始与预处理 | `stages.referenced.waveform` | `processing.reference` | 通道 = 分析通道（+ 至多 1 对照），同 `raw_waveform` 时窗；图注写明参考方式与参考通道 | 一期 |
| `overall_comparison` | 原始与预处理后波形对比图 | 原始与预处理 | `stages.raw` vs `stages.cleaned` | `processing.read` | 上下两栏同尺度：原始片段 / 最终片段；图注列出已执行与未执行的阶段；若 `cleaned.executed=false` 且无任何步骤执行 → `stage_not_executed` | 一期 |
| `bad_channel_map` | 坏导空间分布图 | 质量 | `quality` 分项中的坏导/平直/已插值通道 + `channel_positions` | `quality.read` + `recording.read` | 三态区分：异常被判坏、已插值、其余已评估（未评估单列）；图注写明判据（平直检测/人工标记）；无坐标 → `no_electrode_coordinates` | 一期 |
| `filter_comparison` | 滤波前后波形与功率谱对比图 | 原始与预处理 | `stages.repaired` vs `stages.filtered`；`stage_psd.repaired` vs `stage_psd.filtered` | `processing.filter` + `analysis.psd` | 上栏波形（同通道同时窗叠加）+ 下栏 PSD（≤40 Hz）同时成立才生成；图注标注高通/低通/陷波/阶数/相位；不做单栏降级 | 一期 |
| `reref_comparison` | 重参考前后波形对比图 | 原始与预处理 | `stages.filtered` vs `stages.referenced` | `processing.reference` | 上下两栏同尺度（参考前/参考后）；参考方式为 `recorded`（未重参考）→ `stage_not_executed` | 一期 |
| `ica_comparison` | ICA 去除前后波形对比图 | ICA | `stages.referenced` vs `stages.cleaned` | `processing.ica` | 同轴同尺度叠加；注明被排除成分序号与数量；未拟合 ICA → `stage_not_executed`，拟合但无排除成分 → `components_not_excluded` | 一期 |
| `event_counts` | 匹配事件数柱状图 | 事件与 ERP | `event_related.groups`（保留/拒绝）、`rejected_by_reason` | `analysis.erp` | 每条件一组柱（保留/拒绝）；图注标注拒绝原因计数（boundary/peak_to_peak）与阈值；无匹配事件 → `no_events` | 一期 |
| `erp_binned` | 基线校正后的跨 Bin 平均波形图 | 事件与 ERP | `event_related.time_seconds`、`groups[].channels[selected_channel]` | `analysis.erp` | 每个条件按 **Bin 宽 50 ms** 等分取均值；横轴 Bin 中心（ms），纵轴 µV，各条件叠加；**仅分析通道**、不做跨通道平均；图注标基线窗口、通道、Bin 宽 | 一期 |
| `ica_topomap` | ICA 成分头皮分布 | ICA | `ica_components[].weights/topomap_position` | `processing.ica` | 最多 8 成分网格，标序号、方差占比、是否排除；`maps_available=false` → `ica_maps_unavailable` | 一期 |
| `ica_activity` | ICA 成分平均活动 | ICA | `ica_components[].activity_mean/activity_times_seconds` | `processing.ica` | 各成分试次平均活动波形网格；图注标方法、拟合高通、成分数 | 一期 |
| `ica_psd` | ICA 成分功率谱 | ICA | `ica_components[].psd` | `processing.ica` | 各成分活动 PSD（≤40 Hz）分网格 | 一期 |
| `psd_curve` | 功率谱密度曲线 | 频谱 | 快照 `spectrum` | `analysis.psd` | 分析通道 Welch PSD（≤40 Hz） | 一期 |
| `erp_waveform` | ERP 平均波形 | 事件与 ERP | `event_related.groups[].channels` | `analysis.erp` | 每个事件条件一张（`variant=c0,c1…`），分析通道；图注试次数与分段/基线 | 一期 |
| `bandpower_bar` | 各通道频带功率柱状图 | 频带 | 快照 `bandpower`/`channel_bandpower` | `analysis.bandpower` | 分通道绝对功率、按频带分组；标频带边界与单位；不混用相对功率 | 一期 |
| `bandpower_topomap` | 各频带功率脑地形图 | 频带 | 分通道频带功率 + `channel_positions` | `analysis.bandpower` + `recording.read` | 每个频带一张子图（频带定义取分析输出）；标注单位、色限、插值方法；有效坐标 < 3 → `insufficient_coordinates` | 一期 |
| `psd_overlay` | 各通道 PSD 叠加图 | 频谱 | `spectrum`/各通道 PSD | `analysis.psd` | 全部分析通道同轴叠加（≤40 Hz），图例与通道数；通道 > 10 时循环配色并折叠图例 | 二期 |
| `bandpower_relative` | 相对频带功率分布图 | 频带 | 各通道频带功率 | `analysis.bandpower` | 各频带占 0–40 Hz 总功率的百分比（100% 堆叠或分组柱）；分母与频带边界写入图注 | 二期 |
| `erp_compare` | ERP 不同条件对比图 | 事件与 ERP | `groups[].channels[selected_channel]` | `analysis.erp` | 全条件同轴叠加（与 `erp_waveform` 每条件一张互补）；图注条件名与试次数 | 二期 |
| `erp_peak_table` | ERP 峰值与潜伏期表（表，非图） | 事件与 ERP | `groups[].channels` | `analysis.erp` | 受控区块 `erp_peak_table`，列：条件/通道/峰型（正峰/负峰）/峰值 µV/潜伏期 ms/搜索窗；按分析通道逐条件列出；不参与单图下载与 ZIP | 二期 |

首版运动相关分析接入 Hilbert 曲线、Morlet 时频图（timefreq_map）、条件及通道对比和数值表。保留方法、单位、零点、基线、色阶、比较方向与有效数。feature_distribution 待独立特征工程验收后启用。

**可用性原因码**

| `reason_code` | 触发条件 | 中文 `reason` |
|---|---|---|
| `permission_missing` | 该图所需权限不在当前权限集合（清单不列该项，单图直连 403；区块槽位留空） | 当前版本未包含此功能 |
| `legacy_snapshot` | 图表功能上线前的旧快照，无 `chart_data` | 改造前的历史报告缺少图表数据，需重新运行分析 |
| `not_captured_at_analysis` | 有 `chart_data` 但缺该图所需阶段/块（分析时无对应权限） | 分析时当前版本未包含该功能，图表数据未保存；请在包含此功能的版本下重新分析 |
| `stage_not_executed` | 阶段未执行（未重参考、未拟合 ICA、无预处理步骤等） | 本次分析未执行该处理步骤，无可对比差异 |
| `components_not_excluded` | ICA 已执行但未排除任何成分 | 本次 ICA 未排除成分，无去伪迹效果可对比 |
| `file_missing` | 原始记录已删除且快照无可用片段（仅 `raw_waveform`） | 原始记录已删除或不可用 |
| `no_electrode_coordinates` | 记录无任何电极坐标 | 该记录没有电极坐标，无法绘图 |
| `insufficient_coordinates` | 有效坐标不足以插值（地形图 < 3） | 电极坐标不足，无法绘制地形图 |
| `no_events` | 无匹配事件 | 当前参数下没有匹配事件，无法绘制事件相关图 |
| `ica_maps_unavailable` | ICA 未生成头皮分布数据 | 本次 ICA 未生成头皮分布数据 |
| `chart_data_insufficient` | 阶段/字段存在但为空或长度不足 | 绘图数据不足 |
| `format_too_large` | 单格式超过 5 MB 未缓存 | 文件过大，未生成下载缓存 |

## 5. 存储、迁移与恢复

### 5.1 表结构（v8）

```sql
-- 旧快照增列（不新增行；旧报告不生成 reports）
ALTER TABLE report_snapshots ADD COLUMN schema_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE report_snapshots ADD COLUMN chart_data TEXT NOT NULL DEFAULT '';
CREATE INDEX report_snapshots_owner_file ON report_snapshots(owner, file_id, finished_at);
CREATE INDEX report_snapshots_owner_finished ON report_snapshots(owner, finished_at);

CREATE TABLE reports (
    report_id       TEXT PRIMARY KEY,                 -- 'rpt_' + 12 位 hex
    report_no       TEXT NOT NULL UNIQUE,             -- 'R{YYYYMMDD}-{6位}'
    job_id          TEXT NOT NULL REFERENCES report_snapshots(job_id) ON DELETE RESTRICT,
    owner_id        INTEGER NOT NULL,
    template_id     INTEGER NOT NULL REFERENCES report_templates(id) ON DELETE RESTRICT,
    template_hash   TEXT NOT NULL,                    -- 生成时模板 sha256（内置为资源清单摘要）
    template_name   TEXT NOT NULL,                    -- 生成时快照（展示用）
    template_version INTEGER NOT NULL,
    template_format TEXT NOT NULL,
    snapshot_hash   TEXT NOT NULL,                    -- sha256(result || chart_data)
    cover_json      TEXT NOT NULL,                    -- 见 2.4
    sections_json   TEXT NOT NULL,                    -- 章节 id 数组
    grants_snapshot TEXT NOT NULL,                    -- 生成时权限码排序串（审计/提示）
    status          TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','generating','ready','failed')),
    error_code      TEXT NOT NULL DEFAULT '',
    error_message   TEXT NOT NULL DEFAULT '',
    created_at      REAL NOT NULL,
    started_at      REAL,
    finished_at     REAL,
    deleted_at      REAL,
    request_key     TEXT,
    request_hash    TEXT NOT NULL,
    UNIQUE (owner_id, request_key)
);
CREATE INDEX reports_owner_created ON reports(owner_id, created_at DESC, report_id DESC);
CREATE INDEX reports_owner_job ON reports(owner_id, job_id);
CREATE INDEX reports_job ON reports(job_id);
CREATE INDEX reports_template ON reports(template_id);
CREATE INDEX reports_active ON reports(status) WHERE deleted_at IS NULL;

CREATE TABLE report_pdf_cache (
    cache_key        TEXT PRIMARY KEY,                -- 见 5.3
    report_id        TEXT NOT NULL REFERENCES reports(report_id) ON DELETE CASCADE,
    owner_id         INTEGER NOT NULL,
    grants_hash      TEXT NOT NULL,
    output           TEXT NOT NULL DEFAULT 'pdf' CHECK (output IN ('pdf','draft')),
    watermark        INTEGER NOT NULL DEFAULT 0,
    renderer_version TEXT NOT NULL,
    relative_path    TEXT NOT NULL,                   -- 相对 data/
    size_bytes       INTEGER NOT NULL,
    sha256           TEXT NOT NULL,
    charts_manifest  TEXT NOT NULL DEFAULT '[]',
    created_at       REAL NOT NULL,
    last_access_at   REAL NOT NULL,
    expires_at       REAL
);
CREATE INDEX report_pdf_cache_report ON report_pdf_cache(report_id);
CREATE INDEX report_pdf_cache_lru ON report_pdf_cache(last_access_at);

CREATE TABLE report_audit (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id    INTEGER NOT NULL,
    owner_id    INTEGER NOT NULL,
    report_id   TEXT,
    template_id INTEGER,
    action      TEXT NOT NULL CHECK (action IN ('create','generate','retry','download_pdf','download_chart','download_zip','delete','archive','archive_revoke')),
    result      TEXT NOT NULL DEFAULT 'ok' CHECK (result IN ('ok','denied','failed')),
    reason_code TEXT NOT NULL DEFAULT '',
    detail      TEXT NOT NULL DEFAULT '',             -- JSON：chart_id/variant/format 等，不含脑电正文与身份资料
    created_at  REAL NOT NULL
);
CREATE INDEX report_audit_report ON report_audit(report_id, created_at);
CREATE INDEX report_audit_actor ON report_audit(actor_id, created_at);

-- 第三期
CREATE TABLE report_archives (
    report_id         TEXT PRIMARY KEY REFERENCES reports(report_id) ON DELETE RESTRICT,
    archive_no        TEXT NOT NULL UNIQUE,
    relative_path     TEXT NOT NULL,                  -- data/report_archives/{report_id}.pdf
    sha256            TEXT NOT NULL,
    size_bytes        INTEGER NOT NULL,
    template_hash     TEXT NOT NULL,
    renderer_env_json TEXT NOT NULL,                  -- LibreOffice/字体/OS/渲染器版本
    sections_json     TEXT NOT NULL,
    grants_json       TEXT NOT NULL,                  -- 归档时章节权限清单
    archived_by       INTEGER NOT NULL,
    archived_at       REAL NOT NULL,
    retain_until      REAL,                           -- NULL=未配置保留期：不自动清除、禁止物理删除
    revoked_at        REAL
);
```

`report_templates` 与 `report_template_plans` 的 DDL 见模板方案第 3 节；`reports.template_id` 外键 `RESTRICT` 保证被引用模板不可删。

### 5.2 迁移步骤（v7 → v8）

1. 停写或选低峰；备份整库（在线备份 API）与 `data/report_templates/`、`data/report_archives/`；统计旧快照数与磁盘占用。
2. 单事务 `BEGIN IMMEDIATE`：建 `report_templates` → 写内置种子 → 建 `report_template_plans` → 建 `reports`、`report_pdf_cache`、`report_audit`、`report_archives` 及索引 → 旧快照加列 → 权限登记（8 个权限码、全部新接口，`api_endpoints`/`permission_endpoints`，不授予任何 `software_plans`）→ `PRAGMA user_version=8`。
3. 迁移后校验：外键 `PRAGMA foreign_key_check`；旧快照数不变且 `chart_data` 为空串；旧接口抽查可出内置 PDF；`check_routes` 通过；新列表对旧数据为空。
4. 回滚：事务失败自动回滚；已在生产迁移后回退需还原备份（文档迁移脚本幂等，重复启动不重复执行）。
5. WAL：迁移同版本启用 `PRAGMA journal_mode=WAL`（持久）、`busy_timeout=5000`；备份改用在线备份 API/停服复制，不可在 WAL 下仅拷主库文件。

### 5.3 缓存、锁与确定性

**缓存键**

```
cache_key = sha256( owner_id | report_id | snapshot_hash | template_hash | cover_hash | sections_hash
                    | grants_hash | output | watermark | renderer_version )
```

- `grants_hash` = 当前有效权限码排序后用 `,` 连接的 sha256；`cover_hash`/`sections_hash` = `cover_json`/`sections_json` 规范化的 sha256；`output` ∈ `pdf|draft`（草稿预览独立缓存，不入 `reports`）；`watermark` ∈ `0|1`（无 `report.download` 的预览走 1，与下载缓存隔离）；`renderer_version` 为常量 `REPORT_RENDERER_VERSION`（改动绘制/排版/模板渲染/字体回退或 LibreOffice 主版本时 +1）。
- 命中：索引存在、PDF 与 manifest 内所有可用图表文件大小/sha256 校验通过 → 更新 `last_access_at`（节流 1 小时/次）→ 返回 `X-Report-Cache: hit`。
- 未命中：按 5.3 锁流程渲染一次并原子落位；图表与 PDF 同一次生成、同一 key、同一权限裁剪；权限/模板/封面/章节/水印/渲染器任一变化 → 新 key，旧变体留待 TTL/LRU 淘汰，绝不误用。
- 确定性：同 key 在缓存有效期内字节固定（按索引 sha256 校验）；**删除重建不保证字节一致**，只保证数据、坐标、图注与版式可复核；图注时间取 `finished_at`/`generated_at`（数据时间），不写渲染时刻。

**锁层次（避免自锁/死锁）**

| 锁 | 作用域 | 获取位置 | 规则 |
|---|---|---|---|
| L1 条目锁 | 按 `cache_key`（`report_id` 相关变体互斥） | 缓存生成/删除外层 | 进程内锁表（`dict[key → Lock]` + 全局小锁）+ 跨进程文件锁 `systems/data/report_cache/.locks/<key>.lock`（Windows `msvcrt.locking`，POSIX `fcntl.flock`，带超时）；锁内**必须再查一次缓存** |
| L2 绘图锁 | 全局唯一 `_plot_lock`（现有 `report_pdf._pdf_lock` 更名） | `report_charts` 每个 Figure 绘制段、`report_pdf` 内置排版绘制段内部各取一次 | 不可重入 `Lock`；**禁止在外层再次获取**：v8 把 `render_pdf` 入口改为无锁 `render_builtin`，内部 `_draw` 持锁；持有 L1 时只调用无锁入口 |
| L3 LibreOffice 信号量 | 全局 `Semaphore(2)`（`EEG_REPORT_LO_CONCURRENCY` 可调） | 仅 docx→pdf 转换子进程期间 | 不持有 L2；转换结束/超时/异常立即释放；单次转换独立临时 profile，超时 60 s 杀进程树 |

- 固定获取顺序：**L1 → L2（画完即放）→ L3**。L2 与 L3 不同时持有；数据库事务不与任何锁嵌套：先短事务读状态/索引 → 取 L1 → 渲染 → 短事务写索引（事务内复核 `reports` 存在、`deleted_at IS NULL`、`template_hash` 未变，否则丢弃产物返回 404/409）→ 放 L1 → 懒清理。
- 试渲染（模板方案）不创建 `reports`，但走同一 L3 信号量与临时目录规则；不占 L1/L2 以外的全局锁。
- 删除报告：取该 `report_id` 全部变体的 L1（按 key 排序依次获取，防交叉死锁）→ 软删除 + 删缓存与索引 → 放锁；等待超时返回 503 并提示稍后重试。
- 崩溃恢复：启动时清理 `.tmp-*` 残留、回收无索引文件的孤儿与索引指向已删报告的条目；不删除正在使用的锁文件以外的任何在用文件（锁文件本身不删，按 LRU 清理目录时跳过 `.locks`）。

**容量与淘汰参数**

| 参数 | 默认值 | 说明 |
|---|---|---|
| 缓存目录 | `systems/data/report_cache/` | 固定位于 `data/` 下，不提供环境变量外置；`relative_path` 一律相对 `data/` |
| 总容量上限 | 512 MB（`EEG_REPORT_CACHE_MAX_MB`） | 单份 PDF + 图表 PNG/SVG 约 0.3–1.2 MB，约容纳 400–1,700 份；计入 `.pdf` 与 `<cache_key>/` 全部图表文件 |
| 条目 TTL | 30 天未访问（`EEG_REPORT_CACHE_TTL_DAYS`） | 按 `last_access_at` 计提；过期条目在下一次写入前清理 |
| 单文件上限 | PDF 20 MB；PNG 5 MB；SVG 5 MB | 超限 PDF 不缓存但正常返回；超限图表格式不进 `formats`、单图该格式 409；PNG 超限时 PDF 内嵌临时生成不缓存 |
| 淘汰 | LRU（`last_access_at ASC`） | 当前请求产物保留；删除条目时同删 PDF、图表目录与索引行 |
| 清理时机 | 启动时 + 每次写入前懒清理 | 先清过期与孤儿，再容量淘汰；不引入后台定时任务 |
| 草稿预览 | `output='draft'` | 与正式缓存同库同淘汰；不写 `reports`、不参与归档 |

### 5.4 归档（第三期）

- 归档动作：对 `ready` 报告生成不可变 PDF 原件（当前权限交集下渲染到 `output='archive'` 一次性缓存 → 复制到 `data/report_archives/{report_id}.pdf` 并计算 sha256），写入 `report_archives`（模板摘要、渲染环境、章节权限清单、归档人、时间、保留期）；归档后 `reports` 正常访问仍走缓存，归档件仅供原件下载。
- 归档下载：要求当前权限**覆盖归档时全部章节权限**（否则 403），并校验文件 sha256 与记录一致；异常阻断并告警，不返回损坏文件。
- 归档保留期内禁止物理删除（`DELETE` 返回 409 并提示保留期至 `retain_until`）；`retain_until IS NULL` 表示未配置，不自动清除。解除保留/撤销归档写 `archive_revoke` 审计；撤销后可按普通报告规则删除。
- 第三期不做批量生成自动归档；机构定制与批量导出另行设计。

### 5.5 删除、级联与保留

- 删除报告：软删除 `reports.deleted_at` + 取消未完成任务 + 按 `report_id` 清全部缓存变体与索引；立即停止访问（列表不显示、接口 404）；`report_audit` 记 `delete`。不删除快照与原始脑电。
- 删除脑电记录/快照前：列出关联的 `reports` 与 `report_archives`；存在未过保留期的归档或未删除报告时阻止级联并提示先处理；`report_snapshots.job_id` 被 `reports` 外键 RESTRICT。
- 账号停用/到期：不影响其报告与归档数据，恢复后可访问；账号标记删除不级联（同前）。
- 审计保留：`report_audit` 随库备份；管理后台可按报告编号/操作者/动作/时间查询（第三期可在报告详情页显示留痕摘要）。

### 5.6 并发与排队

- **单进程前提**：uvicorn 未设 workers，进程内锁与 `_analysis_jobs` 内存任务态成立；多 worker/多实例前必须启用文件锁（L1 已含）并把分析任务态迁到数据库/独立任务进程。
- **分析不阻塞事件循环**：`POST /api/files/{fid}/analyze` 的同步分支改为线程池执行（`run_in_threadpool`）或统一走后台任务 + 轮询；`_compute_analysis` 不得在 `async def` 线程运行。
- **分析并发闸门**：全局 `BoundedSemaphore(EEG_ANALYSIS_MAX_CONCURRENCY，默认 2)`；未取得许可的任务保持 `queued`；每用户同时活动分析 ≤ 1，超出 429。内存准入：并发数 × 单任务峰值 ≤ 可用内存 60%。
- **报告生成并发**：`POST /items` 只入队；后台线程取 L1/L2/L3 渲染。每用户同时 `queued/generating` 报告 ≤ 3；不同报告同权限命中缓存时互不阻塞；未命中时按 L1（同 key 再查缓存只渲染一次）→ L2（绘图串行）→ L3（LO 并发 2）排队，等待上限 120 s，超时 503。
- **线程池**：同步端点与 `BackgroundTasks` 同步函数共享默认线程池（约 40 线程）；等待锁会占用线程，故渲染队列必须有 120 s 上限与 429 背压；重任务（分析、渲染）全部不在事件循环线程执行。
- **SQLite**：WAL + `busy_timeout=5000` + 写事务 `BEGIN IMMEDIATE` 短事务；`connect()` 不再每次执行 DDL/迁移检查（挪到启动一次）；所有写路径（快照落库、`reports` 更新、审计、缓存索引）保持毫秒级短事务，不与渲染锁嵌套；备份用在线备份 API。
- 压测验收场景：10 用户同时各提交 1 个分析 + 各生成 1 份报告 → 分析按闸门排队、渲染按 L2/L3 串行/并发、下载命中缓存不排队；期间登录、列表、删除接口响应不被阻塞；无 `database is locked` 与死锁（超时保护在 5 s 内触发并释放）。

**阶段数据验收补充**  
以未插值但执行滤波的记录验证滤波前基线等于原始片段，滤波对比仍可用。未重参考但执行 ICA 排除时，ICA 前基线等于滤波输出。未执行的步骤仅跳过自身效果图。缺失真实输入时禁止推测基线。使用同一批模拟数据核对图中数值与源数组、频带表和导出文件的一致性。

## 6. 分期与验收

| 期次 | 交付范围（评审建议对应） | 关键点 |
|---|---|---|
| 一期 | 分析与报告分离（`reports`）、内置科研版、报告对话框（封面信息、章节选择）、在线预览、PDF 下载、核心图表（P0：PSD、ERP、事件柱状、跨 Bin、频带柱状、频带地形、电极定位、坏导分布、原始/重参考/整体、滤波/重参考/ICA 对比、ICA 三图）、权限拆分与登记、删除与审计、缓存与锁、并发闸门、迁移 | 内置模板按 `sections` 呈现报告类型；只输出 PNG 嵌入；新权限默认关；旧接口兼容 |
| 二期 | 管理员上传 DOCX 模板、多模板启用与授权、默认切换、自定义章节与模板类型、PNG/SVG 单图与 ZIP 下载、P1 图表（`psd_overlay`、`bandpower_relative`、`erp_compare`、`erp_peak_table`） | 双场景试渲染、模板授权按软件版本、模板安全校验、模板健康检查 |
| 三期 | 正式归档（原件+摘要+保留期）、批量生成/导出、机构模板与配置、扩展运动图及特征图（P2）与机器学习章节 | 归档不可变与保留期约束；特征/ML 待指标与验证范围确定后接入 |

**一期验收**

1. 分析成功不产生 `reports` 行；对话框章节复选框按「结果存在 × 权限 × 模板支持」禁用并给出原因；至少选一章才可提交；同一 `job_id` 生成两份不同章节/封面的报告，各自 `report_id`、`report_no`、缓存与审计，互不影响。
2. 封面字段：默认匿名受试编号 `S-xxxxxx`；长度/枚举校验 400；`notes` 换行保留、控制字符剔除；未填字段 PDF 显示「—」；修改封面生成新报告、旧报告不变；报告不出现原文件名与路径。
3. 状态与幂等：提交 202 后列表出现「生成中」→「可用」；同 key 同 body 重试返回同一 `report_id`，同 key 不同 body 409；仅 `failed` 可重试并复核权限；每用户活动报告 > 3 返回 429。
4. 权限：保留原有读取和下载授权，新增操作默认关闭，接口按实际路径登记，功能开关独立校验；在已有读取权上仅增加 `report.preview` 时预览带水印、无下载按钮、直接请求下载/单图/ZIP 403；再给 `report.download` 后预览与下载为同一无水印缓存；`report.zip_download` 缺 `report.chart_download` 时 403；删除仅 `report.delete` 且仅本人。
5. 预览页：新标签页打开，先 `/api/me` 再渲染按钮；未登录提示；非本人/已删除 404 不重试；未完成 409 显示状态；`blob:` iframe 正常、卸载释放；`Content-Disposition: inline` 与 `attachment` 切换；`nosniff`、`private, no-store`、`X-Report-Cache` 头正确。
6. 阶段口径：`filter_comparison` 仅用 `repaired` vs `filtered` 与对应阶段 PSD；`reref_comparison` 用 `filtered` vs `referenced`；`ica_comparison` 用 `referenced` vs `cleaned`；`overall_comparison` 用 `raw` vs `cleaned`；未执行阶段/无排除成分分别返回 `stage_not_executed`/`components_not_excluded`，不出空图。
7. 图表（一期全部）：PNG 合法（`%PNG`、尺寸 > 0）与 SVG 合法（XML、根 `<svg`、含图注文本）；权限裁剪后清单不列无权项、单图 403；无坐标/坐标不足/无事件/旧快照/分析时缺权分别给出正确 `reason_code`；`?format=` 非法 400、未知 `chart_id`/`variant` 404、`available:false` 或超限 409；ZIP 含各可用格式与 `manifest.txt`（sha256）、UTF-8 条目名唯一；SVG 不进入 PDF/DOCX。
8. 缓存与确定性：同权限重复预览/下载/取图只渲染一次（含并发两线程只渲染一次）；权限变化/水印变化/模板或封面章节变化生成新 key；删/改任一缓存文件或升级 `REPORT_RENDERER_VERSION` 整条重建；TTL/LRU 生效且当前产物保留；删除缓存后重建不要求字节相同，但数据、坐标、图注与版式一致；图注时间不随渲染时刻变化。
9. 锁与并发：持有 L1 渲染不再获取 `_pdf_lock`（旧入口已改为无锁），同线程调用 5 s 内返回、无自锁；10 用户并发分析 + 生成 + 下载时，登录/列表/删除不被阻塞，无 `database is locked`，无 `.tmp-*` 残留与孤儿缓存；L2 与 L3 不同时持有（转换期间绘图可继续）。
10. 删除与级联：删除后列表消失、接口与已打开预览页 404、缓存按 `report_id` 清除、任务被取消且写索引前复查丢弃产物；删除记录/快照前列出关联报告并阻止误级联；`report_audit` 记录 `create/generate/retry/download_pdf/download_chart/download_zip/delete`，`preview` 只打日志；旧接口对旧快照仍可出内置 PDF。
11. 迁移：v7→v8 单事务、幂等、失败回滚；`foreign_key_check` 通过；旧快照数不变；新列表为空；WAL 生效；备份可恢复且恢复后校验一致。

**二期验收**：模板方案第 8 节 12 条 + 本规划 P1 图表（`psd_overlay`、`bandpower_relative`、`erp_compare`、`erp_peak_table` 区块）与 ZIP/单图权限组合、模板授权与停用差异、归档前迁移。

**三期验收**：归档原件摘要一致、权限收回阻断、保留期与删除冲突（409）、批量导出与机构配置、P2 图表在数据契约扩展后可用。

---

<details>
<summary>修订前原稿，仅供追溯，已被正文替代，不作为开发或验收依据</summary>

# EEG LAB 报告生成交互与存储规划

配套文档：《EEG系统报告模板方案.md》（模板上传、版本绑定、历史报告用旧模板）。

## 1. 设计结论

1. **报告记录是分析完成的产物**：分析任务成功后，服务端自动把结果快照写入 `report_snapshots`，并绑定当时生效的模板版本（无生效模板则为 `NULL`，走内置排版）。这一次性确定“历史报告用旧模板”。
2. **PDF 与图表按权限集合缓存**：首次点击「生成报告」（打开预览页）、下载或取图表时，按“快照 + 绑定模板 + 当前权限集合 + 渲染器版本”一次渲染 PDF 与当前可见图表并写入服务端缓存；同权限重复预览/下载/取图直接命中缓存返回，权限变化或缓存失效时自动重新生成（详见 5.1）。
3. **点击生成 → 新标签页打开「报告预览页」**：页面顶部为工具栏（报告信息、模板名、下载 PDF、下载全部图表 ZIP），主区为 PDF 预览，侧栏/顶部为**可下载的图表清单**。报告列表每行同样提供「预览」「图表」「下载 PDF」；数据列表对应记录行提供「预览报告」「下载报告」。
4. **报告图表可单独下载（PNG + SVG）**：报告生成时由服务端按当前权限裁剪后的数据渲染 7 类图表（原始数据波形、电极定位、重参考后代表通道波形、滤波前后波形与功率谱对比、匹配事件数柱状图、基线校正后跨 Bin 平均波形、ICA 图拆为头皮分布/平均活动/功率谱三张，另含既有 PSD 曲线与 ERP 波形），每张图同时产出 **PNG（内嵌 PDF 与默认下载）与 SVG（矢量，单独下载与 ZIP）**；预览页与报告列表均可下载，支持单张与整包 ZIP。**已定口径**：跨 Bin 平均波形默认 Bin 宽 50 ms、仅分析通道逐 Bin 求均值；ICA 拆三张；滤波对比图需同时具备 `processing.filter` 与 `analysis.psd`。
5. **持久化数据在服务端 SQLite 与 `data/` 目录**；PDF 与图表 PNG/SVG 在服务端有可重建缓存（`data/report_cache/`），预览在浏览器新标签页内展示，下载时保存到本机下载目录；PNG、SVG、CSV、JSON 只落到浏览器下载目录。

## 2. 用户在哪里点击生成报告

### 2.1 正常操作路径

```
脑电数据/数据预处理页（选择记录）→ 配置参数 →「运行分析」
   → 后台任务轮询 → 分析完成
   → 结果区刷新，工具栏出现「生成报告」主按钮
   → 点击 → 同步打开新标签页：报告预览页（#/reports/{job_id}/preview）
        ├─ 顶部工具栏：报告名 · 记录名 · 模板名（#id） · 完成时间 · [下载 PDF] [下载全部图表 ZIP]
        ├─ 主区：PDF 预览（加载中 / 失败重试提示）
        └─ 图表区：图表缩略/名称列表，每张图提供「PNG」「SVG」下载；不可用项显示原因
   → 原页面不跳转；关闭新标签页即可回到结果页
   → 「报告导出」页列表行提供「预览」「图表」「下载 PDF」「删除」
   → 「脑电数据」列表对应记录行提供「预览报告」「下载报告」（预览进入同一预览页）
```

- 结果区工具栏（`processing.html` `.result-toolbar`）在现有「下载分析结果 JSON」「下载频带功率 CSV」左侧新增主按钮「生成报告」，右侧显示该报告绑定的模板名（如「报告模板：标准版（#12）」或「报告模板：内置排版」）。
- 点击「生成报告」**不弹窗、不直接下载**，而是**同步**执行 `window.open('#/reports/' + jobId + '/preview', '_blank')`（同源 SPA 路由；保留 `location.pathname` 前缀），在新标签页打开报告预览页；必须保持在点击事件栈内同步调用，否则会被浏览器拦截；返回 `null` 时在按钮旁提示“请允许本站弹出窗口”，并保留报告列表作为备用入口。
- 预览页由三部分组成：① 顶部工具栏（报告信息、模板名、「下载 PDF」「下载全部图表 ZIP」）；② PDF 预览区（`fetch('/api/reports/{job_id}/pdf?inline=1', {credentials:'same-origin'})` → 校验状态与 `application/pdf` → blob → `iframe`；失败时显示状态码对应的中文提示与「重试」，不把错误内容塞进 iframe）；③ 图表区（`GET /api/reports/{job_id}/charts` 返回当前权限可见的图表清单，逐项显示名称与「PNG」「SVG」下载按钮；无可用图表时显示说明）。
- 首次打开预览页时先 `GET /api/me` 完成权限初始化再渲染工具栏与图表动作（见 2.5），随后请求 PDF 与图表清单；PDF 与图表共用一次服务端渲染（同缓存键，服务端渲染锁保证只生成一次）；加载期间显示“正在生成报告…”；之后同权限再点直接命中缓存，几乎即时显示。
- 同一次分析可反复预览/下载，不新增报告记录；点击后不做“生成前确认”。
- 预览页的未登录、非本人报告、移动端限制与权限时序见 2.5。

### 2.2 入口汇总

| 入口 | 位置 | 行为 | 权限标记 |
|---|---|---|---|
| 主入口 | 数据预处理页 → 分析结果区工具栏「生成报告」 | 对本次刚完成的分析，新标签页打开报告预览页（PDF 预览 + 图表下载） | `report.download` |
| 预览页内 | 报告预览页顶部工具栏与图表区 | 「下载 PDF」「下载全部图表 ZIP」（含 PNG+SVG）；图表区逐张「PNG」「SVG」下载 | `report.download`（图表受各自权限裁剪） |
| 数据列表入口 | 脑电数据页 → 已生成报告的记录行操作列「预览报告」「下载报告」 | 针对该记录的**最新一份报告**：预览新标签页打开预览页，下载触发保存；有多份报告时可点击“共 N 份”跳到报告导出页筛选 | 列表字段需 `report.read`；预览/下载需 `report.download` |
| 报告列表入口 | 报告导出页 → 列表行「预览」「图表」「下载 PDF」「删除」 | 分别打开预览页、展开图表下载（单张 PNG/SVG / ZIP）、直接下载 PDF、删除该报告（仅所有者，见 5.2） | `report.read` 看列表；`report.download` 用预览/下载/删除 |
| 辅助入口 | 报告导出页顶部 | 显示「当前生效模板：XXX；切换只影响之后新生成的报告」 | `report.read` |

**数据列表如何知道哪些记录有报告**（避免前端多一次全量拉取）：`GET /api/files` 为每条记录附带 `report_count` 与 `latest_report_job_id`（仅当账号具备 `report.read` 时返回，否则 `0` / `null`）。数据列表行在 `report_count > 0` 时显示「预览报告」「下载报告」；无 `report.download` 时这两个入口隐藏（沿用 `data-permission` 机制），记录行本身仍正常显示。后端实现：一次 `SELECT file_id, COUNT(*) report_count FROM report_snapshots WHERE owner=? GROUP BY file_id`，再取各 `file_id` 最新一条（`ORDER BY finished_at DESC, rowid DESC LIMIT 1`；`rowid` 作同毫秒并列决胜，避免 UUID 随机序导致“最新一份”不稳定），或子查询取最大 `finished_at` 对应 `job_id`；不引入新表，建议在 v8 迁移补 `CREATE INDEX report_snapshots_owner_file ON report_snapshots(owner, file_id, finished_at)`。

需要补充的前端状态：当前 `app.js` 只把 `state.result` 存在 `lastAnalysis`，没有保存 `job_id`。轮询返回对象含 `job_id`，需在 `analysisByFile[fileId]` 中补存 `jobId`（及完成时间），结果区按钮才能定位到对应报告记录。页面刷新后内存态丢失，结果区为空——此时从「脑电数据」列表或「报告导出」页预览/下载，行为不受影响。

### 2.3 “生成报告”与“报告记录”的关系（避免误解）

- 分析成功时已创建报告记录（快照 + 绑定模板 + 写入 `report_snapshots`），所以「报告导出」页与「脑电数据」列表在用户点按钮之前就能看到这条记录。
- 点击「生成报告」做的是“在预览页按绑定模板渲染 PDF 并展示图表下载”，是报告交付动作；保存 PDF 用预览页「下载 PDF」或浏览器阅读器打印/下载，保存图表用预览页或报告列表的图表下载。这样即使管理员在分析完成后、点击前切换了模板，该报告仍使用分析完成时绑定的版本，符合“已生成用旧模板、新生成用当前模板”。
- 图表与 PDF 同一次生成、同一缓存键、同一权限裁剪：预览页看到的图与下载到的 PNG 字节一致，也与 PDF 内嵌图一致（唯一例外：某张 PNG 超过 5 MB 单文件上限时不写缓存、PDF 内嵌改用临时生成，该格式不出现在下载清单中，见 5.1）。
- 若用户对同一文件重新运行分析，会产生新的 `job_id` 与新报告记录，绑定**新运行完成时**的生效模板；旧记录保留。数据列表行默认指向最新一份，查看更早的报告到报告导出页。

### 2.4 在线预览技术方案（新标签页 + 预览页）

| 项 | 方案 |
|---|---|
| 预览页 | 新建 SPA 路由 `#/reports/{job_id}/preview`（新标签页整页打开，不嵌在业务页内）：顶部工具栏 + PDF 预览区（`<iframe>`）+ 图表下载区。路由需在 `router.js` 增加匹配，页面片段 `pages/report_preview.html`；页面初始化与权限时序见 2.5 |
| 预览页工具栏 | 元数据由 `GET /api/reports/{job_id}` 返回（`name/file_id/finished_at/derived_version/template_id/template_name`，`report.read` + 归属校验；`template_id IS NULL` 时 `template_name` 固定为「内置排版」）；展示报告名、记录名、模板名（含 `#id` 或「内置排版」）、完成时间；按钮「下载 PDF」（`GET /api/reports/{job_id}/pdf`，`attachment`）、「下载全部图表 ZIP」（`GET /api/reports/{job_id}/charts.zip`，含 PNG+SVG 与 `manifest.txt`）、「返回报告列表」；无 `report.download` 时隐藏下载按钮（服务器仍会 403） |
| PDF 加载 | 预览页内 `fetch('/api/reports/{job_id}/pdf?inline=1', { credentials: 'same-origin' })` → 检查 HTTP 状态与 `application/pdf` → `URL.createObjectURL(blob)` → `iframe.src = objUrl`；失败时在预览区显示中文错误（403 权限不足 / 404 报告不存在 / 500 渲染失败 / 503 渲染环境不可用）与「重试」；页面卸载或重试前 `revokeObjectURL` |
| PDF 接口 | 复用 `GET /api/reports/{job_id}/pdf`：`?inline=1` 返回 `Content-Disposition: inline`；不带参数为 `attachment`；文件名按 4.2 命名规则（默认 `{记录名}-脑电分析报告-{YYYYMMDD-HHmm}.pdf`，清洗后不可用时回退 `脑电分析报告-{file_id}-{job_id}.pdf`，响应头同时给 ASCII `filename` 与 RFC 5987 `filename*`）；`Content-Type: application/pdf`、`X-Content-Type-Options: nosniff`、`Cache-Control: private, no-store`、`X-Report-Cache: hit|miss`。权限 `report.download`，路由不变 |
| 图表接口 | `GET /api/reports/{job_id}/charts`（清单：`id/name/group/variant/variant_label/formats/available/reason_code/reason/width/height/permission/filename`，只含当前权限可见项）；`GET /api/reports/{job_id}/charts/{chart_id}?format=png\|svg`（默认 `png`；`png` 返回 `image/png`，`svg` 返回 `image/svg+xml`；`attachment`，`filename*` 用 RFC 5987；不新增路由，`chart_id` 走注册表白名单）；`GET /api/reports/{job_id}/charts.zip`（当前可见且可用图表的 PNG 与 SVG 打包 + `manifest.txt`）。均登记到 `permissions.py` 的 `report.download` 资源，否则 `check_routes` 启动校验失败 |
| 鉴权 | 预览页与接口均为同源请求，依赖现有 `eeg_session` HttpOnly Cookie（`samesite=strict`）；不把 token 放 URL |
| 错误与降级 | 预览页内可读接口状态（不再依赖新标签页直连 PDF 的错误正文）；图表区加载失败显示“图表清单加载失败，重试”，不影响 PDF 预览；浏览器无法内嵌 PDF 时（iframe 空白）保留「下载 PDF」按钮兜底 |
| 打开方式 | 结果区、数据列表、报告列表的「预览」均同步 `window.open('#/reports/' + jobId + '/preview', '_blank')`；拦截时提示允许弹窗；打开后设置 `win.opener = null` |
| 安全 | 预览页 iframe 仅加载本站 `blob:` URL（由服务端 PDF 生成）；不使用第三方 PDF 库；新标签页与主页面同源，无跨域/ opener 泄漏；图表下载文件名与 ZIP 条目名清洗、转义，设置 UTF-8 标志位（见 4.2） |

### 2.5 预览页的权限时序、未登录与移动端

预览页是新标签页里的独立 SPA 路由，不能假设主页面内存里的 `accountInfo` 可直接使用，必须按下列时序初始化：

1. **先取账号与权限**：进入路由后先 `GET /api/me`，拿到 `permissions` 与 `effective_plan`，初始化全局权限状态；**在此之前不渲染任何下载/预览按钮**（先显示骨架/“正在加载…”），避免出现“无权限按钮短暂可见”。`/api/me` 只提供账号与权限，**不含报告/模板信息**：工具栏所需的报告名、记录名、绑定模板名（`#id` 或「内置排版」）与完成时间改由 `GET /api/reports/{job_id}` 获取（权限 `report.read` + 归属校验，与 PDF、图表清单并行发出；元数据请求失败只隐藏工具栏文字，不影响 PDF 预览区）。
2. **再按权限渲染与请求**：确认具备 `report.download` 后才发起 PDF 与图表清单请求，并渲染「下载 PDF」「ZIP」及逐图「PNG」「SVG」；图表清单本身已由服务端按权限过滤，前端只渲染服务端返回的项，不自行拼 id。若缺少 `report.download`，页面进入只读状态：显示“当前版本不包含报告下载权限”与「返回报告列表」，不发起渲染请求。
3. **未登录 / 会话失效**：`/api/me` 返回 401 时显示“请先登录”与返回登录入口，不循环重试、不请求 PDF；登录后回到报告列表。
4. **非本人报告 / 已删除**：PDF 或图表清单返回 404 时显示统一文案“报告不存在或无权访问”，不提供重试按钮；403（权限不足）显示“当前版本权限不足”与「返回报告列表」；500 显示“报告渲染失败，请联系管理员”与「重试」；503 显示服务端给出的渲染环境不可用说明。页面不渲染堆栈或原始 JSON。
5. **动态渲染的权限一致性**：预览页与报告列表动态插入的操作按钮沿用现有 `data-permission` 机制（插入后调用统一的权限应用函数）；图表区的「PNG」「SVG」「ZIP」按钮在无 `report.download` 时不生成。后端独立校验，不依赖前端隐藏。
6. **移动端与内嵌限制**：iOS Safari 对 iframe 内 PDF 支持有限（常见只显示首页或空白），Android 部分内置浏览器不支持内嵌 PDF，且移动端对 ZIP 下载支持不一致。因此预览页在窄屏下保证：PDF 区保留「下载 PDF」按钮兜底；图表区以单图 PNG/SVG 下载为主，ZIP 按钮可弱化或隐藏但不报错；页面不做横向溢出布局。
7. **刷新与重入**：预览页刷新时重新走步骤 1–2；新标签页直接关闭不影响服务端缓存；同一报告在多个标签页打开时同缓存键共享一次渲染。

## 3. 什么状态下可以生成报告

### 3.1 前端状态矩阵

| 状态 | 判定依据 | 按钮/入口表现 | 能否生成 |
|---|---|---|---|
| 未选择记录 | `selected` 为空 | 按钮禁用或隐藏 | 否 |
| 已选记录但从未分析 | 内存无完成态、服务端无快照 | 按钮禁用，提示“请先运行分析” | 否 |
| 分析排队 / 运行中 | `status` 为 `queued` / `running` | 按钮禁用，提示“分析完成后可生成报告”；显示进度 | 否 |
| 分析失败 | `status = failed`，无快照写入 | 显示失败原因；不提供报告按钮 | 否（可下载部分 JSON，需 `analysis.export`） |
| 分析完成 | 快照已写入，`job` 状态 complete | 「生成报告」可用，点击在新标签页打开报告预览页（PDF + 图表下载）；报告导出页与数据列表对应行出现入口（可预览/下载） | **是** |
| 分析完成后修改了参数但未重跑 | 参数表单与上次运行不一致 | 仍按上次完成结果生成；在按钮附近提示“当前结果对应上次运行” | 是 |
| 无 `report.download` 权限 | 权限集合不含该码 | 按钮/预览/下载入口隐藏（沿用现有 `data-permission` 机制） | 否（`report.read` 仍可看报告列表，行内无预览/下载按钮） |
| 账号停用 / 到期 / 会话失效 | 服务端鉴权失败 | 按现有机制提示并退回登录；已打开的 PDF 标签页是请求时快照，不会自动关闭 | 否 |
| 模板记录或模板文件异常（缓存未命中） | 绑定模板不存在/文件缺失 | 预览页 PDF 区显示“报告渲染失败，请联系管理员 / 重试”；图表区若已生成仍可下载（同一缓存条目，模板失败时不写缓存，因此实际均不可用，显示重试提示）；缓存命中时仍可预览 | 否（直到管理员修复） |
| 浏览器拦截弹出窗口 | `window.open` 返回 `null` | 按钮旁提示“请允许本站弹出窗口”；改用报告导出页/数据列表的链接入口 | 可重试 |
| 浏览器禁用内置 PDF 阅读器 / iframe 无法显示 PDF | 预览区空白或触发下载 | 预览页保留「下载 PDF」按钮兜底；图表下载不受影响 | 可下载 |
| 某张图表数据不足 / 不可用 | 无电极坐标、无匹配事件、ICA 无地形图、历史快照缺 `chart_data`、分析时版本无该功能权限、原始记录已删除等 | 预览页与报告列表图表清单中该图显示不可用与具体原因（`reason`），其余图表正常；不生成空白占位图 | 该图不可下载 |
| 报告已删除 | `report_snapshots` 无该 `job_id` 或不属于当前用户 | 数据列表/报告列表不再出现该行；已打开的预览页或接口返回 404「报告不存在或无权访问」；其缓存条目随删除一并清理（见 5.2） | 否 |
| 改造前的历史报告 | `template_id IS NULL` | 走内置 `report_pdf.py` 排版，正常预览/下载；基于现有字段的图表可用，依赖 `chart_data` 的图标注原因“改造前的历史报告缺少图表数据，需重新运行分析” | 是（部分图不可用） |

### 3.2 服务端校验顺序（PDF / 图表清单 / 单图 / ZIP 共用）

1. 登录态有效：用户存在且 `status = active`、账号在有效期（现有 `current_user` / `account_state`）。
2. 权限：当前生效版本包含 `report.download`（`report.read` 控制列表可见性）。图表清单只列当前权限可见项；单图请求某图所需权限不在当前权限集合时返回 403；删除报告见 5.2。
3. 归属：`report_snapshots` 中存在 `job_id` 且 `owner = 当前用户`；否则 404（不暴露他人报告是否存在）。管理员同样只能访问自己的报告数据；已删除报告走同一 404 分支。
4. 模板：`template_id IS NULL` → 内置排版；非空 → 模板行和文件必须存在且可读，否则 500（缓存命中时无需模板文件）。
5. 权限裁剪：`_visible_result(result, 当前权限)` 后再渲染；无权限区块整段隐藏，对应图表不生成、不进清单。
6. 图表可用性：按 4.3 逐图判定（权限、数据、`chart_data` 是否具备、原始文件是否存在）；不可用项进清单时带 `available:false`、`reason_code` 与中文 `reason`，单图下载返回 **409**（`detail` 带 `reason_code` 与 `reason`）。
7. 参数校验：单图 `format` 仅接受 `png` / `svg`（缺省 `png`），其它值 400；`chart_id` 必须命中图表注册表，`variant` 必须命中该图表当前可用的内部键列表（`c0/c1…`，见 4.3），否则 404；所需权限不在当前权限集合 403；禁止把参数拼接进文件路径；PDF 的 `inline` 仅识别 `1`。
8. 缓存与渲染：命中且 PDF 与图表文件（PNG 与 SVG）完整性校验通过直接返回；未命中渲染并写缓存；渲染环境缺失（字体 / LibreOffice）且未命中缓存时，PDF、图表清单、单图、ZIP 四个接口**统一返回 503** 与可读说明（图表清单不返回“半份清单”）；其它异常返回 500 并保留日志；不产生新的报告记录。

### 3.3 状态边界说明

- **分析失败没有报告**：失败时只保存了部分结果供页面查看和 `analysis.export` 导出 JSON，不会生成可下载的 PDF 报告（与现状一致）。
- **报告一经生成不随权限升级补齐**：快照在分析完成时已按当时权限裁剪；之后升级版本预览/下载旧报告，内容仍为当时裁剪后的结果；要获得完整内容需在当前版本下重新运行分析（沿用现有语义）。
- **`chart_data` 缺失要与“历史报告”区分原因**：分析时版本不含某功能权限，则对应绘图数据从头未写入快照，之后升级版本该图仍不可用——清单中 `reason_code: "not_captured_at_analysis"`，文案“分析时当前版本未包含该功能，图表数据未保存；请在包含此功能的版本下重新分析”；图表功能上线前的历史快照为 `legacy_snapshot`，文案“改造前的历史报告缺少图表数据，需重新运行分析”。两者均不追溯修改旧快照。
- **权限降级立即生效**：预览、下载与图表下载使用同一套按当前权限裁剪与缓存键，历史报告也会少掉对应区块与图表。
- **图表与 PDF 同步**：图表清单来自同一缓存条目，权限变化后 PDF 缺的图、图表清单也同步没有。
- **分析任务状态只在内存**：`_analysis_jobs` 重启即失；报告记录在数据库，重启后报告导出页照常可用，但结果区需重新分析才能出现「生成报告」按钮。
- **记录/报告删除与缓存清理的完整规则见 5.2**。

## 4. 报告包含哪些图表，分别在哪里下载

### 4.1 报告 PDF 内的内容（按预览/下载时的权限裁剪）

| 内容 | 是否进 PDF | 生成方式 | 数据来源 | 所需权限 |
|---|---|---|---|---|
| 记录与处理参数、处理版本、完成时间、SHA-256 | 是（文字/表格） | 后端排版 | 快照 `source_metadata` / `preprocessing` / `provenance` | 下载即含 |
| 原始数据波形图 | 是 | 后端 Matplotlib 绘制（读取原始记录） | 原始文件（`files.path`，只读） | `processing.read` |
| 电极定位图 | 是 | 后端绘制 | 快照 `source_metadata.channel_positions` / `montage` | `recording.read` |
| 重参考后的代表通道波形图 | 是 | 后端绘制 | 快照 `chart_data.waveform.cleaned` | `processing.reference` |
| 滤波前后波形与功率谱对比图 | 是 | 后端绘制 | `chart_data.waveform.raw/filtered`、`spectrum`、`chart_data.raw_psd` | `processing.filter` + `analysis.psd` |
| 匹配事件数柱状图 | 是 | 后端绘制 | 快照 `event_related.groups[].accepted_epochs / rejected_epochs`、`rejected_by_reason` | `analysis.erp` |
| 基线校正后的跨 Bin 平均波形图 | 是 | 后端绘制 | 快照 `event_related.time_seconds` + `groups[].channels` | `analysis.erp` |
| ICA 图（成分头皮分布 / 成分平均活动 / 成分功率谱） | 是 | 后端绘制 | 快照 `chart_data.ica_components` | `processing.ica` |
| 原始数据质量评分与分项 | 是（表格） | 后端排版 | 快照 `quality` | `quality.read` |
| 事件分段参数与各条件试次保留/拒绝数 | 是（表格） | 后端排版 | 快照 `event_related.groups` | `analysis.erp` |
| **功率谱密度（PSD）曲线**（Welch，≤40 Hz，分析通道） | 是（图） | 后端 Matplotlib 重绘 PNG 嵌入 | 快照 `spectrum` | `analysis.psd` |
| **ERP 平均波形图**（每个事件条件一张，每页最多 2 张，分析通道） | 是（图） | 后端 Matplotlib 重绘 PNG 嵌入 | 快照 `event_related.groups[].channels[channel]` | `analysis.erp` |
| 各通道频带功率表（每页 25 个通道） | 是（表格） | 后端排版 | 快照 `channel_bandpower` | `analysis.bandpower` |
| 质量评分雷达图、地形图 | 否（无此图） | — | — | — |

说明：报告中的图表统一由服务端依据快照数据（原始波形读原始文件）绘制，不截取浏览器 canvas。**与结果页图表的差异要明确告知**：结果页的原始波形、ERP、PSD、ICA 图是浏览器端 canvas 绘制，用于交互查看与可选导出，配色、布局、坐标轴刻度与报告图不保证一致；报告图（PNG/SVG）由服务端 Matplotlib 重绘，数据同源、口径以 4.3 为准，不得把两者当作字节或样式一致的同一产物。每张报告图同时产出 **PNG（约 150 DPI，嵌入 PDF/DOCX）与 SVG（矢量，仅用于单独下载与 ZIP，不嵌入 PDF/DOCX）**；两者来自同一次绘制，PDF 嵌入图与下载 PNG 字节一致（单张 PNG 超 5 MB 不写缓存时除外，见 5.1）。每张图都带底部上下文图注与元数据（见 4.3）。

### 4.2 单独下载入口与文件命名

在「数据预处理 → 分析结果」各图表卡片右上角提供「下载 PNG」按钮（前端 `canvas.toBlob` 导出，不经过服务器；**本轮已定只做 PNG，不做 SVG**）：

| 图表/数据 | 页面位置 | 下载形式 | 文件名 | 所需权限 |
|---|---|---|---|---|
| PSD 曲线 | 频谱摘要卡片 `specCanvas` | PNG | `PSD-{file_id}-{channel}.png` | `analysis.psd` + `analysis.export` |
| ERP 波形（当前选定事件与通道） | ERP 卡片 `erpCanvas` | PNG | `ERP-{file_id}-{event}-{channel}.png` | `analysis.erp` + `analysis.export` |
| 原始脑电波形 | 原始波形卡片 `rawEegCanvas` | PNG | `Raw-{file_id}.png` | `processing.read` + `analysis.export` |
| ICA 成分头皮分布 / 平均活动 / 功率谱 | ICA 详情 `icaDetailMap` / `icaDetailActivity` / `icaDetailPSD` | PNG | `ICA-{file_id}-{component}-{map\|activity\|psd}.png` | `processing.ica` + `analysis.export` |
| 频带功率明细 | 频带功率表格 | CSV（已有） | `eeg-bandpower-{file_id}.csv` | `analysis.bandpower` + `analysis.export` |
| 全部可见分析结果 | 结果工具栏 | JSON（已有） | `eeg-analysis-{file_id}.json`；失败时 `-partial` | `analysis.export` |
| 报告 PDF | 结果区工具栏 / 数据列表行 / 报告导出页 / 预览页 | 新标签页预览（`inline`）或 PDF 下载（`attachment`） | `{记录名}-脑电分析报告-{YYYYMMDD-HHmm}.pdf`（回退见下方命名规则） | `report.download` |
| 报告图表 PNG | 预览页图表区 / 报告导出页行内「图表」 | 单图下载（默认格式） | `{记录名}-{图表名}[ -{条件或通道}]-{YYYYMMDD}.png` | `report.download` + 该图所需权限（如 `analysis.erp`） |
| 报告图表 SVG | 预览页图表区 / 报告导出页行内「图表」 | 单图下载（`?format=svg`） | 同上，扩展名 `.svg` | 同上 |
| 报告图表整包 | 预览页顶部 / 报告导出页行内「图表」 | ZIP（当前可见且可用的图表 PNG+SVG + `manifest.txt`） | `{记录名}-报告图表-{YYYYMMDD}.zip` | 同上 |

**文件命名规则（PNG/SVG/PDF/ZIP 统一适用）**

- 展示名优先用可读形式：`{安全化记录名}-{类型名}-{日期或日期时间}.{ext}`。`记录名` 为快照中的 `name`（记录名），由前端/服务端统一清洗：去除控制字符与 `\ / : * ? " < > |`，折叠空白，截断到 60 字符；清洗后为空则用 `脑电分析报告` / `报告图表` 等固定词。
- 图表名取注册表中的中文名；同一报告同一图有多份（如 `erp_waveform` 按事件条件）时在图表名后追加 `-{条件名或通道}`，条件名同样清洗并截断；ZIP 内条目同名时追加 `-2`、`-3` 序号，确保唯一。
- 响应头 `Content-Disposition` 同时给出 ASCII 回退 `filename="EEG-report-{job_id 前 8 位}.{ext}"` 与 RFC 5987 `filename*=UTF-8''{percent-encoded 可读名}`；`job_id/file_id` 只取安全字符，避免头注入；长度不超过 150 字节（不含扩展名按 UTF-8 计算，超长截断并保留 hash 后缀）。
- 前端 `<a download>` 使用同一可读名；ZIP 条目需设置 UTF-8 文件名标志（Python `zipfile` 对非 ASCII 名自动置位，测试验证）。
- 服务端路径始终用 `cache_key` / `chart_id` / `job_id` 等内部标识，**不把展示文件名用于磁盘路径**；`chart_id` 必须先在注册表白名单命中。

**结果页「下载 PNG」（已定，仅 PNG）**：结果页 6 个 canvas 各加「下载 PNG」——`rawEegCanvas`（原始波形）、`specCanvas`（PSD）、`erpCanvas`（ERP）、`icaDetailMap` / `icaDetailActivity` / `icaDetailPSD`（ICA 三图）。实现为前端 `canvas.toBlob('image/png')` 导出并 `<a download>` 保存，**不经过服务器、不写 `report_audit`、不进入报告缓存**；文件名按 4.2 规则；按钮按 `data-permission` 控制（该图所需权限 + `analysis.export`），无权限隐藏、后端无需新增接口；当前无分析结果或对应 canvas 为空（如未拟合 ICA）时按钮禁用。**仅 PNG，不提供结果页 SVG**（SVG 只来自报告服务端渲染）；结果页导出图与报告图数据同源，但配色、尺寸、坐标轴不保证一致，界面不宣称二者为同一文件。

### 4.3 报告图表清单与生成口径

**统一规则**

- **双格式输出**：图表 id 为英文蛇形，下载清单、缓存文件、PDF 嵌入按 id 对应。所有图均由服务端 `report_charts.py` 用 Matplotlib 从当前权限裁剪后的快照数据绘制（`raw_waveform` 另读原始文件），**每次绘制同时产出**：
  - `PNG`（约 150 DPI）——用于 PDF 嵌入、DOCX 模板槽位与默认下载；PDF 内嵌图与下载 PNG 字节一致；
  - `SVG`（矢量）——仅用于单独下载与 ZIP；SVG 统一设置 `svg.fonttype = 'path'`（文字转路径，避免在缺少中文字体的机器上打开时文字错乱/缺字），因此 SVG 内文字不可选中搜索；SVG 不嵌入 PDF/DOCX。
  - 两者写入缓存目录，文件名分别为 `<chart_id>.png`、`<chart_id>.svg`；渲染以同一 Figure 分别 `savefig`，图形参数完全一致。
  - **多份图与 variant 内部键**：同一报告内同一图有多份（如 `erp_waveform` 按事件条件各一张）时，以内部键 `variant` 区分：按条件在清单中的顺序取 `c0`、`c1`…（**不是条件名**），缓存文件名为 `<chart_id>__c0.png` / `<chart_id>__c0.svg`（单份图为 `<chart_id>.png` / `.svg`）。内部键与用户数据无关，避免路径/重名/编码问题；条件名只用于显示（`variant_label`）与下载文件名。单图接口只接受该图表当前 manifest 中列出的 `variant` 键，缺省 `c0`，其余 404。
  - **单格式超限**：某格式产出后超过单文件上限（5 MB）时不写缓存、不进入 `formats`，该格式单图返回 409（`reason_code:"format_too_large"`）；PNG 超限时 PDF 内嵌改用临时生成（不缓存），报告 ZIP 则不含 PNG；另一格式不受影响。
- **每张图带上下文**（PNG 与 SVG 一致，避免脱离预览页后无法判断来源）：底部固定图注区写入记录名（清洗后）、`job_id` 前 8 位、通道与分析时窗、该图关键参数（滤波/重参考/ICA/基线/Bin 宽等）、报告完成时间（快照 `finished_at`，YYYY-MM-DD HH:MM，服务器本地时区；**不写渲染时刻**，保证同一缓存键删除重建后字节与 sha256 不变）、模板与渲染器版本；PNG 另写入 `tEXt` 元数据（`Software=EEG LAB`、`Description`、`job_id`），SVG 写入 `<title>` 与 `<desc>`。图内除记录名、通道名等受控字段外不渲染任意用户输入。
- **可下载格式清单**：`GET .../charts` 每项返回 `formats: ["png", "svg"]`、`width`、`height`（PNG 像素与 SVG 逻辑尺寸）；单图接口 `?format=png|svg` 缺省 `png`；ZIP 包含当前可见且可用图表的 PNG 与 SVG 两种文件及 `manifest.txt`。
- **每张图绑定所需权限码**：权限不足时不生成、不下发清单项、直接请求返回 403；数据不足以成图时清单返回 `available:false`、`reason_code` 与中文 `reason`，不生成占位图。原因码约定：

| `reason_code` | 触发条件 | 中文 `reason` |
|---|---|---|
| `permission_missing` | 当前版本无该图所需权限（正常情况下该图不进清单，单图直连返回 403；仅在清单中显式说明时使用） | 当前版本未包含此功能 |
| `legacy_snapshot` | 改造前的历史快照，无 `chart_data` | 改造前的历史报告缺少图表数据，需重新运行分析 |
| `not_captured_at_analysis` | 有 `chart_data` 字段但缺少该图所需块（分析当时版本无对应权限） | 分析时当前版本未包含该功能，图表数据未保存；请在包含此功能的版本下重新分析 |
| `file_missing` | 原始记录已删除或原始文件不可读（仅 `raw_waveform`） | 原始记录已删除或不可用 |
| `no_electrode_coordinates` | 记录无任何电极坐标 | 该记录没有电极坐标，无法绘制定位图 |
| `no_events` | 无匹配事件 | 当前参数下没有匹配事件，无法绘制事件相关图 |
| `ica_maps_unavailable` | ICA 无地形图数据 | 本次 ICA 未生成头皮分布数据 |
| `chart_data_insufficient` | 快照存在字段但为空/不足 | 绘图数据不足 |

- 历史快照（图表功能上线前生成，无 `chart_data`）：基于现有字段可出的图（原始波形、电极定位、事件柱状图、PSD、ERP）照常可用；依赖 `chart_data` 的图（重参考波形、滤波对比、ICA 图）标记 `legacy_snapshot`。
- **口径已锁定（不再作为待确认）**：跨 Bin 平均波形 = Bin 宽 50 ms、仅分析通道（`selected_channel`）逐 Bin 求均值，不做跨通道平均；ICA 图固定拆为头皮分布 / 平均活动 / 功率谱三张，逐试次热图不纳入；滤波对比图必须同时具备 `processing.filter` 与 `analysis.psd`，缺一不可，不降级为单栏图；所有图表同时提供 PNG 与 SVG。上述常量集中在 `report_charts.py` 的配置区，本期不开放管理界面修改。

| 图 id | 名称 | 分组 | 数据来源 | 所需权限 | 绘制口径 |
|---|---|---|---|---|---|
| `raw_waveform` | 原始数据波形图 | 原始与预处理 | 原始文件（`load_recording`，只读） | `processing.read` | 时间窗 `t0 = max(0, 首个事件 − 1s)`（无事件则 0），长 10 s；最多 8 个通道纵向堆叠（优先 `selected_channel` 与前序通道）（**已定口径**，不再调整）；下采样 ≤ 1500 点/通道；图注注明“原始数据未经滤波，仅作记录查看”；原始文件缺失时 `available:false`、`reason_code: file_missing` |
| `electrode_map` | 电极定位图 | 原始与预处理 | `source_metadata.channel_positions`、`montage` | `recording.read` | 2D 头皮俯视轮廓 + 电极点与通道名（有坐标者）；未定位通道以图注说明数量；无任何坐标时 `available:false` |
| `reref_waveform` | 重参考后的代表通道波形图 | 原始与预处理 | `chart_data.waveform.cleaned` | `processing.reference` | 通道 = 分析通道 `selected_channel`（可附 1 个对照通道），与 `raw_waveform` 同时间窗；图注写明重参考方式（`preprocessing.reference` / `reference_channels`） |
| `filter_comparison` | 滤波前后波形与功率谱对比图 | 原始与预处理 | `chart_data.waveform.raw / filtered`、`chart_data.raw_psd`、快照 `spectrum` | `processing.filter` **且** `analysis.psd`（缺一不可，不降级出单栏） | 上下两栏同时成立才生成；上栏：原始片段 vs 滤波+重参考后片段（同一通道/时间窗）叠加；下栏：原始 PSD vs 滤波后 PSD（≤40 Hz）；图注标注滤波参数（`preprocessing` 中的高通/低通/陷波/阶数/相位） |
| `event_counts` | 匹配事件数柱状图 | 事件与 ERP | `event_related.groups`（`accepted_epochs` / `rejected_epochs`）、`rejected_by_reason` | `analysis.erp` | 每个事件标签一组柱（保留 / 拒绝）；图注标注拒绝原因计数（boundary / peak_to_peak）与拒绝阈值；无匹配事件时 `available:false` 并给出 `status` 文案 |
| `erp_binned` | 基线校正后的跨 Bin 平均波形图 | 事件与 ERP | `event_related.time_seconds`、`groups[].channels[selected_channel]` | `analysis.erp` | 对每个事件条件，把时间轴按 **Bin 宽 50 ms** 等分，每个 Bin 内采样点取均值（基线窗口已在校正时归零）；横轴为 Bin 中心时间（ms），纵轴 µV，各条件折线叠加；**仅分析通道、不做跨通道平均**；图注标注基线窗口、通道与 Bin 宽 |
| `ica_topomap` | ICA 成分头皮分布 | ICA | `chart_data.ica_components[].weights / topomap_position`、`event_related.ica` 摘要 | `processing.ica` | 各成分 topo 网格（最多 8 个成分），标注成分序号、方差占比与是否被排除；`maps_available=false` 时 `available:false`、`reason_code: ica_maps_unavailable` |
| `ica_activity` | ICA 成分平均活动 | ICA | `chart_data.ica_components[].activity_mean / activity_times_seconds` | `processing.ica` | 各成分试次平均活动波形（网格排列），图注标注方法、拟合高通、成分数 |
| `ica_psd` | ICA 成分功率谱 | ICA | `chart_data.ica_components[].psd` | `processing.ica` | 各成分活动功率谱（≤40 Hz，分网格） |
| `psd_curve` | 功率谱密度曲线（既有） | 频谱 | 快照 `spectrum` | `analysis.psd` | 与 4.1 中 PDF 的 PSD 曲线为同一张图 |
| `erp_waveform` | ERP 平均波形（既有） | 事件与 ERP | `event_related.groups[].channels` | `analysis.erp` | 与 4.1 中 PDF 的 ERP 图为同一张图（每个条件一张，下载清单按条件拆分文件名） |

> 说明：`ica_topomap` / `ica_activity` / `ica_psd` 三张同属“ICA 图”分组，但为三个独立图 id、三份下载文件，分别在缓存中存为 `<id>.png` 与 `<id>.svg`；`erp_waveform` 每个事件条件各产出一组文件，manifest 中以 `chart_id` + `variant` 区分：`variant` 为按条件顺序生成的内部键 `c0/c1/…`（与条件名解耦，条件名只用于显示 `variant_label` 与下载文件名），单图接口通过 `?variant=` 指定（缺省 `c0`）；`chart_id` 按注册表校验、`variant` 按该图当前 manifest 的键列表校验，不可命中均返回 404。

**快照需补充的绘图数据（`_save_report_snapshot` 写入 `chart_data`，受 `_visible_result` 语义约束）**

```jsonc
"chart_data": {
  "window": { "start_seconds": 0.0, "seconds": 10.0, "times_seconds": [/* ≤1500 点 */] },
  "waveform": {
    "channels": ["Cz", "Pz"],                 // 分析通道 + 至多 1 个对照通道
    "raw":      { "Cz": [/* 原始下采样序列 */] },
    "filtered": { "Cz": [/* 滤波+重参考后，ICA 前 */] },
    "cleaned":  { "Cz": [/* 最终预处理后（含 ICA） */] }
  },
  "raw_psd": { "channel": "Cz", "frequencies_hz": [/* ≤64 点，对数取点 */], "psd": [/* 同长 */] },
  "ica_components": [                         // 最多 8 个成分（优先非排除成分）
    { "index": 0, "excluded": false, "variance_percent": 12.3,
      "weights": [ { "channel": "Cz", "value": 0.12, "topomap_position": [x, y] } ],
      "activity_times_seconds": [/* ≤80 点 */], "activity_mean": [/* 同长 */],
      "psd": { "frequencies_hz": [/* ≤64 点 */], "power": [/* 同长 */] } }
  ]
}
```

- 体积控制目标：`chart_data` 单份 ≤ 200 KB；波形序列 ≤ 1500 点/通道，ICA ≤ 8 个成分、每成分 2D 位置权重 + 均值活动 + 降采样 PSD 各 ≤ 80 点（原 `components` 中逐试次 80 点热图矩阵不保存）。按 1,000 份报告估算，快照新增约 200 MB，SQLite 与备份体积会同步增大（见 5.2 保留策略）。
- 生成时机：`_compute_analysis` 已有 `processed`（最终预处理后数组，含滤波、重参考、ICA 后）与 `raw`，在保存快照前截取上述片段，随快照一次写入；`chart_data` 与快照其余字段同样受**分析时**权限控制（无对应权限则不写入相应块，清单返回 `not_captured_at_analysis`）。
- 历史快照兼容：读取时 `chart_data` 缺失 → 仅产出不依赖它的图（`legacy_snapshot`）；不追溯修改旧快照。

**下载接口（均登记到 `permissions.py` 的 `report.download` 资源）**

| 方法与路径 | 返回 | 说明 |
|---|---|---|
| `GET /api/reports/{job_id}` | JSON `{job_id, file_id, name, finished_at, derived_version, template_id, template_name}` | 报告元数据（预览页工具栏与报告列表行使用）；权限 `report.read` + 归属校验（否则 404）；`template_id IS NULL` 时 `template_name` 固定为「内置排版」；不触发渲染、不读 `result` 正文 |
| `GET /api/reports/{job_id}/charts` | JSON `{job_id, renderer_version, cache_hit, charts:[{id,name,group,variant?,variant_label?,formats:[...],available,reason_code?,reason?,width,height,filename,permission}]}` | 只列当前权限可见项；`available:false` 的项带 `reason_code` 与中文 `reason`；`formats` 为该图实际可下载的格式子集（默认 `["png","svg"]`，单格式超限时缺该格式）；首次访问未命中缓存时先触发一次报告渲染（与 PDF 同流程、同一缓存键） |
| `GET /api/reports/{job_id}/charts/{chart_id}?format=png\|svg&variant=...` | `image/png` 或 `image/svg+xml`，`Content-Disposition: attachment` + ASCII `filename` 与 RFC 5987 `filename*` | 单图下载（缺省 `format=png`、`variant=c0`）；`format` 非 `png/svg` 返回 400；`chart_id` 按注册表、`variant` 按该图当前 manifest 键列表校验，未知返回 404；无权限 403；`available:false` 或该格式超限未缓存统一返回 **409**（`detail` 带 `reason_code` 与 `reason`）；归属校验同 3.2；未命中自动渲染；SVG 响应带 `X-Content-Type-Options: nosniff` |
| `GET /api/reports/{job_id}/charts.zip` | `application/zip` | 打包当前可见且可用图表的全部可下载文件（默认 PNG 与 SVG）+ `manifest.txt`（报告信息、模板名与 id、渲染器版本、权限摘要、图清单含各文件大小与 sha256）；条目名按 4.2 规则，UTF-8 文件名标志；无可用图时返回 404 |
| `GET /api/reports/{job_id}/pdf?inline=1` | `application/pdf` | 维持 2.4；PDF 内嵌 PNG 与单图下载 PNG 同源同文件 |

> UI 成本提示：报告列表行内「图表」首次展开与预览页一样会触发整条渲染（图表 + PDF，LibreOffice 1–3 秒），按钮需显示“正在生成图表…”加载态；同一权限下再次展开直接命中缓存。不另设“只读清单”接口。

## 5. 保存在哪里

| 内容 | 位置 | 形式 | 说明 |
|---|---|---|---|
| 报告记录（快照） | 服务端 `systems/data/eeg.sqlite3` → `report_snapshots` 表 | 每行：`job_id / owner / file_id / name / derived_version / finished_at / result(JSON) / template_id` | 分析成功即写入；`result` 为裁剪并瘦身后的 JSON（不含逐试次、ICA 逐试次波形矩阵、重复频谱）；新增 `chart_data` 为绘图所需的降采样片段与精简 ICA 数据（≤200 KB） |
| 报告绑定关系 | 同一张表 `template_id` 列 | 整数或 `NULL` | 生成时绑定，之后不变；`NULL` = 改造前历史报告/无模板时的内置排版 |
| 报告模板文件 | 服务端 `systems/data/report_templates/<id>.<ext>` | 原始上传文件（建议 `.docx`） | 每次上传新 id，永不覆盖；被引用不可删 |
| 模板元数据 | SQLite `report_templates` 表 | 名称、格式、路径、SHA-256、大小、上传人、时间、是否生效 | 管理员后台维护 |
| 报告 PDF 与图表缓存 | 服务端 `systems/data/report_cache/<cache_key>.pdf`、`systems/data/report_cache/<cache_key>/<chart_id>.png\|.svg`（多份图为 `<chart_id>__<variant>.png\|.svg`，`variant` 为内部键 `c0/c1…`）+ SQLite `report_pdf_cache` 索引表（含 `charts_manifest`） | PDF + PNG + SVG | 首次预览/下载时一次生成；PDF 内嵌 PNG 与单独下载 PNG 为同一文件；SVG 仅用于下载与 ZIP；命中直接返回；可随时删除重建，**不纳入备份** |
| 图表清单缓存 | `report_pdf_cache.charts_manifest`（JSON） | JSON | 每项记录 id / `variant`（内部键）/ `variant_label` / 分组 / 名称 / 文件名 / `files: {png: {relative_path, size_bytes, sha256, width, height}, svg: {relative_path, size_bytes, sha256}}` / `formats` / `available` / `reason_code` / `reason` / `permission`，用于完整性校验、清单接口与 ZIP 打包 |
| 报告审计 | SQLite `report_audit` 表（v8 新建） | 下载 / 取图 / 删除事件 | 见 5.2、5.3；随 SQLite 一起备份，仅管理员可查 |
| 预览时的 PDF 与图表 | 用户浏览器新标签页（blob 内存 / 浏览器临时缓存） | PDF / PNG / SVG | 服务端不另存预览副本；关闭标签页即释放；保存时下载到本机下载目录 |
| 结果页图表 PNG（前端 canvas） | 仅用户浏览器下载目录 | PNG | 结果页交互图表（若提供「下载 PNG」）由前端 canvas 导出，服务端无副本 |
| 报告图表下载 PNG / SVG / ZIP | 仅用户浏览器下载目录 | PNG / SVG / ZIP | 来自服务端图表缓存，逐张或打包下载 |
| CSV / JSON | 仅用户浏览器下载目录 | CSV / JSON | 现有逻辑不变 |
| 渲染临时产物（LibreOffice 转换文件、独立 profile 目录、Matplotlib 缓冲） | 服务端系统临时目录（独立子目录，每次请求一个） | 临时 | 请求结束（含失败、超时）在 `finally` 中清理；启动时清理遗留目录；不长期保存 |
| 备份 | `systems/data/backups/`（现有 SQLite 备份）+ 需新增 `report_templates/` 目录备份 | — | **关键**：只备份 sqlite 会导致历史报告无法按旧模板渲染，备份脚本必须同时打包模板目录；`report_cache/` 无须备份 |

补充：

- `systems/data/` 已被 `.gitignore` 忽略，快照、模板与备份都不进 Git。
- 报告列表（`GET /api/reports`）只读数据库元数据，不返回 `result` 正文；结果正文仅在预览/下载时由服务端读取、裁剪并渲染。列表分页与筛选见 5.2。
- 用户清理浏览器下载目录不影响服务端历史报告；删除报告或记录会影响服务端记录，规则见 5.2。
- 备份恢复一致性：只恢复 SQLite 而不恢复 `report_templates/`（或反之）会导致“有模板记录无文件”，恢复脚本需成套校验并在恢复后做一次一致性检查；`report_cache` 无需恢复，首次访问自动重建。

### 5.1 重复下载策略：按权限集合缓存 PDF 与图表（已定采用 C）

**结论**：首次预览、下载或下载图表时按“快照 + 绑定模板 + 当前权限集合 + 渲染器版本”渲染 PDF 与全部可见图表并写入服务端缓存；同一权限下重复预览/下载/图表下载直接命中缓存返回，不重新生成；权限变化、渲染器升级或缓存失效时自动重建。报告记录仍以 `report_snapshots` 为唯一依据，PDF、图表清单与单图下载共用同一缓存条目。

#### 1. 缓存键

```
cache_key = sha256(job_id + "\0" + template_part + "\0" + grants_csv + "\0" + renderer_version)
```

| 组成 | 取值 | 说明 |
|---|---|---|
| `job_id` | 报告快照 id | 保证不跨报告复用 |
| `template_part` | 绑定模板 id（如 `12`）；`template_id IS NULL` 用 `builtin` | 模板不可变，id 即版本；决定 PDF 排版 |
| `grants_csv` | 当前生效权限码按字典序排序、英文逗号连接 | 来源与 `_visible_result` 使用同一份 `request.state.account["permissions"]`；同时决定哪些图表可见 |
| `renderer_version` | 常量 `REPORT_RENDERER_VERSION`（初值 `"1"`） | 修改 `report_pdf.py`、`report_charts.py`、模板渲染/字体回退逻辑或 LibreOffice 主版本时 +1 |

缓存键完全由输入决定，不包含用户 id、时间；图注与 PNG 元数据中的时间取快照 `finished_at`（报告完成时间）而非渲染时刻，因此**同一缓存键删除重建后的 PDF 与图表字节、`sha256` 均不变**。图表内容与模板无关，但随模板入键可保证同一报告在任一模板下的图表清单一致且实现最简（不同模板会各缓一份图表，模板切换不频繁，可接受）。

#### 2. 存储与索引（纳入 v8 迁移）

- 文件：`systems/data/report_cache/<cache_key>.pdf`；图表 `systems/data/report_cache/<cache_key>/<chart_id>.png`
- 索引表 `report_pdf_cache`（与 `report_templates`、`report_snapshots.template_id` 同属 v8 迁移）：

```sql
CREATE TABLE report_pdf_cache (
    cache_key        TEXT PRIMARY KEY,
    job_id           TEXT NOT NULL,
    template_id      INTEGER,                -- NULL 表示内置排版
    grants_hash      TEXT NOT NULL,          -- grants_csv 的 sha256
    renderer_version TEXT NOT NULL,
    relative_path    TEXT NOT NULL,          -- 相对 data/，如 report_cache/<key>.pdf
    size_bytes       INTEGER NOT NULL,
    sha256           TEXT NOT NULL,
    charts_manifest  TEXT,                   -- JSON: [{id,variant,group,name,filename,files:{png:{relative_path,size_bytes,sha256,width,height},svg:{relative_path,size_bytes,sha256}},available,reason_code,reason,permission}]
    created_at       REAL NOT NULL,
    last_access_at   REAL NOT NULL
);
CREATE INDEX report_pdf_cache_lru ON report_pdf_cache(last_access_at);
CREATE INDEX report_pdf_cache_job ON report_pdf_cache(job_id);

-- 报告审计表：下载 / 取图 / 删除留痕（见 5.2、5.3）
CREATE TABLE report_audit (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id     TEXT NOT NULL,
    owner      INTEGER NOT NULL,
    actor      INTEGER NOT NULL,
    action     TEXT NOT NULL CHECK (action IN ('delete','download_pdf','download_zip','download_chart')),
    format     TEXT NOT NULL DEFAULT '',   -- download_chart 时为 png/svg
    detail     TEXT NOT NULL DEFAULT '',   -- JSON：chart_id/variant 或删除时的记录名等
    created_at REAL NOT NULL
);
CREATE INDEX report_audit_job ON report_audit(job_id, created_at);
```

> **DDL 单一来源**：本节是 v8 迁移中 `report_pdf_cache`、`report_audit` 定义的唯一位置；《EEG系统报告模板方案.md》§3 只定义 `report_templates` 与 `report_snapshots` 变更，不再重复缓存表定义。

#### 3. 容量与淘汰参数

| 参数 | 默认值 | 说明 |
|---|---|---|
| 缓存目录 | `systems/data/report_cache/` | 固定位于 `data/` 下，**不提供环境变量外置覆盖**：`report_pdf_cache.relative_path` 与 `charts_manifest` 中的相对路径一律相对 `data/` 解析，避免“索引一个根、文件另一个根” |
| **总容量上限** | **512 MB** | 环境变量 `EEG_REPORT_CACHE_MAX_MB` 可调；按单份 PDF + 全部图表 PNG/SVG 约 300 KB–1.2 MB 估算（SVG 路径文字通常 50–300 KB/张），可容纳约 400–1,700 份缓存；占用统计含每个 `<cache_key>/` 图表目录中全部 PNG 与 SVG |
| **条目 TTL** | **30 天未访问** | 环境变量 `EEG_REPORT_CACHE_TTL_DAYS` 可调；按 `last_access_at` 计算，非创建时间 |
| 单文件上限 | PDF 20 MB；单张 PNG 5 MB；单张 SVG 5 MB | 超过上限的 PDF 不写入缓存但仍正常返回给用户；某张图表超限时不写缓存：该格式在清单中 `formats` 不含该格式、单图请求该格式返回 409（说明“文件过大，未生成下载缓存”），另一格式不受影响；若 PNG 超限则 PDF 内嵌改用临时生成不缓存 |
| 淘汰顺序 | LRU（最早未访问先删） | 按 `last_access_at ASC` 删除直到总占用 ≤ 上限；删除条目时一并删除其 PDF、图表目录与索引行；当前请求刚生成/命中的条目保留 |
| 清理时机 | 启动时 + 每次写入缓存前（懒清理） | 先删过期条目与无索引的孤儿文件/孤儿目录，再执行容量淘汰；不引入后台定时任务 |
| 访问时间更新 | 命中时更新 `last_access_at` | 为减少 SQLite 写，可节流为“1 小时内至多更新一次” |
| 缓存归属 | 可重建产物 | 不纳入备份；备份仍为 SQLite + `report_templates/` |

#### 4. 重建机制（何时重新生成、怎么生成）

| 触发条件 | 判定 | 动作 |
|---|---|---|
| 首次预览/下载/取图表 / 无索引记录 | 查询无该 `cache_key` | 生成 PDF + 全部可见图表（每图 PNG 与 SVG）+ manifest，写索引 |
| 索引有记录但文件丢失 | PDF 不存在，或 manifest 中任一 `available:true` 图表的 PNG / SVG 文件缺失（仅在超限降级时允许清单声明的格式子集） | 删条目（PDF + 图表目录 + 索引行），整条重建 |
| 缓存文件损坏 | PDF 大小或 sha256 与索引不一致，或内容不以 `%PDF-` 开头/`%%EOF` 结尾；或任一图表 PNG / SVG 大小、sha256 与 manifest 不符；或 SVG 不是合法 XML 且根元素非 `<svg` | 删文件与索引，整条重建 |
| TTL 过期 / 被 LRU 淘汰 | 懒清理已删除 | 生成 |
| 权限集合变化 | 改版、套餐生效/到期、管理员调整版本权限 → `grants_csv` 变化 → 新 key | 生成新变体（PDF 与图表清单按新权限重新裁剪）；旧变体留在磁盘，按 TTL/LRU 自然淘汰，绝不会误用 |
| 渲染器版本升级 | `REPORT_RENDERER_VERSION` 变化 → 新 key | 生成 |
| 权限改回旧集合 | 旧 key 尚在且校验通过 | 直接命中复用（内容相同且符合当前权限） |
| 模板切换 | `job_id` 绑定的模板固定且不可变 | 不会触发重建；历史报告始终用旧模板 |
| 历史快照缺少 `chart_data` | 快照无 `chart_data` 字段 | 仅按 4.3 可用项生成图表；依赖 `chart_data` 的图在 manifest 中记 `available:false`，不阻塞 PDF 与其他图 |

> 说明：命中缓存时即使模板文件或 LibreOffice/字体暂时不可用，仍可返回已缓存的 PDF 与图表；只有未命中且模板或渲染环境不可用时，才按模板/渲染错误返回 500。

**重建流程（同步按需，不做后台预生成）：**

1. 鉴权（登录、账号状态、`report.download`）、确认报告归属本人；取快照与绑定模板；
2. 计算当前权限集合的 `grants_csv` 与 `cache_key`；
3. 查索引：命中且 PDF 与 manifest 中所有图表文件完整性校验通过 → 更新 `last_access_at` → 按请求返回 PDF / 清单 / 单图 / ZIP（响应头 `X-Report-Cache: hit`，浏览器侧仍为 `Cache-Control: private, no-store`）；某个请求只取图表清单时若 PDF 缺失也视为未命中并重建；
4. 未命中 → 获取渲染锁（见 5.3）→ **锁内再查一次缓存**（避免并发重复生成）→ 对 `_visible_result` 裁剪后的结果：先由 `report_charts.render_charts()` 生成全部可见图表的 PNG 与 SVG 与 manifest，再渲染 PDF（内置排版把同一批 PNG 嵌入；DOCX 模板通过图表槽位注入同一批 PNG；SVG 不进入 PDF）→ 完整性校验 → **在写索引的同一事务内复核 `report_snapshots` 仍存在该 `job_id` 且 `template_id` 未变**（删除与渲染并发的兜底，见 5.2）：不存在则丢弃本次产物、不落盘不写索引并返回 404「报告不存在或无权访问」；仍存在则写临时目录 `.tmp-<uuid>/` 后 `os.replace` 原子落位（PDF 与图表目录）→ 同事务 `INSERT OR REPLACE` 写索引并提交 → 执行懒清理 → 返回（`X-Report-Cache: miss`）；
5. 渲染失败或环境不可用：未命中且缺少字体/LibreOffice 时返回 503（可读说明）；其它渲染失败返回 500 并记录日志；**不写索引、不残留临时目录与 soffice 进程，不影响已有有效缓存**；
6. **缓存写入失败不拖垮下载**：PDF/图表已成功生成但磁盘满、权限不足等导致缓存写入或索引写入失败时，降级为直接返回本次生成结果（内存/临时文件流式返回），记录 warning 日志，不写索引；下次访问重新渲染即可；
7. 缓存清理只影响缓存目录与 `report_pdf_cache` 表，不动 `report_snapshots` 与 `report_templates`。

**运维与扩展：**

- 清空缓存：停服删除 `systems/data/report_cache/` 与 `report_pdf_cache` 表记录（或截断表），后续下载自动重建；也可在后台后续增加“缓存条目数/占用/清空”管理页（本期非必须）。
- 渲染执行、并发与 LibreOffice 隔离见 5.3；数据删除、级联与列表规模见 5.2；结构化日志与审计见 5.3。
- 测试最小用例：同权限连续下载两次仅渲染一次（并发两线程同时请求也仅渲染一次）；权限减少后重新生成并按新权限裁剪（PDF 与图表清单同步变化）；删除/篡改缓存 PDF、某张 PNG 或 SVG、删除图表目录或提升渲染器版本后整条重建；容量调小触发 LRU 淘汰且当前请求保留；TTL 过期在下次写入时清理；命中缓存且模板文件缺失时仍可下载；历史快照缺 `chart_data` 时仅部分图表可用且 `reason_code` 正确。
- 图表测试用例（真实输出）：7 类图各自能在样例数据上产出合法 PNG（`%PNG` 魔数、尺寸 > 0）与合法 SVG（XML 可解析、根元素 `<svg`、含图注文本）；缺权限时清单不返回该图、单图接口 403；无电极坐标/无事件/无 ICA 时 `available:false` 且 `reason_code` 正确；`?format=svg` 返回 `image/svg+xml`、非法 format 400、未知 chart_id 404；`charts.zip` 含 PNG+SVG 与 `manifest.txt`、条目名为 UTF-8 且唯一；同一权限下 PDF 内嵌图与单图下载 PNG 字节一致；SVG 不嵌入 PDF。
- **真实渲染与集成测试（不使用替身函数）**：用真实 `render_pdf` 与 DOCX 模板产出 PDF（校验 `%PDF-` 头、页数、中文字体缺字检测）；LibreOffice 超时用例（mock 卡死进程验证超时后被杀、临时目录与 profile 清理）；启动自检在缺字体/缺 soffice 时返回 503 且不阻塞分析功能；缓存目录只读/磁盘满时仍能下载（降级不缓存）。

### 5.2 数据删除、级联与列表规模

**删除报告（新增入口）**

- 入口：报告导出页列表行「删除」（仅当前用户自己的报告可见，二次确认），接口 `DELETE /api/reports/{job_id}`。权限沿用 `report.download` 组（不新增权限码，`permissions.py` 需登记该路由），并要求 `owner = 当前用户`；管理员同样不能删除他人报告。若后续需要“管理员代删/仅部分版本可删”，再引入独立权限码。
- **删除在渲染锁内执行**（与缓存生成/删除共用 `_pdf_lock`，见 5.3），避免与正在进行的渲染交错。顺序：同一事务删除 `report_snapshots` 行并删除 `report_pdf_cache` 中该 `job_id` 的全部索引行 → 锁内删除对应 PDF 文件与图表目录 → 写 `report_audit`（`action='delete'`，`detail` 记 `file_id/name/模板id`；见 5.3）。即使发生绕过锁的渲染，渲染端写索引前的事务复核会丢弃已删除报告的结果（5.1 重建流程第 4 步），懒清理与启动清理再兜底。
- 删除后：数据列表对应记录若仍有其他报告则回落到次新一份，`report_count` 减 1；没有报告时不再显示「预览报告/下载报告」；已打开的预览页刷新后返回 404。删除不可恢复，前端确认框需说明“报告记录与缓存将一并删除，原始脑电数据不受影响”。
- 数据列表的「预览报告/下载报告」始终指向最新一份（按 `finished_at DESC, rowid DESC`，同毫秒以 `rowid` 决胜）；删除最新一份后自动指向剩余最新。

**删除脑电记录（文件）时**

- 快照**默认保留**（历史报告仍可打开、可预览 PDF 与不依赖原始文件的图表）；但 `raw_waveform` 依赖原始文件：文件被删除后，该记录所有报告的缓存条目立即失效并按 `job_id` 清除，重新渲染时 `raw_waveform` 返回 `available:false`、`reason_code: file_missing`，其它图（来自快照）不受影响。
- 提供“同时删除该记录的报告”选项（默认不勾选）；勾选则按上一条逐个删除。
- 若当前系统尚无“删除记录”功能，本条作为实现删除记录时的配套约束写入代码注释与测试。

**账号停用/删除**

- 账号停用（`disabled`）或到期：不影响其报告与缓存数据，恢复后仍可访问；管理员不可见他人报告（现有数据隔离）。
- 账号标记删除（`deleted`）：报告快照与缓存**不级联删除**，由管理员按项目/合规要求单独清理；避免误删科研数据。若后续引入“彻底删除账号”，需同步提供“删除该用户全部报告与缓存”的显式动作。

**缓存孤儿清理与一致性**

- 启动时除按 TTL/容量清理外，增加一致性清理：`report_cache/` 中无索引文件的孤儿文件/目录、`report_pdf_cache` 中索引存在但 `job_id` 已不在 `report_snapshots` 的条目（含其磁盘文件）一并删除。
- 删除报告接口与记录删除流程都按 `job_id` 清缓存，不依赖懒清理；懒清理与启动清理只是兜底。
- 备份恢复后若快照集合回退，索引中多出的 `job_id` 会在启动清理或首次访问 404 时被清除，不影响恢复出的有效报告。

**列表分页与快照增长**

- `GET /api/reports` 增加分页与筛选：`?page=1&page_size=20&file_id=`（默认 20、上限 100），返回 `{items, total, page, page_size}`；按 `finished_at DESC, rowid DESC` 排序（同毫秒以 `rowid` 决胜，保证“最新一份”稳定；使用 `report_snapshots(owner, finished_at)` 与 `(owner, file_id, finished_at)` 索引）；列表项只带元数据（`job_id/file_id/name/finished_at/derived_version/template_id/template_name`），不返回 `result`。前端报告导出页与数据列表“共 N 份”跳转按新响应结构适配。
- **体积与保留策略**：`report_snapshots` 每份新增 `chart_data` ≤ 200 KB；按 1,000 份估算约 200 MB，SQLite 文件与 `backups/` 备份同步增长。本期默认**永久保留、由用户手动删除**；后续可按项目/时间提供保留策略（例如只保留每记录最近 N 份或 N 个月），届时在后台或运维脚本实现，不在本期范围。建议备份前统计 `report_snapshots` 体积并在容量规划中列出。

### 5.3 渲染执行、并发、运行环境与可观测性

**渲染锁与多进程边界**

- 单进程 uvicorn 部署：沿用进程内 `threading.Lock`（`_pdf_lock`）串行化“未命中后的生成”与 `DELETE /api/reports/{job_id}`（删除持同一把锁），并在锁内二次查缓存，保证同键只渲染一次；结果页与报告渲染共用该锁避免同时占用 LibreOffice/Matplotlib 全局字体缓存。
- 若未来改为多 worker / 多实例：进程内锁失效，需启用**跨进程文件锁**（缓存目录下 `report_cache/.render.lock`，Windows 用 `msvcrt.locking`，Linux 用 `fcntl.flock`，带超时）或数据库锁；`os.replace` 原子落位仍保证不出现半截缓存。README 需明确“当前按单进程部署”；分析任务状态本身也只在内存（`_analysis_jobs`），多进程部署需整体评估。
- 渲染并发上限：除互斥锁外，LibreOffice 转换另设信号量（默认 2），避免多份报告排队时同时拉起过多 soffice 进程；等待超过请求超时（默认 120 秒）返回 503。

**LibreOffice 与字体隔离**

- 每次 DOCX→PDF 转换使用独立临时 profile 目录（`-env:UserInstallation=file:///<temp>/lo-profile-<uuid>`），命令参数固定列表、`shell=False`；转换结束（含异常/超时）删除临时 profile 与输出目录。
- 子进程设置超时（`EEG_REPORT_RENDER_TIMEOUT_SEC`，默认 60 秒），超时后结束整个进程树（Windows `taskkill /PID <pid> /T /F` 或等价 API，POSIX `killpg`），防止遗留 soffice 占用文件锁。
- 启动时清理系统临时目录下本应用遗留的 `eeg-report-*` 临时目录。
- 中文字体：沿用 `report_pdf._font()` 的候选列表；SVG 使用文字转路径（`svg.fonttype='path'`）后即便在缺字体的机器打开也不会乱码，但仍要求渲染机装有中文字体以正确成形。

**启动自检与降级**

- 应用启动时执行 `report_environment.check()`：检测中文字体可用、LibreOffice 可执行文件存在（能获取版本）、`data/` 与缓存目录可写。结果写入启动日志（`report_env_ok` 或缺失项清单）并在 `/api/me` 或健康检查中可查（可选）。
- 默认**不阻断启动**（避免仅做数据分析的用户也被牵连），但报告接口在“缓存未命中且环境缺失”时返回 503，`detail` 为可读中文（例如“服务器缺少中文字体，无法生成 PDF 报告，请联系管理员”），预览页显示该文案与「重试」以外的说明；缓存命中时照常返回已缓存文件。
- 环境变量 `EEG_REPORT_STRICT_ENV=1` 时改为启动失败，便于部署期发现问题。

**可观测性（日志与审计）**

- 每次报告渲染与缓存访问输出结构化日志（键值对，便于 grep/聚合）：`event=report_render`、`job_id`、`owner_id`、`template_id`（`null` 为内置）、`renderer_version`、`cache_key` 前 8 位、`cache_hit`（`true/false`）、`render_ms`、`chart_count`、`chart_total_bytes`、`pdf_bytes`、`format`（docx/builtin）、`stage`（`charts`/`template`/`pdf`/`cache_write`/`done`）、`error`（失败时异常摘要，不含敏感数据）。
- 失败（500/503）必须带 `job_id` 与 `stage`，便于定位是模板、图表、LibreOffice 还是缓存写入问题；缓存降级（写缓存失败但仍返回）单独打 warning。
- 管理员操作审计：模板上传、试渲染、设为生效、切回内置、删除均写入现有管理审计日志（操作者、时间、模板 id/名称、前后生效模板 id）。
- 报告侧审计（`report_audit`，v8 建表，字段见 5.1）：`DELETE /api/reports/{job_id}` 记 `delete`；`GET .../pdf` 仅 `attachment`（下载）记 `download_pdf`，`inline=1`（预览页首次打开）**只打结构化日志、不落库**，避免每次打开预览都写库；`charts.zip` 记 `download_zip`；单图 `charts/{chart_id}` 记 `download_chart`（`format` 记 `png/svg`，`detail` 记 `chart_id/variant`）。不写 `admin_audit`（避免与管理员后台操作混杂）；仅管理员可查，不向客户暴露；写入失败只记日志，不阻塞下载（与缓存写失败降级一致）。
- 缓存观测：可在启动日志/健康检查输出缓存条目数、占用字节、命中率计数（进程内累计）；本期不要求管理页。

## 6. 需要补的代码改动点

| 文件 | 改动 |
|---|---|
| `frontend/src/router.js` | 新增路由 `#/reports/{jobId}/preview`（name: `reportPreview`），新标签页整页打开时命中该路由并渲染预览页 |
| `frontend/src/pages/report_preview.html`（新增） | 报告预览页片段：顶部工具栏（报告名 / 记录名 / 模板名（#id 或「内置排版」）/ 完成时间 / 「下载 PDF」「下载全部图表 ZIP」「返回报告列表」）、PDF 预览区（iframe + 加载/错误/重试占位）、图表下载区（分组卡片：图表名称、「PNG」「SVG」按钮、不可用原因）；另含未登录提示、404/403 不可访问提示、无 `report.download` 只读提示三个状态块；窄屏下弱化 ZIP、突出单图下载 |
| `frontend/src/index.html` | 不新增弹窗容器；仅提供结果区按钮旁提示位（弹窗被拦截、当前结果对应上次运行） |
| `frontend/src/pages/processing.html` | 结果工具栏新增「生成报告」主按钮（`data-permission="report.download"`）、模板名提示位、状态提示位；结果页 6 个 canvas 卡片各加「下载 PNG」按钮（`data-permission` 按 4.2 表组合） |
| `frontend/src/app.js` | 结果页 6 个 canvas 的「下载 PNG」：`canvas.toBlob('image/png')` 导出 + 4.2 可读文件名（仅 PNG，不走服务器）；完成态记录 `jobId`；`openReportPreview(jobId)`：点击同步 `window.open('#/reports/' + jobId + '/preview', '_blank')`，返回 `null` 时提示允许弹窗，打开后置 `win.opener = null`；`renderReportPreview(jobId)`：**先 `GET /api/me` 完成权限初始化**，401→请先登录，缺 `report.download`→只读提示且不发渲染请求，随后并行执行 `GET /api/reports/{jobId}`（工具栏元数据）、`fetch('/api/reports/{jobId}/pdf?inline=1')`（校验状态与 `application/pdf` → blob → iframe，卸载/重试时 `revokeObjectURL`）与 `GET /api/reports/{jobId}/charts`，按 `channels` 映射 403/404/500/503 文案；图表区按项渲染「PNG」「SVG」下载（`?format=png|svg`，用 fetch blob 触发保存并解析错误），整包 ZIP 下载同理；报告导出页行内「图表」展开图表清单并提供 PNG/SVG 与「下载全部图表 ZIP」，操作列增加「预览」「图表」「删除」（删除二次确认）；报告导出页列表按分页响应渲染并支持按记录筛选；数据列表 `fileRows` 操作列对 `report_count > 0` 的记录追加「预览报告」「下载报告」（`onclick` 内 `event.stopPropagation()`），删除最新报告后按刷新结果回落 |
| `frontend/src/pages/reports.html` | 表头增加「报告模板」列（含 `#id`；内置显示「内置排版」）；操作列「预览」「图表」「下载 PDF」「删除」；顶部当前生效模板说明；分页控件与按记录筛选 |
| `eeg_analysis/report_charts.py`（新增） | 图表注册表（id、variant 规则、名称、分组、所需权限、尺寸、配置常量：Bin 宽 50 ms、最多 8 通道/8 成分等）与 `render_charts()`：按 `_visible_result` 后的快照 + 原始文件绘制 7 类图及既有 PSD/ERP 图，**每图同时产出 PNG（150 DPI）与 SVG（`svg.fonttype='path'`）**，写入底部上下文图注/PNG tEXt/SVG `<title><desc>`，返回 `{ (chart_id, variant): {png, svg} }` 与 manifest（`available`、`reason_code`、`reason`、`formats`、各文件大小/sha256/尺寸）；权限与数据不足按 4.3 原因码判定；被 `report_pdf.py` 与模板渲染共用（模板只取 PNG） |
| `eeg_analysis/report_environment.py`（新增） | 启动自检（中文字体、LibreOffice 可执行与版本、数据/缓存目录可写，`EEG_REPORT_STRICT_ENV` 控制是否阻断启动）；LibreOffice 独立临时 profile 调用、超时与进程树回收、临时目录清理；跨进程文件锁辅助（供多 worker 时启用） |
| `eeg_analysis/webapp.py` | `GET /api/files` 在具备 `report.read` 时附带 `report_count` 与 `latest_report_job_id`；分析完成响应/任务对象保留 `job_id`；`GET /api/reports` 增加分页与 `file_id` 筛选并返回 `template_name`/`template_id`；`download_report` 接收 `inline` 参数切换 `Content-Disposition`（可读文件名 + ASCII 回退 + RFC 5987，见 4.2），补 `nosniff`，走缓存，未命中且环境缺失返回 503；新增 `GET /api/reports/{job_id}`（元数据，权限 `report.read` + 归属校验）；新增 `GET /api/reports/{job_id}/charts`、`GET /api/reports/{job_id}/charts/{chart_id}?format=png\|svg&variant=`、`GET /api/reports/{job_id}/charts.zip`（均复用报告的鉴权、归属、裁剪、缓存与渲染锁；`variant` 为内部键 `c0/c1…`）；新增 `DELETE /api/reports/{job_id}`（所有者删除，持渲染锁 + 清缓存 + 写 `report_audit`）；渲染写索引前在事务内复核快照仍存在（删除并发兜底）；`inline=1` 不写 `report_audit`；`_compute_analysis` / `_save_report_snapshot` 生成并保存 `chart_data`；结构化日志字段按 5.3 |
| `eeg_analysis/permissions.py` | 将 `GET /api/reports/{job_id}` 登记到 `report.read` 资源；将 `GET /api/reports/{job_id}/charts`、`GET /api/reports/{job_id}/charts/{chart_id}`、`GET /api/reports/{job_id}/charts.zip` 与 `DELETE /api/reports/{job_id}` 登记到 `report.download` 资源，否则 `check_routes` 启动校验失败 |
| `eeg_analysis/report_cache.py`（新增） | 缓存键计算、索引读写、PDF / PNG / SVG 完整性校验（SVG 校验 XML 与根元素）、目录级原子写入（`.tmp-<uuid>/` + `os.replace`）、`charts_manifest` 读写、TTL/LRU 懒清理、按 `job_id` 删除变体、启动一致性清理（孤儿文件与失效索引）、容量统计（含图表目录）、ZIP 打包（UTF-8 条目名、唯一性）、缓存写失败降级日志、写索引事务内复核 `report_snapshots` 仍存在（删除并发兜底）、渲染耗时/命中结构化日志辅助 |
| `eeg_analysis/report_pdf.py` | 导出 `REPORT_RENDERER_VERSION` 常量；接受 `report_charts` 产出的 PNG 嵌入（PSD/ERP 曲线与新增 7 类图），**不嵌入 SVG**；页脚显示模板名（#id）或「内置排版」；保持 `render_pdf` 可在测试中替换以验证裁剪；缓存逻辑不侵入排版代码 |
| `eeg_analysis/server.py` | v8 迁移同时创建 `report_templates`（含 `previewed_ok_at`）、`report_pdf_cache`（含 `charts_manifest` 列）及索引、`report_audit` 及索引、`report_snapshots.template_id`，以及 `report_snapshots(owner, file_id, finished_at)`、`report_snapshots(owner, finished_at)` 索引 |
| `eeg_analysis/report_template.py` | 按模板方案实现的 DOCX 容器校验、Jinja2 AST 白名单、沙箱渲染、LibreOffice 转换、试渲染记录、内置回退与 `warnings`；新增 7 类图表槽位 `{{ chart_raw_waveform }}` 等（只注入 PNG，见模板方案 §5.3、§5.5） |
| `tests/test_fastapi.py` / `tests/browser_admin.py` / `tests/test_report_charts.py`（新增） / `tests/test_report_template.py`（新增） | **状态与入口**：未分析无报告、完成后列表出现、模板切换后旧报告仍用旧模板、按钮权限与下载失败提示；数据列表 `/api/files` 的 `report_count`/`latest_report_job_id` 仅在有 `report.read` 时返回且取最新一份；**缓存**：同权限二次请求仅渲染一次（含并发两线程只渲染一次）、权限变化重建、PDF/PNG/SVG 损坏或版本升级重建、LRU/TTL 清理、缓存写失败仍返回；**预览页**：点击「生成报告」弹出新标签页为 `#/reports/{id}/preview`，先调 `/api/me` 再渲染，未登录显示登录提示，非本人 404 不重试，缺权限只读，PDF iframe 出现，图表区列出可见图并可下载 PNG/SVG 与 ZIP；**图表**：7 类图 PNG 与 SVG 均合法、带上下文图注、权限裁剪、`reason_code` 正确（含 `legacy_snapshot` 与 `not_captured_at_analysis` 区分）、`?format=` 校验、ZIP 含双格式与 UTF-8 条目名、PDF 内嵌图与单图 PNG 字节一致、SVG 不在 PDF 中；**命名**：中文/非法字符记录名清洗、RFC 5987 响应头、ZIP 重名追加序号；**删除**：删除报告后列表/接口 404、缓存按 `job_id` 清除、数据列表回落到次新、删除记录后 `raw_waveform` 变 `file_missing`；**元数据与确定性**：`GET /api/reports/{job_id}` 返回绑定模板名或「内置排版」、非本人 404、无 `report.read` 403；删除缓存后重建的 PDF 与图表 sha256 与重建前相同（图注时间取 `finished_at`）；ERP 多条件 `variant` 为 `c0/c1` 且缓存文件名不依赖条件名；单图 `available:false` 409、非法 `format` 400、无权限 403、未知 `variant` 404、渲染环境缺失时四接口均 503；**删除与渲染并发**：渲染进行中删除该报告后无残留缓存、索引行；**审计**：下载 PDF/ZIP/单图与删除写入 `report_audit`，`inline=1` 只打日志不写表；**分页**：`page/page_size/file_id` 与默认排序；**模板**：见模板方案测试清单；**真实渲染与集成**：真实 `render_pdf` 与 DOCX 模板产出 PDF、中文字体缺字检查、LibreOffice 超时回收与临时目录清理、缺环境 503 且不阻塞分析、结构化日志包含必要字段 |

## 7. 验收标准

1. 未分析、分析运行中、分析失败时，结果区不出现可用的「生成报告」；分析完成后按钮可用：点击后**新标签页打开报告预览页**（`#/reports/{job_id}/preview`），页内 PDF 预览区显示报告，图表区列出可见图表；原页面不跳转、不触发下载。
2. 无 `report.download` 权限的账号看不到生成/预览/下载入口，直接请求 PDF、图表清单、单图、ZIP 接口均返回 403；无 `report.read` 时数据列表不返回报告入口字段、报告导出页不可用。
3. 同一份报告在同一权限下重复预览/下载/取图：第二次命中缓存（不重新渲染），内容一致，不产生新的报告记录；对同一文件重新运行分析产生新记录，并使用新的生效模板。
4. **数据列表**（脑电数据页）：只有存在报告快照的记录行才出现「预览报告」「下载报告」；预览在新标签页打开预览页，下载保存 PDF；点击行内按钮不会误触发整行的选中/事件关联行为；有多份报告时可从报告导出页查看全部。
5. **报告列表**与预览页：报告导出页显示每份报告的模板名（含 `#id`），行内提供「预览」「图表」「下载 PDF」「删除」，历史报告（改造前）标注「内置排版」；「图表」展开后列出当前权限可见图表，可单张「PNG」「SVG」下载或「下载全部图表 ZIP」；预览页工具栏同样提供「下载 PDF」「下载全部图表 ZIP」，图表区逐张「PNG」「SVG」下载；两处下载的是同一缓存文件。
6. **7 类图表均可生成并下载（PNG + SVG）**：原始数据波形图（`processing.read`）、电极定位图（`recording.read`）、重参考后代表通道波形图（`processing.reference`）、滤波前后波形与功率谱对比图（`processing.filter` + `analysis.psd`，缺一不出图）、匹配事件数柱状图（`analysis.erp`）、基线校正后跨 Bin 平均波形图（`analysis.erp`，Bin 宽 50 ms、仅分析通道、不做跨通道平均）、ICA 图拆三张（`processing.ica`：头皮分布 / 平均活动 / 功率谱，逐试次热图不纳入），以及既有 PSD 曲线与 ERP 波形图；文件名符合 4.2 规则（可读名 + 清洗 + UTF-8 响应头），PNG 可正常打开，SVG 为合法 XML 且根元素为 `<svg`；PDF 内嵌图与下载的 PNG 为同一字节，SVG 不出现在 PDF 中。
7. 缺少对应权限时，该图不出现在图表清单中，直接请求返回 403；PDF 中对应章节/图表整段不出现，不出现空标题。
8. 数据不足时图表标为不可用并给出 `reason_code` 与中文 `reason`（如 `no_electrode_coordinates`、`no_events`、`legacy_snapshot`、`not_captured_at_analysis`、`file_missing`），其余图表与 PDF 正常；不生成空白占位图；分析时无权限导致未采集的图与历史快照缺数据的图给出不同原因文案。
9. 历史报告（改造前生成）中：基于现有快照字段的图（原始波形、电极定位、事件柱状图、跨 Bin 波形、PSD、ERP）可生成；依赖 `chart_data` 的图（重参考波形、滤波对比、ICA 图）标注 `legacy_snapshot` 原因“改造前的历史报告缺少图表数据，需重新运行分析”，不报错。
10. **结果页「下载 PNG」**：6 个 canvas（原始波形 `rawEegCanvas`、PSD `specCanvas`、ERP `erpCanvas`、ICA 三图 `icaDetailMap`/`icaDetailActivity`/`icaDetailPSD`）在“该图所需权限 + `analysis.export`”下可导出 PNG，文件名按 4.2 清洗规则、内容与当前页面选择一致；不经过服务器、不写 `report_audit`；无权限时按钮隐藏、canvas 为空时禁用；结果页不提供 SVG。
11. 服务端快照、模板文件、缓存位置如上；删除/迁移数据目录后行为符合备份说明；备份包含模板目录但不含 `report_cache`。
12. 刷新页面后结果区为空时，仍可从数据列表或报告导出页预览/下载历史报告。
13. 缓存机制按 5.1 生效：权限集合变化后首次请求重建并裁剪（PDF 与图表清单同步变化）；缓存 PDF、任一图表 PNG/SVG 被删/损坏、图表目录缺失，或 `REPORT_RENDERER_VERSION` 升级后自动重建；容量 512 MB 触发 LRU 淘汰（含图表目录 PNG+SVG 占用）、30 天未访问触发 TTL 清理，且当前请求产物不被误删；缓存写入失败时仍正常返回本次生成结果。
14. 命中缓存且模板文件/渲染环境临时不可用时仍可预览 PDF 与下载图表；未命中且模板缺失时预览页显示明确错误与「重试」，下载入口在当前页提示失败；未命中且缺字体/LibreOffice 时返回 503 与可读说明。
15. `?inline=1` 返回 `Content-Disposition: inline`，不带参数仍为 `attachment`；两者响应均为 `application/pdf`、`X-Content-Type-Options: nosniff`、`Cache-Control: private, no-store`，并带 `X-Report-Cache: hit|miss`；图表接口 PNG 返回 `image/png`、SVG 返回 `image/svg+xml`、ZIP 返回 `application/zip`，均为 `attachment` 且带 RFC 5987 中文文件名；`format` 非 `png/svg` 返回 400，未知 `chart_id`/`variant` 返回 404，`available:false` 或该格式超限未缓存返回 409（`detail.reason_code` 为原因码或 `format_too_large`），无权限 403；渲染环境缺失时 PDF、图表清单、单图、ZIP 均 503（清单不返回“半份”）；`GET /api/reports/{job_id}` 返回元数据（`template_name` 为绑定模板名或「内置排版」），非本人 404、无 `report.read` 403。
16. 浏览器拦截弹窗时在按钮旁给出提示，不出现“点了没反应”；预览页内浏览器无法内嵌 PDF 时保留「下载 PDF」兜底，不白屏、不影响图表下载。
17. **上下文与一致性**：每张 PNG 与 SVG 底部带有记录名、`job_id` 短码、通道/时窗、关键参数、报告完成时间（`finished_at`，非渲染时刻）、模板与渲染器版本的图注；PNG 含 `tEXt` 元数据、SVG 含 `<title>/<desc>`；结果页 canvas 图与报告图样式差异已在说明中明确，不作为同一文件。
18. **文件名安全**：含中文、引号、斜杠、超长或空白记录名时，生成的文件名被清洗并截断，响应头同时含 ASCII 回退与 RFC 5987 编码，无头注入风险；ZIP 条目名为 UTF-8、重名自动追加序号。
19. **预览页初始化**：新标签页先完成 `/api/me` 再渲染按钮与发起 PDF 请求；未登录显示“请先登录”，非本人/已删除显示“报告不存在或无权访问”（不重试），无 `report.download` 进入只读提示，500/503 显示对应中文与「重试」；窄屏下可正常下载 PDF 与单图。
20. **删除与级联**：报告导出页可删除自己的报告（二次确认），删除后列表行消失、接口与已打开预览页返回 404、按 `job_id` 清除全部缓存变体；数据列表回落到次新报告或移除入口；删除脑电记录后其报告缓存清除、`raw_waveform` 变 `file_missing`、其它图仍可用；启动清理能清除孤儿缓存与失效索引。**并发**：渲染进行中删除该报告，渲染结果不落盘、不写索引，缓存目录无该 `job_id` 残留；**留痕**：删除与 PDF/ZIP/单图下载写入 `report_audit`，`inline=1` 预览只打结构化日志不写表。
21. **列表分页**：`GET /api/reports` 支持 `page/page_size/file_id` 并返回 `total`，默认 20 条、上限 100，排序为 `finished_at DESC, rowid DESC`（同毫秒以 `rowid` 决胜）；报告导出页分页与筛选可用。
22. **运行环境与日志**：启动自检记录字体/LibreOffice/目录可写状态（不阻断启动，`EEG_REPORT_STRICT_ENV=1` 时阻断）；LibreOffice 每次使用独立临时 profile，超时后进程树被回收且无临时目录残留；报告渲染与缓存访问输出含 `job_id`、`cache_hit`、`render_ms`、`stage` 等字段的结构化日志，失败日志带 `job_id` 与失败阶段。
23. **管理员模板闭环**：上传 → 预览（含告警）→ 设为当前 → 切回内置排版 → 删除保护均可用；未预览不得设为生效；白名单外表达式、外部关系、宏、压缩炸弹被拒（细则与验收见模板方案 §8）。
24. **确定性**：删除同一缓存键后重建，PDF 与全部图表文件的 `sha256` 与删除前完全一致（图注与元数据时间取 `finished_at`，不含渲染时刻）；ERP 多条件图 `variant` 内部键为 `c0/c1…`，缓存文件名 `<chart_id>__c0.png`，不依赖条件名。

## 8. 已定口径与仍待确认

### 8.1 本轮已确定（不再列为待确认）

| 事项 | 结论 | 落点 |
|---|---|---|
| 跨 Bin 平均波形口径 | Bin 宽默认 **50 ms**、**仅分析通道**逐 Bin 求均值，不做跨通道平均；常量集中在 `report_charts.py`，本期不开放界面修改 | 4.3 `erp_binned` |
| ICA 图拆分 | 固定拆为 **三张**：成分头皮分布 `ica_topomap`、成分平均活动 `ica_activity`、成分功率谱 `ica_psd`；逐试次热图不纳入 | 4.3 |
| 滤波对比图权限 | 需同时具备 `processing.filter` **且** `analysis.psd`，缺一不出图，不降级为单栏 | 4.3 `filter_comparison` |
| 图表格式 | 每图同时输出 **PNG 与 SVG**：PNG 嵌入 PDF/DOCX 并作默认下载，SVG 仅用于单独下载与 ZIP（`svg.fonttype='path'`），不嵌入 PDF/DOCX | 4.3、5.1 |
| 模板内置回退 | 允许 0 条生效模板 = 使用内置排版；管理员可切回内置；模板设为生效前必须成功试渲染；模板不在 PDF 之外解释 | 模板方案 2.2、2.5、5.5 |
| 模板安全边界 | Jinja2 AST 白名单 + 沙箱渲染 + 容器安全校验 + LibreOffice 独立 profile/超时隔离 | 模板方案 5.5、交互规划 5.3 |
| 预览页元数据来源 | 新增 `GET /api/reports/{job_id}`（`report.read` + 归属校验）；`/api/me` 只提供账号与权限，不含报告/模板信息 | 2.4、2.5、4.3、5.2 |
| 状态码口径 | 未知 `chart_id`/`variant` 404、非法 `format` 400、无权限 403、`available:false` 或格式超限 409；渲染环境缺失时 PDF/清单/单图/ZIP 统一 503（清单不返回“半份”） | 3.2、4.3 |
| 图注时间与确定性 | 图注/PNG 元数据写快照 `finished_at`（报告完成时间），不写渲染时刻；同一缓存键重建后字节与 `sha256` 不变 | 4.3、5.1 |
| ERP 多条件内部键 | `variant` 为内部键 `c0/c1…`，缓存文件名 `<chart_id>__c0.png\|.svg`；条件名仅用于显示与下载文件名 | 4.3、5.1 |
| 留痕口径 | 新增 `report_audit`：PDF/ZIP/单图下载与删除落库；`inline=1` 预览只打结构化日志、不落库 | 5.1、5.2、5.3 |
| 缓存目录与 DDL 单一来源 | 缓存固定 `data/report_cache/`（不提供外置环境变量）；`report_pdf_cache`/`report_audit` 的 DDL 仅在 5.1 定义，模板方案只引用 | 5.1 |
| 删除与渲染并发 | 删除持渲染锁执行；渲染写索引前事务复核快照仍存在，不存在则丢弃产物并返回 404 | 5.1、5.2 |
| 排序决胜 | 数据列表“最新一份”与报告列表排序用 `finished_at DESC, rowid DESC` | 2.2、5.2 |
| 试渲染与模板修复 | 试渲染跑「全权限 + 最小权限」双上下文，均成功才可设生效；模板文件缺失只允许从备份还原同 id 文件，列表 `file_ok` 标红 + 启动自检 | 模板方案 2.4、2.5、5.5 |
| 原始数据波形图范围 | `t0 = max(0, 首个事件 − 1s)`（无事件则 0）、长 10 s、最多 8 通道纵向堆叠（`selected_channel` 优先） | 4.3 `raw_waveform` |
| 结果页图表下载 | 结果页 6 个 canvas 各加「下载 PNG」（前端 `canvas.toBlob`，不走服务器、不写审计），**仅 PNG、不提供 SVG** | 4.2、6、验收 10 |
| 删除报告权限 | 所有者 + `report.download` 即可删除自己的报告；不新增 `report.delete`；管理员不代删他人报告 | 5.2 |
| 模板管理范围 | 模板管理接口仅 `role='admin'` 可访问（不新增角色） | 模板方案 §4、§9 |

### 8.2 原待确认项（已全部关闭）

1. ~~原始数据波形图范围~~ **已定**：`t0 = max(0, 首个事件 − 1s)`（无事件则 0）、长 10 s、最多 8 通道纵向堆叠（见 8.1）。
2. ~~结果页 canvas 图下载~~ **已定**：6 个 canvas 各加「下载 PNG」，仅 PNG、不走服务器、不提供 SVG（见 4.2）。
3. ~~删除报告权限粒度~~ **已定**：所有者 + `report.download`，不新增权限码、管理员不代删（见 5.2）。
4. ~~模板管理范围~~ **已定**：仅 `role='admin'`（见模板方案 §9）。

**结论：本轮待确认项已清零**，两份文档可直接进入实施（v8 迁移、`report_templates.py` / `report_charts.py` / `report_cache.py`、报告链路与后台模板标签页、预览页路由、测试）。后续若出现新口径（例如原始波形改为全通道分页、结果页补 SVG），在本节新增并回写对应章节。

</details>
