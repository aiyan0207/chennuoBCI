"""Opt-in Chrome check. Point FLOW_DIST at a Vite build and run pytest tests/browser_flow.py."""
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


def test_flow_in_chrome(tmp_path, monkeypatch):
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
    project = client.post("/api/folders",json={"name":"Phase2"}).json()["id"]
    endpoint = f"/api/files/{fid}/paradigms"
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
            page.goto(f"{url}#/files/{fid}")
            form = page.locator("#assignmentDetail form")
            expect(form).to_be_visible()
            form.locator("select").select_option(str(project))
            for key, value in dict(subject="S007",session="V1",batch="B1",reason="模拟数据").items():
                form.locator(f"[name={key}]").fill(value)
            form.locator("input[type=checkbox]").check()
            form.locator("button.primary").click()
            expect(page.locator("#assignmentDetail [role=status]")).to_contain_text("S007 / V1 / B1")
            page.goto(f"{url}#/paradigms/{fid}")
            editor = page.locator("#flowEditor")
            editor.locator("[name=template]").select_option("execution")
            canvas = editor.locator(".flow-canvas")
            steps = canvas.locator(".flow-step")
            expect(steps).to_have_count(4)
            if os.environ.get("FLOW_PREVIEW"):
                canvas.locator("input[name=repeats]").fill("60")
                expect(editor.locator(".pg-sync")).to_contain_text("已自动保存")
                page.keyboard.press("Tab")
                page.screenshot(path=os.environ["FLOW_PREVIEW"], full_page=True)
            steps.first.locator(".flow-handle").drag_to(steps.nth(1).locator(".flow-handle"))
            expect(steps.first.locator("input[name=stage_name]")).to_have_value("动作提示")
            steps.first.locator("[data-flow=next]").click()
            steps.last.locator("[data-flow=duplicate]").click()
            expect(steps).to_have_count(5)
            steps.last.locator("[data-flow=delete]").click()
            canvas.locator("[data-flow=add]").click()
            expect(steps).to_have_count(5)
            steps.last.locator("[data-flow=delete]").click()
            expect(steps).to_have_count(4)
            steps.nth(2).locator("[data-flow=lock]").click()
            steps.nth(2).locator("[data-flow=prev]").click()
            expect(steps.nth(1).locator("input[name=stage_name]")).to_have_value("运动执行")
            steps.nth(1).locator("input[name=stage_name]").fill("模拟动作")
            steps.nth(1).locator("input[name=duration]").fill("2.5")
            canvas.locator("input[name=repeats]").fill("3")
            name = editor.locator("input[name=flow_name]")
            name.fill("模拟实验流程")
            expect(editor.locator(".pg-sync")).to_contain_text("已自动保存", timeout=10000)
            state = client.get(endpoint).json()
            assert not state["plans"]
            draft = state["draft"]["config"]
            assert draft["name"] == "模拟实验流程" and draft["repeats"] == 3
            assert draft["lock_stage"] == 1 and len(draft["stages"]) == 4
            assert draft["stages"][1]["duration"] == 2.5
            assert draft["stages"][1]["name"] == "模拟动作"
            page.reload()
            expect(name).to_have_value("模拟实验流程")
            expect(steps.nth(1).locator("input[name=stage_name]")).to_have_value("模拟动作")
            expect(canvas.locator("input[name=repeats]")).to_have_value("3")
            editor.locator("[name=goal]").select_option("continuous")
            editor.locator("[name=confirmed]").check()
            editor.locator("[data-action=save]").click()
            apply = editor.locator("[data-action=apply]")
            expect(apply).to_be_visible()
            saved = client.get(endpoint).json()["plans"][0]["config"]
            assert saved["stages"] == draft["stages"] and saved["goal"] == "continuous"
            apply.click()
            expect(page.locator("#view-processing")).to_be_visible()
            expect(page.locator("#appliedTask")).to_be_visible()
            page.goto(f"{url}#/paradigms/{fid}")
            picker = editor.locator(".flow-import input[type=file]")
            preview = editor.locator(".flow-preview")
            before = client.get(endpoint).json()
            picker.set_input_files({"name":"模拟.txt", "mimeType":"text/plain",
                                    "buffer":"准备两秒，休息三秒，重复五次".encode()})
            expect(preview.locator("li")).to_have_count(2)
            preview.locator("[data-cancel]").click()
            assert client.get(endpoint).json()["draft"] == before["draft"]
            if os.environ.get("FLOW_AUDIO"):
                picker.set_input_files(os.environ["FLOW_AUDIO"])
                expect(preview.locator("li")).to_have_count(4, timeout=30000)
                expect(preview.locator("li").nth(2)).to_contain_text("左手运动 · 4 秒")
                assert client.get(endpoint).json()["draft"] == before["draft"]
                preview.locator("select").select_option("2")
                page.once("dialog", lambda d: d.accept())
                preview.locator("[data-use]").click()
                expect(editor.locator(".pg-sync")).to_contain_text("已自动保存")
                after = client.get(endpoint).json()
                assert after["plans"] == before["plans"]
                flow = after["draft"]["config"]
                assert flow["repeats"] == 60 and flow["lock_stage"] == 2 and not flow["confirmed"]
            page.goto(f"{url}#/projects/{project}/upload")
            page.locator("#csv").set_input_files({"name":"phase2.csv","mimeType":"text/csv",
                "buffer":"\n".join(rows).encode()})
            page.fill("#rate","100")
            page.locator("#units").press_sequentially("uV")
            page.keyboard.press("Tab")
            expect(page.locator("#uploadedDetail")).to_be_visible()
            page.locator("#uploadedDetail").click()
            expect(page.locator("#dwCanvas")).to_be_visible()
            expect(page.locator("#recordMetrics")).to_contain_text("uV")
            page.goto(f"{url}#/recordings")
            page.locator(".record-select-checkbox").first.check()
            expect(page.locator("#evPreview")).to_be_visible()
            page.locator("#eventSourceFile").set_input_files({"name":"events.csv","mimeType":"text/csv",
                "buffer":b"1,first,\n2,second,0\n3,third,1"})
            expect(page.locator("#eventRows")).to_have_value("1,first,\n2,second,0\n3,third,1")
            page.fill("#eventOffset","0.2")
            page.click("#evPreview")
            expect(page.locator("#evPreviewList")).to_contain_text("未知")
            expect(page.locator("#evPreviewList")).to_contain_text("瞬时")
            page.check("#eventConfirmed")
            page.click("#evSave")
            expect(page.locator("#eventListTitle")).to_contain_text("3")
            assert not errors, errors
            browser.close()
        finally:
            service.should_exit = True
            thread.join(5)
