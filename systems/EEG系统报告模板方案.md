# EEG LAB 报告模板方案（修订版）

本方案负责模板版本、软件版本授权和渲染。报告接口、数据阶段、缓存和交付以[交互与存储规划](./EEG系统报告生成交互与存储规划.md)为准。以下为开发规格，文末原稿供追溯。

## 1. 模板与报告的关系

- 分析成功只写不可变快照 `report_snapshots`（含 `chart_data`），**不绑定模板、不自动创建报告**。
- 用户在「生成报告」对话框选择快照、模板版本、章节与封面信息；服务端在创建 `reports` 记录的同一事务中复核模板可用性并绑定 `template_id`、`template_hash`（模板资源摘要）、`template_name/version/format` 快照。一次分析可生成多份报告，各自独立 `report_id`。
- 换模板、改封面、调整章节一律**新建一份报告**，原报告保留；「另生成一份」复用同一快照。默认模板只影响之后的选择；历史报告严格按 `reports.template_id + template_hash` 渲染，不因模板停用、换默认或调整授权而静默改版。
- PDF / 图表是可重建产物（缓存，不承诺跨次重建字节相同）；第三期「正式归档」另存不可变 PDF 原件与摘要，见交互规划 5.4。
- 历史兼容：v8 前的旧快照无 `chart_data`，旧接口 `GET /api/reports/{job_id}/pdf` 仍按「当前下载权 + 当前内容权限」走内置排版输出；不回填、不为旧报告补造 `reports` 记录。

## 2. 模板生命周期与授权

### 2.1 版本与状态

状态机：`draft`（上传/校验通过，未试渲染）→ `validated`（双场景试渲染通过）→ `enabled`（启用，可被授权、可设为默认）→ `disabled`（停用：不接受新建，已绑定报告仍按授权访问）→ `deleted`（软删除，仅无引用时允许）。任何"修改"都是新版本：同一 `family_id` 下 `version` 递增，旧行、旧文件路径、版本号、摘要、校验记录一律不可覆盖。

### 2.2 多模板启用与唯一默认

- 第二期起允许任意多个 `enabled` 自定义模板；全局 `is_default = 1` **至多一个**（部分唯一索引），且默认必须为 `enabled`（表级 CHECK）。切换默认在事务内完成（先清旧后置新）。
- 内置中文科研版（`format='builtin'`，`family_id='builtin'`，`version=1`）保留独立版本编号与 Matplotlib 渲染实现，恒为 `enabled`、不可停用/删除，迁移时种子化为初始默认。
- 用户可选模板 = `builtin` ∪ { `enabled` 且 `report_template_plans` 当前授权给用户**生效软件版本** 且 用户具备 `report.custom_template` 的自定义模板 }；若用户的默认模板不可见，则回退 `builtin`。首期所有具备报告权限的用户只能看到 `builtin`。
- 停用默认模板时同事务恢复 `builtin` 为默认；停用不等于撤权（见 2.4）。

### 2.3 模板类型（`category`）

| `category` | 中文名 | 内置预设章节（`sections`） | 内容侧重 |
|---|---|---|---|
| `quality` | 数据质量报告 | basic, quality | 坏导、噪声、数据完整性 |
| `preprocessing` | 预处理报告 | basic, quality, preprocessing, ica | 滤波、重参考、坏导、ICA |
| `resting` | 静息态脑电报告 | basic, psd, bandpower, topomap | PSD、频带功率、脑地形图 |
| `erp` | ERP 分析报告 | basic, erp, preprocessing | 事件、试次数、平均波形 |
| `comprehensive` | 综合分析报告 | basic, quality, preprocessing, ica, erp, psd, bandpower, topomap | 全部授权内容 |
| `custom` | 自定义科研报告 | 由管理员/用户按模板支持范围自选 | 仅 DOCX 自定义模板（第二期） |

内置版通过 `sections` 组合呈现上述类型；`category` 用于列表筛选、统计与对话框默认章节建议，不改变权限裁剪规则。DOCX 模板由管理员在上传时选择类型。

### 2.4 软件版本授权（`report_template_plans`）

- `(template_id, plan_id)` 联合主键，表达"哪个启用模板对哪个软件版本（`software_plans`）开放"。`builtin` 不落映射，对所有具备报告相关权限的版本开放。
- 授权变更用事务整表替换（`PUT /{id}/plans`），提交前返回受影响历史报告数量；使用自定义模板需 `report.custom_template` 与该映射**同时满足**。
- 撤销映射后：该版本用户新建报告不能再选该模板；已绑定该模板的报告预览/下载/取图一律拒绝（403 "当前版本未授权该模板"），用户可对同一快照选内置或其它已授权模板「另生成一份」；列表仍保留最少元数据并按权删除。
- 归档件不受授权撤销影响（按归档规则独立校验）；停用（`disabled`）只阻止新建，不禁用已授权版本的既有报告访问。

### 2.5 删除保护与健康检查

- 仅允许删除「非默认、已停用、无任何 `reports` 引用（软删除报告仍计引用）」的自定义版本；引用保护由 `reports.template_id` 外键 `ON DELETE RESTRICT` + 应用层检查双保险。删除为软删除（`status='deleted'`、`deleted_at`），磁盘文件清理失败可重试，全程写管理审计。
- 模板文件缺失、`sha256` 不符、旧渲染器版本不可用：阻止重绘并返回明确错误，**不回退**到默认或内置（避免历史报告悄悄换版）。
- 健康检查：`GET /api/admin/report-templates` 每项返回 `file_ok` 与 `file_error`。服务启动时全量核对行与磁盘文件并缓存结果，上传/删除/恢复时增量更新；缺失项在后台标红，提示"请从备份还原 `report_templates/<family_id>/<version>.docx`"。**只允许从备份还原同版本文件**，不提供改 DB 指向或覆盖同版本（保持不可变与审计可解释）。
- 备份：成套备份 SQLite 与 `report_templates/`，备份完成后校验「`reports.template_id` 引用集合 / `report_templates` 行 / 磁盘文件」三者一致，缺失则备份判失败并列出 id。

### 2.6 试渲染前置（双场景）

- 只有 `validated` 才能 `enable` / `default`。`POST .../preview` 执行两次试渲染：**完整样例**（全权限上下文，覆盖全部受控区块与全部图表槽位，含中文、超长与边界字符）与**最小权限样例**（仅 `report.read`/`report.preview`，可选区块全部跳过）。两次都成功才写入 `previewed_ok_at`、`preview_renderer_version`、`validation_summary` 并置 `validated`；任一失败返回失败场景、位置与可读原因，不写成功时间。
- 启用/设默认时复核：`previewed_ok_at IS NOT NULL`、`preview_renderer_version == REPORT_RENDERER_VERSION` 且渲染环境（LibreOffice 版本、字体集、模板 `sha256`）与试渲染时一致；否则 409「请先预览确认模板」或要求重新试渲染。
- 试渲染不创建 `reports` 记录、不写 `report_audit`（只写管理审计与 `warnings`）。可选 `?job_id=` 仅允许管理员读取本人获授权快照作附加预览，不替代双场景模拟验收；样例数据固定为 `samples/report_template_preview.json`（与代码同版本维护）。
- 字段兼容：白名单由 `TEMPLATE_SCHEMA_VERSION` 管理，字段只增不改名，废弃字段保留别名至少一个大版本；模板引用不存在字段上传即拒绝；可选区块数据缺失按区块跳过并记 `warnings`，不让整份报告失败。

## 3. 数据模型（v8，模板侧）

