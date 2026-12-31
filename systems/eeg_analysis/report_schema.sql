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
    notes TEXT NOT NULL DEFAULT '',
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
    action      TEXT NOT NULL,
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
