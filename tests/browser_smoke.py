"""Optional headless test. Launches a fresh server with a temporary DOCBENCH_HOME, no network inference."""

import hashlib
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def run(port, folder, screens):
    url = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            urllib.request.urlopen(url, timeout=0.3).close()
            break
        except OSError:
            time.sleep(0.12)
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.environ.get("CHROME_BIN") or shutil.which("chromium"), headless=True
        )
        p = browser.new_page(viewport={"width": 1440, "height": 960})
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.on(
            "response", lambda e: errors.append(str(e.status) + " " + e.url) if e.status >= 400 else None
        )
        p.set_default_timeout(15000)
        p.goto(url)
        expect(p.locator("h1")).to_contain_text("评测工作台")
        p.click("#new")
        p.wait_for_selector("#chosen details")
        p.select_option("#engine", "vision")
        expect(p.locator("#submitRun")).to_be_disabled()
        expect(p.locator("#costNote")).to_contain_text("次请求")
        p.select_option("#engine", "ppocr_pages")
        expect(p.locator("#costNote")).to_contain_text("按页发送 PNG")
        p.select_option("#engine", "mupdf")
        p.fill("#params", '{"sort":false}')
        p.click("#submitRun")
        p.wait_for_selector("button[data-act=item]")
        expect(p.locator("#results")).to_contain_text("21 份文件")
        expect(p.locator("#activeArgs")).to_contain_text("sort=false")
        expect(p.locator("#chart")).to_contain_text("原始写入顺序")
        p.select_option("#itemStatus", "numbers")
        expect(p.locator("#rows tbody tr")).to_have_count(5)
        p.select_option("#itemStatus", "")
        expect(p.locator("#rows tbody tr")).to_have_count(21)
        if screens:
            p.screenshot(path=str(screens / "home.png"))
        p.click("[data-act=replay]")
        expect(p.locator("#toast")).to_contain_text("离线复核通过")
        p.select_option("#itemTag", "columns")
        expect(p.locator("#rows tbody tr")).to_have_count(4)
        p.select_option("#itemTag", "")
        p.click("[data-act=item][data-val=s00002-row]")
        p.wait_for_selector("#diff mark")
        p.wait_for_selector("#viewer img")
        if screens:
            p.screenshot(path=str(screens / "diff.png"))
        p.select_option("#renderer", "pdfium")
        p.wait_for_selector("#viewer img")
        p.select_option("#mode", "numbers")
        p.wait_for_selector("#diff .text-compare")
        p.click("[data-act=tab][data-val=raw]")
        expect(p.locator("#pane")).to_contain_text("原始响应")
        p.keyboard.press("Escape")
        p.click("[data-act=item][data-val=s00008-native]")
        p.wait_for_selector("#viewer img")
        p.click("[data-act=next]")
        p.click("[data-act=next]")
        expect(p.locator("#viewer img")).to_have_attribute("alt", "s00008-native 第 3 页")
        p.click("[data-act=tab][data-val=cells]")
        expect(p.locator("#pane")).to_contain_text("R1 C1")
        p.keyboard.press("Escape")
        p.click("[data-act=clone]")
        p.wait_for_selector("#chosen details")
        p.select_option("#engine", "pdfium")
        p.click("#submitRun")
        expect(p.locator("h1")).to_contain_text("PDFium")
        p.wait_for_selector("#rows tr")
        p.click("[data-act=compare]")
        p.wait_for_selector("#cmp table")
        expect(p.locator("#cmp")).to_contain_text("PyMuPDF")
        p.select_option("#cmpDimension", "tags")
        p.select_option("#cmpMetric", "full")
        expect(p.locator("#cmpGroup")).to_contain_text("双栏")
        p.keyboard.press("Escape")
        with p.expect_download() as download:
            p.get_by_text("导出 CSV", exact=True).click()
        assert b"s00000-native" in download.value.path().read_bytes()
        p.click('a[href="#sets"]')
        p.click("[data-act=pack][data-val=starter]")
        p.wait_for_selector("#setQuery")
        p.fill("#setQuery", "s00001-native")
        p.click("[data-pick=s00001-native]")
        p.click("[data-act=multi]")
        p.wait_for_selector("#chosen details")
        expect(p.locator("#chosen")).to_contain_text("1 份文件")
        p.select_option("#engine", "mupdf_grid")
        p.click("#submitRun")
        p.wait_for_selector("#rows tr")
        expect(p.locator("#rows")).to_contain_text("100.00%")
        # Unknown truth must never produce accuracy percentages.
        p.click("#upload")
        file = folder / "datasets/starter/input/s00000-native.pdf"
        p.set_input_files("#file", str(file))
        expect(p.locator("#sha")).to_contain_text(hashlib.sha256(file.read_bytes()).hexdigest())
        p.click("#submitUpload")
        p.wait_for_selector("#chosen details")
        expect(p.locator("#chosen")).to_contain_text("无答案")
        p.click("#submitRun")
        expect(p.locator("#results")).to_contain_text("无可计分")
        expect(p.locator(".metrics")).not_to_contain_text("%")
        p.click("#upload")
        p.set_input_files("#file", str(file))
        p.set_input_files(
            "#answer",
            {
                "name": "test.txt",
                "mimeType": "text/plain",
                "buffer": "<script>alert(1)</script>\n中文 0001".encode(),
            },
        )
        p.check("#reviewed")
        p.click("#submitUpload")
        p.wait_for_selector("#chosen details")
        expect(p.locator("#chosen")).to_contain_text("用户确认")
        p.click("#submitRun")
        expect(p.locator("#results")).to_contain_text("内容 1−CER")
        p.wait_for_selector("button[data-act=item]")
        p.click("[data-act=item]")
        p.wait_for_selector("#diff mark")
        expect(p.locator("#diff pre").first).to_contain_text("<script>")
        assert not p.locator("#diff script").count()
        p.keyboard.press("Escape")
        p.set_viewport_size({"width": 390, "height": 844})
        for tab in ["history", "sets", "rules", "home"]:
            p.click('a[href="#' + tab + '"]')
            p.wait_for_function("location.hash==='#" + tab + "'")
            p.wait_for_timeout(120)
            assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), tab
        assert not errors, errors
        browser.close()


def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        shutil.copytree(ROOT / "datasets/starter", folder / "datasets/starter")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = {
            **os.environ,
            "DOCBENCH_HOME": str(folder),
            "DOCBENCH_CONFIG": str(ROOT / "config/engines.toml"),
        }
        proc = subprocess.Popen(
            [env.get("LAB_PYTHON", sys.executable), "-m", "lab", "web", "--port", str(port)],
            env=env,
            cwd=ROOT,
        )
        try:
            run(port, folder, Path(os.environ["SCREEN_DIR"]) if os.environ.get("SCREEN_DIR") else None)
        finally:
            proc.terminate()
            proc.wait(10)


if __name__ == "__main__":
    main()
    print("浏览器验收通过")