```sql
CREATE TABLE report_templates (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    family_id     TEXT    NOT NULL,              -- 系列：内置 'builtin'，自定义 'tpl_<8位hex>'
    version       INTEGER NOT NULL,              -- 系列内递增；修改=新版本
    name          TEXT    NOT NULL,              -- 展示名（新版本可取新名，旧行不可改）
    format        TEXT    NOT NULL CHECK (format IN ('builtin','docx')),  -- 首期内置；第二期 docx；html 预留需新迁移
    category      TEXT    NOT NULL CHECK (category IN ('quality','preprocessing','resting','erp','comprehensive','custom')),
    relative_path TEXT,                          -- 相对 data/，如 report_templates/tpl_ab12cd34/2.docx；builtin 为 NULL
    sha256        TEXT    NOT NULL,              -- 文件摘要；builtin 为内置资源清单摘要
    size_bytes    INTEGER NOT NULL DEFAULT 0,
    status        TEXT    NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','validated','enabled','disabled','deleted')),
    is_default    INTEGER NOT NULL DEFAULT 0,
    note          TEXT    NOT NULL DEFAULT '',
    created_by    INTEGER NOT NULL,
    created_at    REAL    NOT NULL,
    updated_at    REAL    NOT NULL,
    previewed_ok_at           REAL,
    preview_renderer_version  TEXT,
    validation_summary        TEXT NOT NULL DEFAULT '{}',  -- JSON：占位符扫描、双场景结果、warnings
    deleted_at                REAL,
    CHECK (is_default = 0 OR status = 'enabled'),
    CHECK ((format = 'builtin' AND relative_path IS NULL) OR (format = 'docx'  AND relative_path IS NOT NULL)),
    UNIQUE (family_id, version)
);
CREATE UNIQUE INDEX report_template_one_default ON report_templates(is_default) WHERE is_default = 1;
CREATE INDEX report_template_status ON report_templates(status, category);

CREATE TABLE report_template_plans (
    template_id INTEGER NOT NULL REFERENCES report_templates(id) ON DELETE CASCADE,
    plan_id     TEXT    NOT NULL REFERENCES software_plans(id) ON DELETE CASCADE,
    granted_by  INTEGER NOT NULL,
    granted_at  REAL    NOT NULL,
    PRIMARY KEY (template_id, plan_id)
);
CREATE INDEX report_template_plans_plan ON report_template_plans(plan_id);
```

- 内置种子行：`id=1, family_id='builtin', version=1, name='内置科研版', format='builtin', category='comprehensive', status='enabled', is_default=1, sha256=<资源清单摘要>`；其 `sha256` 在 `REPORT_RENDERER_VERSION` 变更时随迁移/启动校验同步，作为内置渲染器的身份摘要写入 `reports.template_hash`。
- 同属 v8 迁移的 `reports`、`report_pdf_cache`、`report_audit`、`report_archives` 由交互规划 5.1 定义，本文不重复；迁移顺序：模板表 → 内置种子 → 报告/缓存/审计表 → 权限登记（默认关闭）。
- 旧快照只补可空列（`chart_data`、`schema_version`），不生成 `reports` 行；旧接口继续服务。
- 迁移在 `BEGIN IMMEDIATE` 内完成，失败整体回滚；重复启动幂等；迁移前备份整库并统计旧快照数，迁移后抽查旧接口输出。
- 磁盘目录 `systems/data/report_templates/` 随 `data/` 被 `.gitignore` 忽略，纳入备份范围（含 `report_archives/`，见交互规划 5.4）。

## 4. 管理接口与页面

仅 `role='admin'` 可访问 `/api/admin/report-templates*`；写接口统一校验同源（`Origin`，缺失退回 `Referer`，须与 `Host` 同源，否则 403）与 CSRF；所有动作写现有管理审计（操作者、时间、模板 id/名称、前后状态、目标值）。

| 方法与相对路径（前缀 `/api/admin/report-templates`） | 功能 | 要点 |
|---|---|---|
| `GET /` | 列表 | 每项：id、family_id、version、name、category、format、status、is_default、授权的 plan_id 列表、引用报告数、`file_ok`/`file_error`、`previewed_ok_at`、`validation_summary` 摘要；顶层 `default_template`（id 或 `builtin`）、`active_count` |
| `POST /` | 上传新草稿（multipart：`file`、`name`、`category`） | 仅 `.docx`（≤ 5 MB）；校验（5.5）通过后 201，返回 id、family_id/version、占位符扫描结果（字段/区块/槽位/告警）或拒绝原因（400/413/415/422） |
| `POST /{id}/preview` | 双场景试渲染 | 返回两份 PDF（inline）与 `warnings`/失败上下文（JSON 或响应头）；成功写 `previewed_ok_at` 并置 `validated`；不写业务表 |
| `PUT /{id}/plans` | 替换授权版本 | body `{plan_ids:[...]}`；事务内整表替换；响应含受影响历史报告数；写审计 |
| `POST /{id}/enable`、`POST /{id}/disable` | 启用 / 停用 | enable 需 `validated` 且渲染器/环境/摘要未变，否则 409；disable 默认模板时同事务恢复 `builtin` 默认；对 `builtin` 返回 409 |
| `POST /{id}/default` | 设为默认（含切换） | 仅 `enabled`；事务（清旧默认 + 置新）；返回当前默认 |
| `GET /{id}/download`、`DELETE /{id}` | 下载源文件、受限删除 | download 强制 `attachment` + `nosniff`；delete 不满足条件（默认/启用/有引用）返回 409 并给出引用数；软删除 |

报告侧接口（`/api/reports*`、`reports.template_id` 的使用）以交互规划第 3 节为准；旧 `GET /api/reports` 与 `GET /api/reports/{job_id}/pdf` 保持兼容。

## 5. 渲染管线

### 5.1 渲染器选择与版式

```
render_report(report, snapshot, visible, tpl):
    if tpl.format == 'builtin':
        png   = report_charts.render_png(visible, snapshot.chart_data)   # 内部持绘图锁
        pdf   = report_pdf.render_builtin(report, visible, png)          # 无锁入口，绘制段内部持锁
    else:
        verify tpl.sha256 与 renderer_version / 渲染环境
        png   = report_charts.render_png(...)                            # 同一批 PNG
        pdf   = report_template.render_docx(tpl, context, png)           # docxtpl + LibreOffice
```

- 先按交互规划 3.4 与 `reports.sections_json` 取「分析时已保存数据 ∩ 生成时选中章节 ∩ 当前有效权限」交集，再构造白名单对象；模板只能拿到被裁剪后的字段。
- 固定版式由服务端保证：封面（标题、报告编号 `report_no`、报告类型、生成时间、模板名与版本、科研声明「仅供科研与工程分析，不用于临床诊断」、模拟数据标识）、页脚（报告编号、页码、模板名 `（#id，v版本）` 或「内置科研版 v1.0」）。模板只控制白名单内容，不能移除声明与页码。
- 封面字段 `cover.*` 一律纯文本：不解析 HTML/Markdown/公式，剔除控制字符（`notes` 保留换行），按交互规划 2.4 的长度上限校验；不写入原文件名、路径、真实姓名。

### 5.2 模板格式

- 首期仅交付内置版（Matplotlib），第二期起支持管理员上传 DOCX（`docxtpl` 填充 + LibreOffice 无头转 PDF）；HTML/Playwright 不在本期范围（`format` CHECK 不含 html，扩展需新迁移）。
- 图表槽位只注入 **PNG**（docxtpl `InlineImage` 不支持 SVG）；SVG 仅由交互规划 4.2 的下载接口提供，不进入 PDF/DOCX。
- 依赖：`docxtpl`（含 python-docx）、`pypdf`（PDF 字体嵌入校验）、LibreOffice、中文字体；启动自检缺失项时，未命中缓存的渲染返回 503，缓存命中仍可返回已缓存文件。

### 5.3 模板可填内容（白名单）

占位符统一英文蛇形，界面给中文说明；点路径仅允许下表列出的层级：

