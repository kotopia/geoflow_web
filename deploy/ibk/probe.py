"""Run a public readiness check or one IBK inquiry inside the isolated browser container."""
import json
import subprocess
import sys

from playwright.sync_api import sync_playwright

from ibk_collector import InquiryFailure, check_credentials, collect, prepare_inquiry

subprocess.Popen(
    ["/opt/interezen/ipinside/LWSDaemon"],
    cwd="/opt/interezen/ipinside",
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(chromium_sandbox=True)
    try:
        page = browser.new_page(service_workers="block")
        if sys.argv[1:] == ["collect"]:
            credentials = json.load(sys.stdin)
            check_credentials(*credentials)
            print(json.dumps(collect(page, *credentials, agent=True)))
        elif not sys.argv[1:]:
            prepare_inquiry(page, agent=True)
            print("IBK agent recognized and public form ready")
        else:
            sys.exit("unknown IBK command")
    except InquiryFailure as exc:
        if sys.argv[1:] == ["collect"]:
            # InquiryFailure contains only a predefined status in the collector.
            print(json.dumps({"status": str(exc)}))
            sys.exit(4)
        sys.exit(str(exc))
    finally:
        browser.close()
