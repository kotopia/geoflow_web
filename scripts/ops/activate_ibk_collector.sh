#!/usr/bin/env bash
# Invoked on the reviewed production host inside the existing release workflow.
set -euo pipefail
umask 077
repo=$1
db_name=$2
web=geoflow-stabilized.service
python="$repo/.venv/bin/python"
worker_user=$(systemctl show "$web" -p User --value)
test -n "$worker_user" && test "$worker_user" != root
worker_group=$(id -gn "$worker_user")
group_id=$("$python" "$repo/manage.py" activate_ibk_collection --database-name "$db_name")
[[ $group_id =~ ^[0-9a-f-]{36}$ ]]
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# Browser dependencies belong to the IBK worker. The web interpreter remains unchanged.
runtime=/var/lib/geoflow-ibk
sudo -n install -d -m 0700 -o "$worker_user" -g "$worker_group" "$runtime"
as_worker=(sudo -n -H -u "$worker_user" env "PYTHONPATH=$runtime/packages" "PLAYWRIGHT_BROWSERS_PATH=$runtime/browsers")
"${as_worker[@]}" "$python" -m pip install --disable-pip-version-check --upgrade --target "$runtime/packages" 'playwright==1.55.0'
sudo -n apt-get update -qq
sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 libcups2 libdrm2 \
    libxkbcommon0 libxcomposite1 libxdamage1 libxfixes3 libxrandr2 libgbm1 \
    libasound2 libx11-xcb1 libxshmfence1 libglib2.0-0 libdbus-1-3 libcairo2 libpango-1.0-0
"${as_worker[@]}" "$python" -m playwright install chromium
"${as_worker[@]}" "$python" - <<'PY'
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    browser = p.chromium.launch(chromium_sandbox=True)
    page = browser.new_page()
    page.goto("https://kiup.ibk.co.kr/uib/jsp/guest/qcs/qcs10/qcs1010/PQCS101000_i.jsp", wait_until="domcontentloaded")
    assert page.locator("#in_cus_acn").count() == 1
    browser.close()
PY

private=/etc/geoflow/ibk-collector.env
sudo -n test -d /etc/geoflow || sudo -n install -d -m 0755 /etc/geoflow
if ! sudo -n test -e "$private"; then
    "$python" - "$group_id" > "$work/ibk.env" <<'PY'
import sys
from cryptography.fernet import Fernet
print("GEOFLOW_IBK_GROUP_ID=" + sys.argv[1])
print("GEOFLOW_IBK_KEY=" + Fernet.generate_key().decode())
PY
    sudo -n install -m 0600 "$work/ibk.env" "$private"
fi
sudo -n grep -Fxq "GEOFLOW_IBK_GROUP_ID=$group_id" "$private"
printf '[Service]\nEnvironmentFile=%s\n' "$private" > "$work/web.conf"
sudo -n install -d -m 0755 "/etc/systemd/system/$web.d"
sudo -n install -m 0644 "$work/web.conf" "/etc/systemd/system/$web.d/ibk.conf"
sed -e "s|^User=.*|User=$worker_user|" -e "s|^Group=.*|Group=$worker_group|" \
    -e "s|^WorkingDirectory=.*|WorkingDirectory=$repo|" \
    -e "s|^EnvironmentFile=.*|EnvironmentFile=$private|" \
    -e "/^ExecStart=/i Environment=PYTHONPATH=$runtime/packages" \
    -e "/^ExecStart=/i Environment=PLAYWRIGHT_BROWSERS_PATH=$runtime/browsers" \
    -e "s|^ExecStart=.*|ExecStart=$python $repo/manage.py collect_ibk_transactions|" \
    "$repo/deploy/systemd/geoflow-ibk-collector.service.example" > "$work/worker.service"
sudo -n install -m 0644 "$work/worker.service" /etc/systemd/system/geoflow-ibk-collector.service
sudo -n install -m 0644 "$repo/deploy/systemd/geoflow-ibk-collector.timer.example" /etc/systemd/system/geoflow-ibk-collector.timer
sudo -n systemctl daemon-reload
sudo -n systemctl start geoflow-ibk-collector.service
sudo -n systemctl enable --now geoflow-ibk-collector.timer
systemctl is-active --quiet geoflow-ibk-collector.timer
echo 'finance_ibk_worker_activation=verified'