- **封面与报告信息**（`cover.*`，来自 `reports.cover_json`，全部纯文本）：`cover.title`、`cover.report_no`、`cover.generated_at`、`cover.report_type`、`cover.template_name`、`cover.template_version`、`cover.project_name`、`cover.experiment_name`、`cover.institution`、`cover.subject_code`、`cover.age`、`cover.sex`、`cover.group`、`cover.device`、`cover.recorded_at`、`cover.paradigm`、`cover.eyes_state`、`cover.event_types`、`cover.analyst`、`cover.notes`
- **关联标识**：`report.report_id`、`report.job_id`、`report.file_id`、`report.generated_at`；快照字段 `snapshot.finished_at`、`snapshot.derived_version`
- **记录与采集**（受控区块 `basic`，`recording.read`）：`basic.sampling_rate_hz`、`basic.duration_seconds`、`basic.channel_count`、`basic.channels`、`basic.units`、`basic.layout`、`basic.interpolated_channels`、`basic.checksum_sha256`、`basic.simulated`
- **预处理参数**（受控区块 `preprocessing_params`，`processing.read`）：`preproc.filter_low_hz` / `filter_high_hz` / `filter_notch_hz` / `filter_order` / `filter_phase`、`preproc.reference`、`preproc.reference_channels`、`preproc.bad_channels`、`preproc.ica_used`、`preproc.ica_method`、`preproc.ica_fit_highpass_hz`、`preproc.excluded_components`
- **质量评估**（受控区块 `quality`，`quality.read`）：`quality.score`、`quality.coverage_percent`、`quality.rows`（循环：名称 `name`、得分 `score`、原因 `reason`）、`quality.interpretation`
- **事件与 ERP**（受控区块 `erp`，`analysis.erp`）：`erp.offset_seconds`、`erp.epoch_tmin` / `epoch_tmax`、`erp.baseline_tmin` / `baseline_tmax`、`erp.reject_peak_to_peak`、`erp.groups`（循环：条件名 `label`、保留数 `accepted_epochs`、拒绝数 `rejected_epochs`）；峰值表区块 `erp_peak_table`（第二期，`erp.peak_rows` 循环：条件、通道、峰型、峰值、潜伏期）
- **频带功率**（受控区块 `bandpower`，`analysis.bandpower`）：`bandpower.rows`（循环：通道、各频带功率、单位）、`bandpower.bands`（频带名与边界）
- **章节/区块布尔**（服务端按「选中章节 ∩ 当前权限 ∩ 模板支持」算出的固定集合，与 5.4 表一一对应）：`basic`、`quality`、`bad_channel_map`、`preprocessing_params`、`raw_waveform`、`preproc_overview`、`filter`、`reference`、`ica_comparison`、`ica`、`erp`、`erp_peak_table`、`psd`、`bandpower`、`topomap`、`notes`
- **图表槽位**（受控区块见 5.4）：`{{ chart_raw_waveform }}`、`{{ chart_electrode_map }}`、`{{ chart_reref_waveform }}`、`{{ chart_overall_comparison }}`、`{{ chart_bad_channel_map }}`、`{{ chart_filter_comparison }}`、`{{ chart_reref_comparison }}`、`{{ chart_ica_comparison }}`、`{{ chart_event_counts }}`、`{{ chart_erp_binned }}`、`{{ chart_erp_waveform }}`（每个事件条件一张，可循环）、`{{ chart_ica_topomap }}`、`{{ chart_ica_activity }}`、`{{ chart_ica_psd }}`、`{{ chart_psd }}`、`{{ chart_bandpower_bar }}`、`{{ chart_bandpower_topomap }}`；第二期：`{{ chart_psd_overlay }}`、`{{ chart_bandpower_relative }}`、`{{ chart_erp_compare }}`（各槽位对应图表 id 与口径见交互规划 4.3）
- **规则**：`{{ chart_* }}` 由服务端 `report_charts.py` 产出的 PNG 注入；槽位必须单独成段或位于表格单元格内，不允许参数、过滤器或表达式；`for` 仅允许既定集合（`quality.rows`、`erp.groups`、`bandpower.rows`、`erp.peak_rows` 及 ERP 条件图循环）；未在受控区块内包裹的受控变量或槽位上传时拒绝。模板不支持的章节在对话框禁用。

### 5.4 区块、章节与权限

渲染区块值为真需同时满足：**章节被选中** ∧ **当前权限满足该区块所需权限** ∧ **模板包含该区块** ∧（图表槽位）**该图 `available:true`**。区块为假时整段（含标题与槽位）跳过，不出现空标题或空表。区块内某图表无权限或不可用时，仅该槽位留空并记服务端 `warnings`（不向客户展示原因），区块内其它文字/表格照常输出。

| 区块标记 | 所属章节 | 所需权限（全部满足） | 可用图表槽位 |
|---|---|---|---|
| `basic` | basic | `recording.read` | `{{ chart_electrode_map }}` |
| `quality` | quality | `quality.read` | — |
| `bad_channel_map` | quality | `quality.read` + `recording.read` | `{{ chart_bad_channel_map }}` |
| `preprocessing_params` | preprocessing | `processing.read` | — |
| `raw_waveform` | preprocessing | `processing.read` | `{{ chart_raw_waveform }}` |
| `preproc_overview` | preprocessing | `processing.read` | `{{ chart_overall_comparison }}` |
| `filter` | preprocessing | `processing.filter` + `analysis.psd` | `{{ chart_filter_comparison }}` |
| `reference` | preprocessing | `processing.reference` | `{{ chart_reref_waveform }}`、`{{ chart_reref_comparison }}` |
| `ica_comparison` | ica | `processing.ica` | `{{ chart_ica_comparison }}` |
| `ica` | ica | `processing.ica` | `{{ chart_ica_topomap }}`、`{{ chart_ica_activity }}`、`{{ chart_ica_psd }}` |
| `erp` | erp | `analysis.erp` | `{{ chart_event_counts }}`、`{{ chart_erp_binned }}`、`{{ chart_erp_waveform }}`（条件循环）、`{{ chart_erp_compare }}`（第二期） |
| `erp_peak_table` | erp | `analysis.erp` | —（第二期，表） |
| `psd` | psd | `analysis.psd` | `{{ chart_psd }}`、`{{ chart_psd_overlay }}`（第二期） |
| `bandpower` | bandpower | `analysis.bandpower` | `{{ chart_bandpower_bar }}`、`{{ chart_bandpower_relative }}`（第二期） |
| `topomap` | topomap | `analysis.bandpower` + `recording.read` | `{{ chart_bandpower_topomap }}` |
| `notes` | notes | 无（正文，`cover.notes` 非空才显示） | — |

### 5.5 上传校验与渲染隔离（安全边界）

模板本质是可执行文档，校验必须在保存前完成，并且**不能只靠正则扫占位符**：

1. **容器与压缩包安全**：仅 `.docx`，单文件 ≤ 5 MB；校验 ZIP 魔数与 `[Content_Types].xml`；拒绝 `.docm`（任何 `vbaProject.bin` 或宏内容类型）、`.doc`、加密文档；拒绝嵌入 OLE 对象（`word/embeddings/`）、`altChunk`；拒绝条目路径含 `..` 或绝对路径；防压缩炸弹（条目数 ≤ 5,000、解压后总大小 ≤ 50 MB、单条目压缩比上限），超限直接拒绝。
2. **外部资源**：拒绝所有 `TargetMode="External"` 的关系（外链图片、模板、超链接），渲染时禁用一切网络访问；图片仅允许内嵌；模板文件存独立目录，不对外静态暴露。
3. **白名单与 AST 校验**：解析 docx 全部 XML 部件（正文、表格、页眉页脚、脚注尾注；Word 文本框内的占位符 docxtpl 无法替换，扫描到则提示"不支持文本框，请移出正文"），提取所有 `{{ ... }}` / `{% ... %}`，用 **Jinja2 解析器生成 AST 后逐节点校验**，而不是字符串正则：
   - 允许的变量：仅 5.3 清单中的名字与点路径（如 `quality.score`）；不允许下标访问动态键、属性链访问非白名单属性；
   - 允许的控制块：固定区块 `if <区块标记>` / `endif` 与既定循环 `for row in quality.rows` / `for g in erp.groups` 等；模板中不得出现 `set`、`macro`、`call`、`include`、`extends`、`import`、`filter`、`test`、`assign` 及任何函数调用；
   - 区块外出现受控变量或槽位、未知名字、任意表达式、过滤器、函数调用一律拒绝，并返回具体位置（XML 部件 + 近似文本）与原因。
