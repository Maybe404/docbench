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
        p.select_option("#engine", "mineru_cloud_vlm_ocr")
        expect(p.locator("#costNote")).to_contain_text("上传至 MinerU 公有云")
        expect(p.locator("#submitRun")).to_be_disabled()
        p.select_option("#engine", "scantext_auto")
        expect(p.locator("#costNote")).to_contain_text("HTTP 明文")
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
        check_workbench(p, screens)
        assert not errors, errors
        browser.close()


def check_workbench(p, screens):
    # Create two custom profiles, but never submit real files to these addresses.
    p.set_viewport_size({"width": 1440, "height": 960})
    p.click('a[href="#services"]')
    for title in ("测试甲", "测试乙"):
        p.click("#register")
        p.fill('#customForm [name="label"]', title)
        p.fill('#customForm [name="url"]', "http://127.0.0.1:9000/extract")
        p.fill('#customForm [name="version"]', "test")
        p.click("#saveService")
        expect(p.locator("main")).to_contain_text(title)
    p.click("#new")
    p.wait_for_selector("#chosen details")
    p.select_option("#engine", label="测试甲")
    p.click("#addTarget")
    p.locator("#targets select").last.select_option(label="测试乙")
    expect(p.locator("#costNote")).to_contain_text("测试乙")
    expect(p.locator("#submitRun")).to_be_disabled()
    p.check("#allow")
    expect(p.locator("#submitRun")).to_be_enabled()
    p.fill("#timeout", "10")
    expect(p.locator("#allow")).not_to_be_checked()
    p.keyboard.press("Escape")
    p.click("#upload")
    originals = ROOT / "examples" / "paired"
    p.set_input_files(
        "#file", [originals / (k + ".pdf") for k in ("s00000-native", "s00001-native", "s00008-native")]
    )
    p.set_input_files("#answer", [originals / (k + ".json") for k in ("s00001-native", "s00000-native")])
    expect(p.locator("#pairs tbody tr")).to_have_count(3)
    expect(p.locator("#pairs tbody tr").first).to_contain_text("s00000-native.json")
    expect(p.locator("#pairs tbody tr").last).to_contain_text("无答案")
    p.fill("#uploadTitle", "对照检查")
    p.check("#reviewed")
    p.click("#submitUpload")
    p.wait_for_selector("#chosen details")
    expect(p.locator("#chosen")).to_contain_text("3 份文件")
    p.select_option("#engine", "mupdf")
    p.click("#addTarget")
    p.locator("#targets select").last.select_option("mupdf_grid")
    p.click("#addTarget")
    p.locator("#targets select").last.select_option("pdfium")
    expect(p.locator("#volume")).to_contain_text("3 份 × 3 项服务")
    if screens:
        p.screenshot(path=str(screens / "multi.png"))
    p.click("#submitRun")
    expect(p.locator("h1")).to_have_text("服务对照")
    expect(p.locator("#main .activity .ok")).to_have_count(3)
    expect(p.locator("#matrix [data-result]")).to_have_count(9)
    expect(p.locator("#matrix .pill").filter(has_text="未计分")).to_have_count(3)
    if screens:
        p.screenshot(path=str(screens / "batch.png"))
    p.select_option("#matrixMetric", "cell")
    p.fill("#matrixQuery", "s00001-native")
    expect(p.locator("#matrix tbody tr")).to_have_count(1)
    expect(p.locator("#matrix [data-result]").nth(1)).to_have_text("100.00%")
    p.locator("#matrix [data-result]").first.click()
    p.wait_for_selector("#viewer img")
    expect(p.locator("#peer option")).to_have_count(3)
    expect(p.locator(".modalhead")).to_contain_text("表格不同")
    p.select_option("#peer", index=1)
    expect(p.locator("#reviewPanel .reason")).to_contain_text("存疑")
    expect(p.locator("#mode")).to_have_value("strict")
    p.select_option("#renderer", "pdfium")
    p.select_option("#zoom", "150")
    p.click('#tabs [data-val="cells"]')
    p.select_option("#peer", index=0)
    expect(p.locator("#reviewPanel")).to_contain_text("不匹配")
    expect(p.locator('#tabs [data-val="cells"].on')).to_be_visible()
    expect(p.locator("#renderer")).to_have_value("pdfium")
    expect(p.locator("#zoom")).to_have_value("150")
    p.wait_for_selector("#viewer img")
    p.click("#reviewEdit")
    p.select_option("#actionChoice", "reject")
    p.fill("#reviewNote", "表格漏报 <script>ignored</script>")
    p.click("#reviewSave")
    expect(p.locator("#reviewPanel .reason")).to_contain_text("确认有误")
    expect(p.locator("#reviewPanel script")).to_have_count(0)
    if screens:
        p.screenshot(path=str(screens / "case.png"))
    p.keyboard.press("Escape")
    expect(p.locator("#matrix .link").first).to_contain_text("0.00%")
    expect(p.locator("#matrixMetric")).to_have_value("cell")
    expect(p.locator("#matrixQuery")).to_have_value("s00001-native")
    expect(p.locator("#matrix tbody tr")).to_have_count(1)
    p.locator('a[href^="#review/batch/"]').click()
    p.wait_for_selector("#reviewList tbody tr")
    p.click('[data-act="stage"][data-val="resolved"]')
    expect(p.locator("#reviewList tbody tr")).to_have_count(1)
    p.reload()
    p.click('[data-act="stage"][data-val="resolved"]')
    expect(p.locator("#reviewList")).to_contain_text("确认有误")
    p.locator('#reviewList button[data-act="examine"]').first.click()
    p.click("#reviewEdit")
    expect(p.locator("#reviewForm")).to_contain_text("表格漏报 <script>ignored</script>")
    p.select_option("#actionChoice", "unsure")
    p.click("#reviewSave")
    # Closing immediately after submitting must not prevent a queue refresh.
    p.keyboard.press("Escape")
    expect(p.locator("#reviewList tbody tr")).to_have_count(0)
    p.click('[data-act="stage"][data-val="pending"]')
    expect(p.locator("#reviewList")).to_contain_text("仍存疑")
    p.select_option("#reviewVerdict", "unscored")
    expect(p.locator("#reviewList tbody tr")).to_have_count(3)
    p.select_option("#reviewVerdict", "")
    expect(p.locator("#reviewList")).to_contain_text("仍存疑")
    if screens:
        p.screenshot(path=str(screens / "review.png"))
    p.click('a[href="#api"]')
    p.wait_for_selector("#snippet")
    assert "DOCBENCH_API_TOKEN" in p.inner_text("#snippet")
    compile(p.inner_text("#snippet"), "api_example", "exec")
    p.set_viewport_size({"width": 390, "height": 844})
    for tab, selector in [
        ("services", "#register"),
        ("review", "#reviewStages button"),
        ("home", "#runSearch"),
        ("api", "#snippet"),
    ]:
        p.click(f'a[href="#{tab}"]')
        p.wait_for_selector(selector)
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), tab
        if tab == "review":
            expect(p.locator("#reviewList tbody tr").first).to_be_visible()
            assert p.locator("#reviewList .scroll").evaluate("el => el.scrollWidth<=el.clientWidth+1")
        if screens:
            p.screenshot(path=str(screens / ("narrow-" + tab + ".png")))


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
        for key in ("DOCBENCH_SHARED_ORIGIN", "DOCBENCH_SHARED_ENGINES", "DOCBENCH_API_TOKEN"):
            env.pop(key, None)
        python = env.get("LAB_PYTHON", sys.executable)
        subprocess.run([python, "-m", "lab", "api-key"], env=env, cwd=ROOT, check=True)
        proc = subprocess.Popen(
            [python, "-m", "lab", "web", "--port", str(port)],
            env=env,
            cwd=ROOT,
        )
        try:
            run(port, folder, Path(os.environ["SCREEN_DIR"]) if os.environ.get("SCREEN_DIR") else None)
            for args in [
                ["--ids", "s00001-native", "--engines", "mupdf_grid"],
                ["--limit", "5", "--engines", "mupdf", "mupdf_grid", "pdfium"],
            ]:
                cli = subprocess.run(
                    [python, "examples/workbench_api.py", "--url", f"http://127.0.0.1:{port}", *args],
                    cwd=ROOT,
                    env=env,
                    text=True,
                    stdout=subprocess.PIPE,
                    check=True,
                    timeout=45,
                )
                assert "/#batch/" in cli.stdout and "completed" in cli.stdout
        finally:
            proc.terminate()
            proc.wait(10)


if __name__ == "__main__":
    main()
    print("浏览器验收通过")
