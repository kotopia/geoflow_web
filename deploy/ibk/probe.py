"""Exercise IBK's public form with the packaged agent and no account credentials."""
import subprocess
import sys

from playwright.sync_api import sync_playwright

from ibk_collector import InquiryFailure, prepare_inquiry

subprocess.Popen(
    ["/opt/interezen/ipinside/LWSDaemon"],
    cwd="/opt/interezen/ipinside",
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(chromium_sandbox=True)
    try:
        prepare_inquiry(browser.new_page(service_workers="block"), agent=True)
    except InquiryFailure as exc:
        sys.exit(str(exc))
    finally:
        browser.close()
print("IBK agent recognized and public form ready")