4. **沙箱渲染**：即使通过静态校验，渲染也在 `jinja2.sandbox.SandboxedEnvironment` 中执行（`loader=None`、仅注入白名单上下文、清空默认全局函数与过滤器），由 docxtpl 只负责 XML 填充；**不使用任何用户输入拼接命令参数**。渲染（docxtpl 填充 + LibreOffice 转换）在独立子进程中执行：
   - 子进程不加载数据库连接、不携带密钥类环境变量；
   - 超时默认 60 秒（`EEG_REPORT_RENDER_TIMEOUT_SEC` 可调），超时强制结束整个进程树并清理临时目录；
   - LibreOffice 每次转换使用独立临时用户配置目录（`-env:UserInstallation=file:///...`，每次一个，用完删除），并发由信号量限制（默认 2）且不占绘图锁；
   - 内存上限可设；临时目录位于系统临时目录，成功/失败都在 `finally` 中删除，服务启动时清理遗留目录。
5. **下载与响应头**：模板源文件下载强制 `attachment` + `nosniff`；`docx` MIME 用 `application/vnd.openxmlformats-officedocument.wordprocessingml.document`；报告 PDF 同样 `nosniff`；中文文件名统一 RFC 5987 `filename*=UTF-8''...` 并给 ASCII 回退；文件名中记录名/标题部分清洗控制字符、引号、`/ \ : * ? " < > |` 并截断。
6. **请求来源校验**：所有管理写接口（上传、试渲染、启用、停用、授权、设默认、删除）与报告侧全部写接口校验 `Origin`（缺失退回 `Referer`）与 `Host` 同源，否则 403；与 Cookie `SameSite=Strict` 构成双重 CSRF 防护。
7. **PDF 字体嵌入**：DOCX→PDF 转换后用 `pypdf`/`PyMuPDF` 读取字体列表，确认所有字体为嵌入子集（`FontDescriptor` 含 `FontFile*`）；未嵌入或出现替换字体时记入 `warnings` 与日志，`EEG_REPORT_STRICT_FONTS=1` 时视为渲染失败（不写缓存、不写 `previewed_ok_at`）；测试断言全部字体已嵌入。
8. **自由文本字段**：`cover.*` 全部按纯文本注入（不做富文本/公式解析）；UTF-8 规范化（NFC），长度按字符计，超限 400；除 `notes` 的换行外剔除控制字符；`cover.*` 不参与任何文件路径、SQL 拼接或子进程参数。

### 5.6 并发与锁配合

- 模板侧不引入新的全局渲染锁：**LibreOffice 信号量（默认 2）+ 每次转换独立子进程/临时 profile/超时回收**；Matplotlib 绘图锁只在绘图函数内部获取一次。
- 缓存生成的外层互斥由交互规划 5.3 的「按缓存键条目锁」负责；持有条目锁期间**只能调用无锁渲染入口**，禁止再调用仍自带 `_pdf_lock` 的旧 `render_pdf`（旧函数在 v8 改为内部持锁的 `_draw`，外层入口无锁，详见交互规划 5.3 锁层次与改动清单）。
- 固定顺序：条目锁 → 绘图锁（画完即放）→ LibreOffice 信号量（转换时持有）；数据库事务不与任何锁嵌套。试渲染走同一规则。

## 6. 管理后台界面

后台新增「报告模板」标签页（`admin/index.js` tab 与 `/admin/templates` 路由，新模块 `admin/templates.js`）：

- **顶部状态条**：「当前默认模板：{name}（#{id}，v{version}）」或「当前默认：内置科研版（v1.0）」；旁注「切换默认只影响之后新建的报告；已生成报告继续使用其绑定模板」。
- **列表列**：名称、类型、版本、格式、状态、默认徽标、授权软件版本、被引用报告数、文件健康、最近试渲染、操作。
- **操作**：上传（选 `.docx` → 填名称与类型 → 立即展示占位符扫描结果与告警 → 自动进入双场景试渲染页）；试渲染预览（切换「完整样例 / 最小权限样例」，列出 `warnings` 与失败位置）；启用/停用；设为默认；编辑授权版本（多选 `software_plans`，提交前显示受影响历史报告数）；下载源文件；删除（不满足条件禁用并提示原因）。
- **预览**：返回的 PDF 在弹窗 iframe 中展示，同时列出 warnings（缺失可选上下文、区块外槽位、未嵌入字体等）；支持「用样例数据」（默认）与「用我的一份报告」（可选辅助）。
- **提示文案**：「停用后不可新建，已生成报告仍按授权访问」「撤销授权将阻止该版本客户访问该模板成品，可另选内置模板重新生成」「模板文件缺失请从备份还原，不会自动切换其它模板」。
- **与版本配置联动**：8 个报告权限码与全部新接口由 v8 迁移写入 `api_endpoints` / `permission_endpoints`，后台「版本配置」「接口管理」页即可勾选授权；新码默认不授予任何版本，迁移时在管理页给出各版本差异清单，由管理员确认。

## 7. 改动清单

| 层 | 文件 | 改动 |
|---|---|---|
| 数据库 | `eeg_analysis/server.py` | v8 迁移：`report_templates`（含 family/version/category/status/is_default/试渲染字段）、`report_template_plans`、内置种子；同事务建交互规划 5.1 定义的 `reports`/`report_pdf_cache`/`report_audit`/`report_archives`；旧快照补 `chart_data`/`schema_version`；启用 WAL 与 `busy_timeout`；把建表/迁移从每次 `connect()` 挪到启动一次 |
| 权限登记 | `eeg_analysis/permissions.py` | 新增 `report.generate`/`report.preview`/`report.chart_download`/`report.zip_download`/`report.delete`/`report.custom_template`（`report.read`/`report.download` 保留并收窄语义）；登记 `/api/reports/items*` 全部新路由；`migrate_endpoints` 写入 `api_endpoints`/`permission_endpoints`；默认不授予任何 `software_plans` |
| 模板渲染 | `eeg_analysis/report_template.py` | 替换闲置的 MNE HTML 模块：DOCX 容器校验、Jinja2 AST 白名单、沙箱填充、双场景试渲染（`full`/`minimal`）、LibreOffice 独立 profile/超时/进程树回收、字体嵌入校验、`samples/report_template_preview.json`、`warnings`、`validation_summary` |
| 模板管理 | `eeg_analysis/report_templates.py`（新增） | 版本/状态机、family 管理、授权整表替换与影响面统计、默认唯一与停用回退、健康检查 `file_ok`、软删除与引用保护、审计 |
| 内置模板 | `eeg_analysis/report_pdf.py` | 去掉函数入口的整段持锁；改为 `render_builtin(report, visible, charts_png)` + 内部绘图段持 `_plot_lock`；封面/页脚/报告编号/模板名与版本；`REPORT_RENDERER_VERSION` |
| 管理接口 | `eeg_analysis/admin.py` 或新模块 | 第 4 节全部 `/api/admin/report-templates*` 接口（含 `preview`、`PUT /{id}/plans`、`enable`/`disable`/`default`、健康检查）与同源校验 |
| 报告链路 | `eeg_analysis/webapp.py` | 新接口见交互规划 3.2/6；生成时在事务内复核模板授权并写 `template_id/template_hash/template_name/version/format`；旧接口保留；删除检查模板引用 |
| 前端后台 | `frontend/src/admin/index.js`、`admin/templates.js`（新增）、`admin/shared.js` | 「报告模板」标签页：列表、上传向导、双场景试渲染预览、授权编辑、默认/启停、删除保护、`file_ok` 标红 |
| 前端报告页 | `frontend/src/pages/processing.html`、`reports.html`、`report_preview.html`（新增）、`report_create` 对话框、`app.js`、`router.js` | 见交互规划第 2 节与改动清单 |
| 依赖 | `requirements.txt` + 部署说明 | `docxtpl`（含 python-docx）、`pypdf`（字体校验）；LibreOffice 与中文字体（启动自检） |
| 测试 | `tests/test_report_template.py`（新增）、`tests/test_admin.py`、`tests/test_fastapi.py`、`tests/browser_admin.py` | 上传校验反例（`.docm`、宏、OLE、外链、zip 炸弹、未知字段、表达式/过滤器/include/动态下标、文本框占位符、区块外槽位）；双场景试渲染（仅 `full` 成功不得写 `previewed_ok_at`）；渲染器/环境变化后需重新试渲染；多模板同时启用、唯一默认、停用默认回退内置、撤权拒绝与换内置重生成；内置不可停用/删除；默认/启用/有引用不可删；`file_ok` 与备份还原；字体嵌入；同源校验；新权限默认不授予；旧接口与旧快照兼容；LibreOffice 超时回收 |

