"""Opt-in Chrome check. Point FLOW_DIST at a Vite build and run pytest tests/browser_templates.py."""
import math
import os
import socket
import threading
import time
from contextlib import closing
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright
from starlette.routing import Mount

from eeg_analysis import server, webapp


def test_templates_in_chrome(tmp_path, monkeypatch):
    dist = Path(os.environ.get("FLOW_DIST", webapp.FRONTEND_DIST)).resolve()
    assert (dist / "index.html").is_file(), f"Build the frontend first: {dist}"
    monkeypatch.setattr(webapp, "FRONTEND_DIST", dist)
    assets = Mount("/assets", app=StaticFiles(directory=dist / "assets"), name="frontend-assets")
    routes = [r for r in webapp.app.routes if getattr(r, "name", "") != "frontend-assets"]
    monkeypatch.setattr(webapp.app.router, "routes", [assets, *routes])
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "DB", tmp_path / "flow.sqlite3")
    monkeypatch.setattr(server, "SECRET", b"isolated-flow-test")
    client = TestClient(webapp.app)
    credentials = {"username": "flowtester", "password": "test-only-123"}
    client.post("/api/register", json=credentials).raise_for_status()
    with closing(server.connect()) as db, db:
        db.execute("UPDATE users SET plan='pro' WHERE username=?", (credentials["username"],))
    rows = ["C3,C4,F3,F4"] + [
        ",".join(str(math.sin(2 * math.pi * freq * i / 100)) for freq in (10, 8, 13, 17))
        for i in range(1000)
    ]
    uploaded = client.post("/api/files", data={"sampling_rate": "100", "units": "uV"},
                           files=[("files", ("simulated.csv", "\n".join(rows).encode(), "text/csv"))])
    uploaded.raise_for_status()
    fid = uploaded.json()["id"]
    errors = []
    with socket.socket() as sock, sync_playwright() as pw:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/"
        service = uvicorn.Server(uvicorn.Config(webapp.app, log_level="error"))
        thread = threading.Thread(target=service.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if service.started:
                    break
                time.sleep(.05)
            assert service.started
            browser = pw.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 960})
            page.set_default_timeout(8000)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
            page.goto(url)
            page.fill("#username", credentials["username"])
            page.fill("#password", credentials["password"])
            page.click("#auth .primary")
            expect(page.locator("#accountToggle")).to_be_visible()
            page.goto(f"{url}#/paradigms")
            library = page.locator("#templateLibrary")
            library.get_by_text("＋ 新建范式",exact=True).click()
            library.locator('.te-body input[name="name"]').first.fill("模拟静息模板")
            library.locator(".te-tabs button").nth(1).click()
            library.get_by_text("从流程文档或语音导入",exact=True).click()
            upload = library.locator(".tr-import")
            upload.locator("input[type=file]").set_input_files(dict(name="flow.txt",mimeType="text/plain",
                buffer="准备2秒，静息4秒，休息3秒，重复3次".encode()))
            expect(upload.locator("ol li")).to_have_count(3)
            upload.locator("textarea").fill("准备2秒，静息5秒，休息3秒，重复3次")
            expect(upload.locator("[data-apply]")).to_be_disabled()
            upload.locator("[data-parse]").click()
            expect(upload.get_by_label("阶段 2 秒数")).to_have_value("5")
            upload.locator("[data-check]").check()
            page.once("dialog",lambda d:d.accept())
            upload.locator("[data-apply]").click()
            expect(library.locator(".te-stage")).to_have_count(3)
            library.locator(".te-stage").nth(1).get_by_text("前移").press("Enter")
            expect(library.locator(".te-stage input[name=seconds]").first).to_have_value("5")
            library.get_by_text("撤销",exact=True).click()
            expect(library.locator(".te-stage input[name=seconds]").first).to_have_value("2")
            library.locator(".te-tabs button").last.click()
            library.locator(".te-body input[type=checkbox]").check()
            library.get_by_text("发布版本",exact=True).click()
            expect(library.locator(".tl-head h2")).to_contain_text("已发布")
            library.locator('label').filter(has_text="脑电记录").locator('select').select_option(str(fid))
            library.get_by_text("预览关联与差异",exact=True).click()
            library.get_by_text("确认并保存方案",exact=True).click()
            library.get_by_text("进入预处理",exact=True).click()
            expect(page).to_have_url(f"{url}#/processing")
            page.goto(f"{url}#/quality")
            q = page.locator("#qualityPanel")
            expect(q).to_contain_text("可测项覆盖率")
            q.get_by_label("频带功率",exact=True).check()
            q.get_by_label("低通（Hz）").fill("20")
            expect(q).to_contain_text("标准频带")
            q.get_by_text("批量预览",exact=True).click()
            expect(q).to_contain_text("已跳过手动修改")
            expect(q.get_by_label("低通（Hz）")).to_have_value("20")
            q.get_by_text("采纳并复核",exact=True).click()
            expect(q.get_by_label("低通（Hz）")).to_have_value("40")
            q.get_by_text("仅保存评估",exact=True).click()
            expect(q).to_contain_text("未创建计算任务")
            q.get_by_label("确认以上限制并纳入计算").first.check()
            q.get_by_text("保存并进入预处理",exact=True).click()
            expect(page.locator("#assessmentInfo")).to_contain_text("连续 PSD")
            expect(page.locator("#high")).to_have_value("40")
            assert not errors, errors
            browser.close()
        except Exception:
            print(errors, page.locator('body').inner_text()[-650:])
            raise
        finally:
            service.should_exit = True
            thread.join(5)
