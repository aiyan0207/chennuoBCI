# EEG LAB

用于科研与工程分析的脑电数据处理系统，支持数据导入、质量评估、事件关联、预处理、ICA、ERP、频谱分析和中文 PDF 报告。

## 本地运行

在项目根目录使用 PowerShell，安装 Python 及 Node.js 后执行以下命令。

```powershell
cd systems
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
$env:EEG_SESSION_SECRET = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
.\.venv\Scripts\python.exe -m uvicorn eeg_analysis.webapp:app --host 127.0.0.1 --port 8001
```

打开 [本地页面](http://127.0.0.1:8001)。重新生成会话密钥会使旧登录失效。默认数据目录为 `systems/data`，不纳入版本管理。

详见[格式和分析说明](systems/README.md)与[前端开发说明](systems/frontend/README.md)。