## 8. 验收标准

**与报告生成联调**  
按交互规划第 4.3 节逐图核对槽位。授权和数据可用性分别判断，某图缺失只隐藏该图及图注，同章节其余授权内容保留。预览、正式 PDF、单图与 ZIP 使用相同的阶段数据和匿名标识。模板管理试渲染只使用模拟数据或管理员本人获授权的样例，不能扩大客户报告访问范围。


1. **首期内置**：安装后默认模板为「内置科研版 v1.0」；具备报告权限的用户只看到内置模板；分析成功不产生 `reports` 记录，用户在对话框选章节与封面后生成首份报告。
2. **同一快照多报告**：对同一 `job_id` 分别生成「综合」「ERP」两份报告（不同章节/封面/标题），各自 `report_id`、各自模板绑定与缓存；互不影响；不重新运行分析。
3. **多模板与唯一默认（第二期）**：两个启用模板分别授权给不同 `software_plans` 且都设为可用，全局默认只有一个；A 版本用户只看到 A+内置，B 版本只看到 B+内置；切换默认只影响之后新建的报告；停用默认模板后同事务恢复内置默认。
4. **历史绑定不变**：用模板 A 生成报告后上传同 family 的 v2、切换默认、停用 A、改 A 的名称（新版本），原报告再次预览/下载仍按原 `template_id + template_hash` 与 v1 渲染；引用 A 的报告存在时删除 A 被拒绝（409 且给出引用数）。
5. **撤权与停用差异**：模板停用后新建报告的模板下拉中不再出现该模板，既有报告仍可按授权访问；撤销 `report_template_plans` 映射后该版本用户访问既有模板成品被拒绝（403 "当前版本未授权该模板"），可对同一快照选内置生成新报告。
6. **试渲染前置**：上传后未试渲染请求启用/设默认返回 409；`full` 通过而 `minimal` 失败不写 `previewed_ok_at` 且返回失败场景与位置；试渲染成功后升级 `REPORT_RENDERER_VERSION` 或更换 LibreOffice/字体，再次启用要求重新试渲染；试渲染不产生 `reports` 与 `report_audit` 记录。
7. **权限裁剪**：用最小权限账号生成/预览时，无权限区块整段消失（含标题、表、槽位），不出现空标题/空表；区块内个别图表无权限只留空该槽位并记服务端 warning；新增权限不自动补章，降级后按交集重绘并提示裁剪，无可见正文拒绝生成。
8. **删除保护与健康检查**：内置不可停用/删除；默认、启用、被引用（含软删除报告）的版本不可删；人为删除模板文件后列表 `file_ok=false` 标红、该报告未命中缓存时返回明确错误且不换模板；从备份还原同版本文件后恢复；备份脚本在模板缺失时判失败。
9. **上传安全**：未知占位符、区块外槽位、`.docm`、宏、OLE、外链关系、压缩炸弹、超限文件、表达式/过滤器/函数调用/动态下标一律拒绝并给出部件与位置；模板源文件下载为 `attachment` + `nosniff`。
10. **隔离与字体**：渲染异常/超时不影响主服务，超时后无残留 soffice 进程与临时目录；Docx→PDF 产出全部字体为嵌入子集（严格模式下不嵌入即失败）；跨站 `Origin` 写请求返回 403。
11. **权限登记联动**：v8 迁移后 `api_endpoints`/`permission_endpoints` 包含全部新接口与 8 个报告权限码；后台版本配置与接口管理页可勾选，新码默认对所有版本关闭；`check_routes` 启动校验通过。
12. **旧兼容**：旧快照仍可通过旧接口按原权限下载内置 PDF；旧 `GET /api/reports` 返回格式不变直至旧客户端退出。

## 9. 已确认口径

1. **模板格式**：首期内置版；第二期起仅支持 DOCX（`format CHECK IN ('builtin','docx')`，html 预留需新迁移）。
2. **试渲染数据**：固定样例数据 + 「完整 / 最小权限」双场景，都成功才可启用；`?job_id=` 本人报告仅作可选辅助。
3. **管理员范围**：模板管理接口仅 `role='admin'` 可访问，不新增角色。
4. **多模板**：多个启用 + 全局唯一默认 + 内置恒可用；授权按 `software_plans` 映射，撤权即拒访、停用只禁新建。
5. **匿名化**：封面默认只收匿名受试编号，不提供真实姓名/身份证号字段；原文件名与路径不进入报告。

---

<details>
<summary>修订前原稿，仅供追溯，已被正文替代，不作为开发或验收依据</summary>

# EEG LAB 报告模板方案（管理员上传 + 生成时绑定版本）

## 1. 需求确认

- 模板由**管理员**上传和维护；管理员选择当前生效的模板。
- 报告**生成时绑定**当时的模板：`report_snapshots` 落库那一刻的生效模板写入快照。
- **已生成报告的下载**：一律使用该报告生成时绑定的模板，不受后续模板上传/切换影响。
- **新生成数据**：使用管理员当前设为生效的模板。
- 改造前已存在的历史报告（无模板记录）：继续使用现有内置排版（`report_pdf.py`），行为不变。
- 下载时的权限裁剪规则保持不变：仍按**下载时**用户当前的版本权限裁剪后再渲染。

## 2. 核心设计

### 2.1 模板是不可变版本

每次上传都是新的一条 `report_templates` 记录，磁盘文件按 `id` 独立存放、永不覆盖。
“修改模板” = 上传新版本并设为生效；“回退” = 把旧版本重新设为生效。
历史报告引用的旧模板行与文件一直保留，因此“历史报告用旧模板”天然成立，不需要复制 PDF。

### 2.2 生效模板至多一个，允许回到内置排版

`report_templates.is_active = 1` 的行**至多**一条（SQLite 部分唯一索引约束）。允许 0 条，此时表示“不启用任何自定义模板”，新报告回退内置排版（快照 `template_id = NULL`）。切换生效模板在事务内完成：先全部置 0，再把目标行置 1；切回内置排版就是只执行“全部置 0”。

### 2.3 快照绑定模板

`report_snapshots` 增加可空列 `template_id`：

| 取值 | 含义 |
|---|---|
| `NULL` | 改造前的历史报告 → 走内置 `render_pdf()` |
| 非空 | 生成时绑定的模板行，下载时严格按该行渲染 |

绑定发生在 `_save_report_snapshot()`：读取当前生效模板 id，与快照插入在同一事务内完成。

### 2.4 删除保护

- 当前生效模板不可删；
- 被任何 `report_snapshots.template_id` 引用的模板不可删（没有历史引用才允许删）；
- 模板文件缺失或记录丢失：下载返回 500 并记录错误，**不回退**到当前生效模板或内置排版（避免“历史报告悄悄换了样式”）。
- **模板健康检查与恢复**：`GET /api/admin/report-templates` 每项返回 `file_ok`（服务启动时自检一次性核对全部行与 `report_templates/` 磁盘文件并缓存结果，之后上传/删除时增量更新）；文件缺失的模板在后台列表标红并提示“模板文件缺失，请从备份还原 `report_templates/<id>.docx`”。恢复方式**只允许从备份还原同 `id` 文件**，不提供改 DB 指向、也不提供覆盖同 id（保持模板不可变、审计可解释）；备份脚本需成套备份 SQLite 与 `report_templates/` 并校验引用完整性（备份前 `diff` 引用集合与目录文件）。

### 2.5 模板生命周期与内置回退

状态流转：**上传（草稿）→ 试渲染 → 设为生效 → 被替换/停用（保留，可再次启用）→ 删除（仅未被引用且非生效）**。模板不可修改，修改即上传新版本。

