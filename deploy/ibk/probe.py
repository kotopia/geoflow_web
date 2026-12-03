"""Run a public readiness check or one IBK inquiry inside the isolated browser container."""
from pathlib import Path
import json
import re
import socket
import subprocess
import time
import sys

from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

from ibk_collector import URL, InquiryFailure, check_credentials, collect, prepare_inquiry

# Run normal desktop autostart entries in the same private session as Chromium.
desktop = subprocess.Popen(["xfce4-session"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
ready = subprocess.run(["gdbus", "wait", "--session", "--timeout", "20", "org.xfce.SessionManager"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
if ready.returncode or desktop.poll() is not None:
    sys.exit("IBK desktop session unavailable")
if not sys.argv[1:]:
    print("XFCE user session ready", flush=True)

manager = subprocess.Popen(
    ["/opt/interezen/ipinside/LWSManager", "-i"],
    cwd="/opt/interezen/ipinside",
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
for _ in range(50):
    try:
        with socket.create_connection(("127.0.0.1", 21300), timeout=0.3):
            break
    except OSError:
        time.sleep(0.2)
else:
    sys.exit(f"IBK agent listener unavailable (manager status {manager.poll()})")

if not sys.argv[1:]:
    print("IPinside listener ready", flush=True)
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=False, chromium_sandbox=True)
    try:
        if not sys.argv[1:]:
            print("Chromium started", flush=True)
        page = browser.new_page(service_workers="block")
        if sys.argv[1:] == ["collect"]:
            credentials = json.load(sys.stdin)
            check_credentials(*credentials)
            print(json.dumps(collect(page, *credentials, agent=True)))
        elif not sys.argv[1:]:
            def report_response(response):
                path = urlsplit(response.url).path
                if path.endswith(("/jquery-1.9.1.js", "/common.js", "/IPinside_v6.js")):
                    print("Public script", urlsplit(response.url).hostname, path.rsplit("/", 1)[-1],
                          response.status, response.headers.get("content-type", ""), flush=True)
                if urlsplit(response.url).netloc == "127.0.0.1:14440":
                    print("NOS local HTTP", response.status, flush=True)
                if response.url == URL:
                    print(f"IBK public document HTTP {response.status}", flush=True)
                if response.url.startswith("https://127.0.0.1:21300/"):
                    print(f"IBK local agent HTTP {response.status}", flush=True)

            page.on("request", lambda req: print("IBK local agent request started", flush=True)
                    if req.url.startswith("https://127.0.0.1:21300/") else None)
            page.on("response", report_response)
            def report_failure(req):
                path = urlsplit(req.url).path
                if path.endswith(("/jquery-1.9.1.js", "/common.js", "/IPinside_v6.js")):
                    print("Failed public script", urlsplit(req.url).hostname, path.rsplit("/", 1)[-1],
                          (req.failure or "")[:50], flush=True)
                if req.url == URL or urlsplit(req.url).hostname == "127.0.0.1":
                    category = "bank page" if req.url == URL else f"local agent {urlsplit(req.url).port}"
                    error = re.search(r"net::ERR_[A-Z_]+", req.failure or "")
                    print(category, error.group() if error else "request failed", flush=True)

            page.on("requestfailed", report_failure)
            page.on("pageerror", lambda error: print("Page script error:", type(error).__name__,
                    str(error).split("\n")[0][:120], flush=True))
            page.on("crash", lambda _: print("Chromium page crashed", flush=True))
            prepare_inquiry(page, agent=True)
            print("IBK agent recognized and public form ready")
        else:
            sys.exit("unknown IBK command")
    except InquiryFailure as exc:
        if not sys.argv[1:] and not page.is_closed():
            processes = subprocess.run(["ps", "-eo", "comm="], capture_output=True, text=True, check=True)
            for name in ("nosintgdmn", "nosmain"):
                print("Vendor process", name, "running:", name in processes.stdout.split(), flush=True)
            print("NOS kernel component unavailable:", Path(
                "/usr/local/nProtect/nProtect Online Security V1/NOS/notFoundKernel"
            ).is_dir(), flush=True)
            print("Bank inquiry document:", page.url == URL, flush=True)
            print("Public account field:", page.locator("#in_cus_acn").count(), flush=True)
            print("Official agent script:", page.locator('script[src*="/interezen/"]').count(), flush=True)
            address = urlsplit(page.url)
            if address.hostname == "kiup.ibk.co.kr":
                print("Bank page path:", address.path, flush=True)
                print("Bank page title:", page.title()[:120], flush=True)
                if address.path == "/uib/jsp/common/install_vp.jsp":
                    product = parse_qs(address.query).get("P_name", [""])[0].lower()
                    if re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", product):
                        print("Bank requested installer:", product, flush=True)
                    for row in page.locator("table tr").all_inner_texts():
                        for name in ("IPinside", "nProtect", "TouchEn", "Veraport", "Delfino"):
                            if name.lower() in row.lower() and re.search(r"미설치|설치 필요|설치되지", row):
                                print("Bank marks product missing:", name, flush=True)
                # Only classify the public response, never emit its body or session data.
                content = page.locator("body").inner_text(timeout=5000)
                for message in ("해외", "접속이 제한", "서비스 이용", "설치", "접근이 제한", "오류"):
                    if message in content:
                        print("Public notice contains:", message, flush=True)
        if sys.argv[1:] == ["collect"]:
            # InquiryFailure contains only a predefined status in the collector.
            print(json.dumps({"status": str(exc)}))
            sys.exit(4)
        sys.exit(str(exc))
    finally:
        browser.close()