- **内置排版是合法状态**：`report_templates` 允许 0 条 `is_active = 1`。此时后台顶部显示「当前生效：内置排版」，新快照 `template_id = NULL` 走 `report_pdf.py`；管理员可通过 `POST /api/admin/report-templates/builtin/activate` 把当前生效自定义模板全部置 0 切回内置。唯一索引约束的是“至多一个 1”，不是“恰好一个”。
- **设为生效前必须成功试渲染**：上传接口同步返回占位符扫描结果（识别到的字段、区块、图表槽位与告警），上传后默认**不生效**；每次 `POST .../preview` 执行**双上下文试渲染**——`full`（管理员全权限）与 `minimal`（仅 `report.read`/`report.download` 等必需权限，其余可选区块全部跳过）各渲染一次，**两次都成功**才写入 `report_templates.previewed_ok_at`（任一失败则不写，并返回失败上下文与可读原因）；`activate` 要求 `previewed_ok_at IS NOT NULL`，否则返回 409「请先预览确认模板」。试渲染使用的样例数据固定为 `samples/report_template_preview.json`（与代码同版本维护，覆盖全部受控区块、11 个图表槽位与中文记录名）；`?job_id=` 预览本人报告仅作为可选辅助，不替代双上下文校验。
- **字段兼容**：白名单定义维护 `TEMPLATE_SCHEMA_VERSION`，字段只增不改名；废弃字段保留别名至少一个大版本。模板未引用新增字段不受影响；模板引用了上下文中不存在（已废弃且超期）的字段时上传即拒绝；可选区块的数据缺失按区块跳过，不算错误。服务端渲染/试渲染时收集 `warnings`（例如可选上下文缺失、图表槽位写在区块外），随预览响应返回并写日志，不让整份报告失败。
- **名称与版本展示**：报告列表、预览页工具栏、PDF 页脚与文档元数据统一显示 `{模板名}（#{模板id}）`；`template_id IS NULL` 显示「内置排版」。后台列表显示每个模板被引用报告数与最近一次试渲染成功时间。

## 3. 数据库变更（v7 → v8）

```sql
ALTER TABLE report_snapshots ADD COLUMN template_id INTEGER;

CREATE TABLE report_templates (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,           -- 管理员填写的模板名称
    format        TEXT    NOT NULL CHECK (format = 'docx'),  -- 首发仅 docx；html 为后续预留，扩展需新迁移（v9）改写 CHECK
    original_name TEXT    NOT NULL,           -- 上传时的原始文件名
    storage_path  TEXT    NOT NULL,           -- 相对 data/ 的路径，如 report_templates/12.docx
    sha256        TEXT    NOT NULL,
    size_bytes    INTEGER NOT NULL,
    uploaded_by   INTEGER NOT NULL,
    created_at    REAL    NOT NULL,
    is_active     INTEGER NOT NULL DEFAULT 0,   -- 允许全表为 0：表示使用内置排版
    note          TEXT    NOT NULL DEFAULT '',
    previewed_ok_at REAL                        -- 最近一次试渲染成功时间；为空时不允许设为生效
);

CREATE UNIQUE INDEX report_template_active
    ON report_templates(is_active) WHERE is_active = 1;
CREATE INDEX report_snapshots_template
    ON report_snapshots(template_id);
-- 数据列表“最新报告”与报告列表分页/按时间排序
CREATE INDEX report_snapshots_owner_file
    ON report_snapshots(owner, file_id, finished_at);
CREATE INDEX report_snapshots_owner_finished
    ON report_snapshots(owner, finished_at);

-- 说明：同属 v8 迁移的 report_pdf_cache（含 charts_manifest 列）与 report_audit 表，
-- 其 DDL 以《EEG系统报告生成交互与存储规划.md》5.1 为唯一来源，本文不再重复定义。
```

迁移要点：

- 幂等判断 `PRAGMA user_version < 8`，在 `BEGIN IMMEDIATE` 事务内执行，失败回滚；
- 存量快照 `template_id` 保持 `NULL`；
- 迁移不要求预置生效模板：`is_active` 全 0 即为内置排版；若迁移前已存在自定义模板行，`previewed_ok_at` 视为空，需管理员先预览再设为生效；
- 磁盘目录 `systems/data/report_templates/` 随 `data/` 一起被 `.gitignore` 忽略，需纳入部署备份范围（现有备份脚本只备份 sqlite，需要补上该目录）；备份完成后做引用完整性校验：`report_snapshots.template_id` 去重集合、`report_templates` 行、磁盘文件三者必须一致，缺失则备份判失败并列出模板 id。

## 4. 后端接口（全部在 `/api/admin/` 下，仅管理员）

| 方法与路径 | 作用 | 说明 |
|---|---|---|
| `GET /api/admin/report-templates` | 模板列表 | 返回名称、格式、大小、上传人、上传时间、是否生效、被多少份报告引用、最近试渲染时间、`file_ok`（模板文件健康状态，缺失时列表标红）；顶层附 `active_template_id`（`null` 表示内置排版） |
| `POST /api/admin/report-templates` | 上传模板（multipart：`file` + `name`） | 校验通过后保存为新版本（默认不生效）；响应返回 `id` 与占位符扫描结果（字段/区块/图表槽位、告警或拒绝原因） |
| `POST /api/admin/report-templates/{id}/preview` | 试渲染预览 | 用样例数据或 `?job_id=` 指定的本人报告渲染，返回 `application/pdf`（inline）+ 响应头或配套 JSON 中的 `warnings`；成功时写入 `previewed_ok_at` |
| `POST /api/admin/report-templates/{id}/activate` | 设为当前生效模板 | 事务内切换；要求 `previewed_ok_at` 非空（否则 409「请先预览确认模板」）；写审计日志 |
| `POST /api/admin/report-templates/builtin/activate` | 切回内置排版 | 把全部 `is_active` 置 0；写审计日志 |
| `DELETE /api/admin/report-templates/{id}` | 删除 | 未生效且未被任何快照引用才允许；删记录与磁盘文件 |
| `GET /api/admin/report-templates/{id}/download` | 下载模板原文件 | 强制 `Content-Disposition: attachment`、`X-Content-Type-Options: nosniff`，便于管理员核对/离线修改 |

> 写接口来源校验：上表所有 `POST`/`DELETE` 写接口（含 `builtin/activate`）校验 `Origin`（缺失时退回 `Referer`）与请求 `Host` 同源，不同源返回 403；与 `eeg_session` Cookie 的 `SameSite=Strict` 构成双重 CSRF 防护。

报告相关接口变化：

- `GET /api/reports`：返回体增加 `template_name`（快照绑定模板名；`NULL` 时为空，表示内置模板）；
- `GET /api/reports/{job_id}/pdf`：按 `snapshot.template_id` 选择渲染器，其余逻辑不变。

## 5. 渲染管线

### 5.1 渲染器选择

```
download_report():
  row = 查 report_snapshots（含 template_id）
  visible = _visible_result(result, 当前用户权限)
  if row.template_id is NULL:
      pdf = report_pdf.render_pdf(row, visible)          # 现有内置排版，原样保留
  else:
      tpl = 查 report_templates WHERE id = row.template_id
      if tpl is None or 文件不存在: raise 500
      pdf = report_template.render(tpl, row, visible)    # 新渲染器
```

### 5.2 模板格式：建议优先 DOCX

| 维度 | DOCX（docxtpl + LibreOffice 转 PDF） | HTML + Jinja2（Playwright 打印 PDF） |
|---|---|---|
| 管理员编辑难度 | 用 Word 直接排版，最低 | 需要写 HTML/CSS，偏高 |
| 预览 | 服务端转 PDF 后 iframe 展示 | 渲染 HTML 后 iframe 展示 |
| 图表 | `InlineImage` 插入 PNG 占位 | base64/内联 SVG |
| 新增依赖 | `docxtpl`（含 python-docx）；LibreOffice 已在本机安装 | Jinja2、Playwright 已有 |
| 运行成本 | LibreOffice 无头转换约 1–3 秒/次 | Chromium 渲染较快，资源占用高 |

**建议首发只支持 DOCX**（管理员在 Word 里做模板最直观），渲染统一走“填模板 → LibreOffice 无头转 PDF”。如果后续需要高精度版式再扩展 HTML，模板表中 `format` 字段已预留。

**图表槽位只注入 PNG**：python-docx / docxtpl 的 `InlineImage` 不支持 SVG。所有报告图表同时产出 PNG 与 SVG（见交互规划 4.3），但 DOCX 模板与 PDF 内嵌一律使用 PNG；SVG 仅用于预览页/报告列表的单独下载与 ZIP 打包。模板渲染环境与运行约束见 5.5 第 4 条。

### 5.3 模板可填内容（白名单）

数据上下文由现有快照结构决定，固定为以下分组（占位符名统一用英文蛇形命名，界面给中文说明）：

- **报告与文件**：`job_id`、`name`（记录名）、`file_id`、`finished_at`、`derived_version`、`template_name`
- **记录参数**：`sampling_rate_hz`、`duration_seconds`、`channels`、`units`、`layout`、`interpolated_channels`、`filter_low_hz` / `filter_high_hz` / `filter_notch_hz` / `filter_order` / `filter_phase`、`reference`、`reference_channels`、`checksum_sha256`、`simulated`
- **质量评估**（受控区块 `quality`）：`quality.score`、`quality.coverage_percent`、`quality.items`（循环：名称、得分、原因）、`quality.interpretation`
- **事件与 ERP**（受控区块 `erp`）：偏移、分段/基线、拒绝阈值、`erp.groups`（循环：条件名、保留数、拒绝数）
- **频谱**（受控区块 `psd`）：图表槽位 `{{ chart_psd }}`
- **ERP 图**（受控区块 `erp`）：循环内图表槽位（每个条件一张）；另有 `{{ chart_event_counts }}`（匹配事件数柱状图）、`{{ chart_erp_binned }}`（基线校正后的跨 Bin 平均波形图）
- **频带功率表**（受控区块 `bandpower`）：`bandpower.rows` 循环（通道、各频带功率、单位）
- **原始与预处理图表**：`{{ chart_raw_waveform }}`（原始数据波形图，区块 `raw`）、`{{ chart_electrode_map }}`（电极定位图，区块 `electrode`）、`{{ chart_reref_waveform }}`（重参考后代表通道波形图，区块 `reference`）、`{{ chart_filter_comparison }}`（滤波前后波形与功率谱对比图，区块 `filter`）
- **ICA 图**（受控区块 `ica`）：`{{ chart_ica_topomap }}`、`{{ chart_ica_activity }}`、`{{ chart_ica_psd }}`
- **图表槽位规则**：所有 `{{ chart_* }}` 槽位由服务端 `report_charts.py` 生成的 **PNG** 注入（与报告预览页/报告列表可下载的 PNG 为同一缓存文件，详见《EEG系统报告生成交互与存储规划.md》4.3；SVG 不进入 DOCX/PDF）；槽位只能单独成段或位于表格单元格内，不允许带参数、过滤器或表达式；每个槽位里只能出现该槽位对应的图，不能循环变量拼图 id。图表不可用（数据不足、历史快照缺少 `chart_data`、权限不足）时，对应区块布尔值为 `False`，整段跳过；槽位出现在未被对应区块包裹的正文中时，注入空白并记录 `warnings`（试渲染响应与日志可见）。

### 5.4 权限与区块

现有模型在分析时和下载时各裁剪一次，模板渲染发生在第二次裁剪之后。为了让模板不会把无权限的数据/空白章节展示出来：

- 模板中每个受控区块用固定标记包裹，例如 `{%p if quality %} ... {%p endif %}`；
- 这些布尔标记**只能**是服务端根据当前权限算出的固定集合，对应关系如下：

| 区块标记 | 所需权限码 | 可用的图表槽位 |
|---|---|---|
| `quality` | `quality.read` | — |
| `psd` | `analysis.psd` | `{{ chart_psd }}` |
| `bandpower` | `analysis.bandpower` | — |
| `erp` | `analysis.erp` | `{{ chart_erp }}`、`{{ chart_event_counts }}`、`{{ chart_erp_binned }}` |
| `ica` | `processing.ica` | `{{ chart_ica_topomap }}`、`{{ chart_ica_activity }}`、`{{ chart_ica_psd }}` |
| `raw` | `processing.read` | `{{ chart_raw_waveform }}` |
| `electrode` | `recording.read` | `{{ chart_electrode_map }}` |
| `reference` | `processing.reference` | `{{ chart_reref_waveform }}` |
| `filter` | `processing.filter` 且 `analysis.psd` | `{{ chart_filter_comparison }}` |

- 下载时 `_visible_result` 已按权限删除了对应数据，同时把区块标记置为 `False`，模板整段跳过（含标题），不会出现空表或空节；图表槽位只在对应区块为 `True` 且该图 `available:true` 时注入图片，否则整个区块跳过。

### 5.5 上传校验与渲染隔离（安全边界）

模板本质是可执行文档，校验必须在保存前完成，并且**不能只靠正则扫占位符**：

1. **容器与压缩包安全**：仅 `.docx`，单文件 ≤ 5 MB；校验 ZIP 魔数与 `[Content_Types].xml`；拒绝 `.docm`（任何 `vbaProject.bin` 或宏内容类型）、`.doc`、加密文档；拒绝嵌入 OLE 对象（`word/embeddings/`）、`altChunk`；拒绝条目路径含 `..` 或绝对路径；防压缩炸弹（条目数 ≤ 5,000、解压后总大小 ≤ 50 MB、单条目压缩比上限），超限直接拒绝。
2. **外部资源**：拒绝所有 `TargetMode="External"` 的关系（外链图片、模板、超链接），渲染时禁用一切网络访问；图片仅允许内嵌；模板文件存独立目录，不对外静态暴露。
3. **白名单与 AST 校验**：解析 docx 全部 XML 部件（正文、表格、页眉页脚、脚注尾注；Word 文本框内的占位符 docxtpl 无法替换，扫描到则提示“不支持文本框，请移出正文”），提取所有 `{{ ... }}` / `{% ... %}`，用 **Jinja2 解析器生成 AST 后逐节点校验**，而不是字符串正则：
   - 允许的变量：仅 5.3 清单中的名字与点路径（如 `quality.score`）；不允许下标访问动态键、属性链访问非白名单属性；
   - 允许的控制块：固定区块 `if <区块标记>` / `endif` 与既定循环 `for row in quality.items` 等；模板中不得出现 `set`、`macro`、`call`、`include`、`extends`、`import`、`filter`、`test`、`assign` 及任何函数调用；
   - 出现未知名字、任意表达式、过滤器、函数调用一律拒绝，并返回具体位置（XML 部件 + 近似文本）与原因。
4. **沙箱渲染**：即使通过静态校验，渲染也在 `jinja2.sandbox.SandboxedEnvironment` 中执行（`loader=None`、仅注入白名单上下文、清空默认全局函数与过滤器），并由 docxtpl 只负责 XML 填充；**不使用任何用户输入拼接命令参数**。渲染（docxtpl 填充 + LibreOffice 转换）在独立子进程中执行：
   - 子进程不加载数据库连接、不携带密钥类环境变量；
   - 超时默认 60 秒（`EEG_REPORT_RENDER_TIMEOUT_SEC` 可调），超时强制结束整个进程树并清理临时目录；
   - LibreOffice 每次转换使用独立临时用户配置目录（`-env:UserInstallation=file:///...`，每次一个临时目录，用完删除），避免并发转换争抢同一 profile；转换并发由信号量限制（默认 2），串行化仍由报告渲染锁保证；
   - 内存上限可设；临时目录位于系统临时目录，成功/失败都在 `finally` 中删除，服务启动时清理遗留临时目录。
5. **下载与响应头**：模板原文件下载强制 `attachment` + `nosniff`；`docx` MIME 用 `application/vnd.openxmlformats-officedocument.wordprocessingml.document`；报告 PDF 同样 `nosniff`；中文文件名统一用 RFC 5987 `filename*=UTF-8''...` 并提供 ASCII 回退（命名规则见交互规划 4.2）；文件名中来自记录名的部分必须清洗控制字符、引号、`/ \ : * ? " < > |` 并截断长度。
6. **请求来源校验**：所有管理写接口（上传、试渲染、设为生效、切回内置、删除）与报告侧 `DELETE /api/reports/{job_id}` 校验 `Origin`（缺失时退回 `Referer`）与请求 `Host` 同源，不同源返回 403；与 Cookie `SameSite=Strict` 构成双重 CSRF 防护。
7. **PDF 字体嵌入**：DOCX→PDF 转换后用 `pypdf`/`PyMuPDF` 读取 PDF 字体列表，确认所有字体为嵌入子集（`FontDescriptor` 含 `FontFile*`）；出现未嵌入或替换字体时记入本次渲染的 `warnings` 与日志，`EEG_REPORT_STRICT_FONTS=1` 时视为渲染失败（不写缓存、不写 `previewed_ok_at`）；测试强制断言全部字体已嵌入。

## 6. 管理后台界面

后台新增一个标签页「报告模板」（`admin/index.js` 的 tab 列表与路由 `/admin/templates` 增加一项，新模块 `admin/templates.js`）：

- **列表**：名称、格式、大小、上传人、上传时间、当前生效（唯一徽标）、被引用报告数、最近试渲染时间；顶部显示「当前生效：{模板名}（#id）」或「当前生效：内置排版」；
- **操作**：上传模板（选择文件 + 填名称，上传后立即展示占位符扫描结果与告警）、试渲染预览、设为当前（未成功预览时禁用并提示“请先预览确认”）、切回内置排版、下载原文件、删除（不满足条件时禁用并提示原因）；
- **预览**：点击后请求 `/preview`，返回的 PDF 在弹窗 iframe 中展示，同时列出本次预览的 `warnings`（缺失可选上下文、区块外槽位等）；支持“用样例数据”与“用我的一份报告”两种数据来源；
- **提示文案**：明确“切换只影响之后新生成的报告；已生成的报告继续使用生成时的模板”；“内置排版”是可选档位。

## 7. 改动清单

| 层 | 文件 | 改动 |
|---|---|---|
| 数据库 | `eeg_analysis/server.py` | v8 迁移：`report_templates`（含 `previewed_ok_at`）、索引、`report_snapshots.template_id` 及两个报告索引；0 条生效合法 |
| 模板渲染 | `eeg_analysis/report_template.py` | **替换**现有未被引用的 MNE HTML 模块；新实现 DOCX 容器校验、Jinja2 AST 白名单校验、沙箱填充、LibreOffice 独立 profile 无头转 PDF、超时/进程树回收、双上下文试渲染（`full`/`minimal`）、PDF 字体嵌入校验、`samples/report_template_preview.json` 样例数据、`warnings` 收集 |
| 模板管理 | `eeg_analysis/report_templates.py`（新增） | 存储、校验、试渲染记录 `previewed_ok_at`、激活前置校验、内置回退、删除保护、预览、审计（上传/生效/切回内置/删除） |
| 管理接口 | `eeg_analysis/admin.py` 或新模块注册路由 | 第 4 节 7 个 `/api/admin/report-templates*` 接口（含 `builtin/activate`） |
| 报告链路 | `eeg_analysis/webapp.py` | `_save_report_snapshot` 在同一事务内读取生效模板并绑定（无生效模板写 `NULL`）；`download_report` 按 `template_id` 分流；`GET /api/reports` 带出 `template_name` 与 `template_id`（内置排版标注） |
| 前端后台 | `frontend/src/admin/index.js`、`frontend/src/admin/templates.js`（新增）、`frontend/src/admin/shared.js` | 后台「报告模板」标签页、占位符扫描结果与告警展示、试渲染前置、切回内置 |
| 前端报告页 | `frontend/src/pages/reports.html`、`frontend/src/app.js` | 列表展示模板名（含 `#id`）与「内置排版」 |
| 依赖 | `requirements.txt` + 部署说明 | `docxtpl`（含 python-docx）、`pypdf`（PDF 字体嵌入校验）；运行环境需 LibreOffice 与中文字体（启动自检，见交互规划 5.3） |
| 测试 | `tests/test_admin.py`、`tests/test_fastapi.py`、`tests/browser_admin.py`、`tests/test_report_template.py`（新增） | 上传校验反例（`.docm`、宏、OLE、外部关系、zip 炸弹、未知字段、`{{ ''.__class__ }}` 类表达式、过滤器、`include`、动态下标、文本框中占位符）；未预览禁止生效（409）；切回内置后新快照 `template_id IS NULL`；唯一生效（至多一个）；快照绑定；历史报告走旧模板；删除保护；权限区块隐藏；缺失字段 `warnings` 不失败；真实 PDF 输出（非替身函数）与中文字体、LibreOffice 超时回收；双上下文试渲染（仅 `full` 成功、`minimal` 失败时不得写 `previewed_ok_at`）；样例数据覆盖全部区块与 11 图；跨站 `Origin` 写请求 403；转出 PDF 全部字体为嵌入子集；模板文件缺失时列表 `file_ok=false`，还原同 id 文件后恢复 |

## 8. 验收标准

1. 管理员上传模板 A 并设为生效；分析一份数据 → 生成的报告用模板 A 渲染，`report_snapshots.template_id = A`。
2. 上传模板 B 并切换生效；此前用 A 生成的报告再次下载，**仍按 A 渲染**；新分析的报告按 B 渲染。
3. 改造前的历史报告（`template_id IS NULL`）下载结果与改造前一致（内置排版）。
4. 用户权限被调整后下载同一份报告，无权限区块整段消失，不出现空标题/空表格。
5. 引用模板被删除时被拒绝；生效模板不可删；被引用模板文件缺失时返回明确错误，不静默换模板。
6. 上传未知占位符、`.docm`、超限文件、含外部关系的文件、含宏/OLE 的文件均被拒绝且给出可读错误；模板渲染异常或超时不影响主服务进程，超时后无残留 soffice 进程与临时目录。
7. 管理后台可完成上传 → 预览（查看告警）→ 设为当前 → 查看引用数的完整闭环。
8. **内置回退**：管理员切回内置排版后，后台顶部显示「当前生效：内置排版」，其后新分析的报告 `template_id IS NULL` 并按内置排版渲染与下载；此前绑定模板的报告不受影响。
9. **试渲染前置**：上传后未预览直接请求设为生效返回 409；成功预览一次后可设为生效；预览失败不计成功。
10. **字段兼容与告警**：模板未引用新增字段不影响渲染；模板引用已废弃/未知字段在上传时被拒绝；可选区块缺失时整段跳过且 `warnings` 中可见，不导致整份报告失败。
11. **安全校验**：白名单外的表达式/过滤器/函数调用/动态属性访问在 AST 阶段即被拒绝，响应给出具体部件与位置；沙箱渲染下即使静态校验漏检也无法执行任意代码；压缩炸弹、外链关系、宏、嵌入对象一律拒绝；模板下载响应为 `attachment` + `nosniff`。
12. **展示一致**：报告列表、预览页与 PDF 页脚/元数据均能看出该报告使用的模板名称与 id（内置排版显示「内置排版」）。
13. **模板健康检查与恢复**：删除被引用的模板文件后，列表该项 `file_ok=false` 并标红，该报告未命中缓存时返回明确错误且不换模板；从备份还原同 id 文件后恢复可用。
14. **试渲染双上下文**：模板在 `full` 上下文通过、`minimal` 上下文失败时不得写入 `previewed_ok_at`、设为生效返回 409；样例数据覆盖全部受控区块与 11 个图表槽位。
15. **来源校验与字体**：跨站 `Origin`/`Referer` 的模板写请求返回 403；导出的 PDF 全部字体均为嵌入子集（未嵌入在严格模式下拒绝渲染）。

## 9. 已确认口径（原待确认项，均已关闭）

1. **模板格式**：首发仅支持 DOCX，`CHECK (format = 'docx')`，HTML 为预留不写入（见 §3）。
2. **试渲染数据**：默认固定使用样例数据，且必须跑“全权限 + 最小权限”双上下文都成功才可设为生效；`?job_id=` 本人报告仅作可选辅助（见 §2.5）。
3. **管理员范围**：模板管理接口（`/api/admin/report-templates*`）仅 `role='admin'` 可访问；不新增角色，后台入口仅管理员可见（见 §4）。

</details>
