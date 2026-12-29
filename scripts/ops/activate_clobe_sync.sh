#!/usr/bin/env bash
# Run after tenant migration verification, once per approved rollout.
set -euo pipefail
umask 077
service=geoflow-stabilized.service
user=$(systemctl show "$service" -p User --value)
root=$(systemctl show "$service" -p WorkingDirectory --value)
[[ "$root" == "$PWD" && "$root" =~ ^/[a-zA-Z0-9._/-]+$ && "$user" =~ ^[a-zA-Z_][a-zA-Z_0-9-]*$ ]]
[[ "$(id -u "$user")" != 0 && -x "$root/.venv/bin/python" ]]
unit=/etc/systemd/system/geoflow-clobe-sync
config=/etc/geoflow-clobe-sync.conf
for file in "$unit.timer" "$unit.service" "$config"; do
  if sudo -n test -e "$file" || sudo -n test -L "$file"; then
    echo clobe_sync_existing_installation=yes
    exit 1
  fi
done
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
sed -e "s|@ROOT@|$root|g" -e "s|@USER@|$user|g" deploy/systemd/geoflow-clobe-sync.service > "$tmp/geoflow-clobe-sync.service"
cp deploy/systemd/geoflow-clobe-sync.timer "$tmp/"
# Only a digest of the approved tenant, organization and registration number.
cat > "$tmp/config" <<'CFG'
GEOFLOW_CLOBE_SCOPE=74d2cabccdd1c9951b29cb2c3223f866efdf83ba23fd7fe25c4890d8402751da
GEOFLOW_CLOBE_SINCE=2026-12-01
CFG
systemd-analyze verify "$tmp/geoflow-clobe-sync.service" "$tmp/geoflow-clobe-sync.timer"
rollback() {
  sudo -n systemctl disable --now geoflow-clobe-sync.timer || true
  sudo -n rm -f "$unit.timer" "$unit.service" "$config"
  sudo -n systemctl daemon-reload
}
trap rollback ERR
sudo -n install -m 0600 "$tmp/config" "$config"
sudo -n install -m 0644 "$tmp/geoflow-clobe-sync.service" "$unit.service"
sudo -n install -m 0644 "$tmp/geoflow-clobe-sync.timer" "$unit.timer"
sudo -n systemctl daemon-reload
sudo -n systemctl enable geoflow-clobe-sync.timer
sudo -n systemctl start geoflow-clobe-sync.timer
sudo -n systemctl is-active --quiet geoflow-clobe-sync.timer
trap - ERR
echo clobe_sync_timer=active
# Timer and web deployment survive a transient OAuth/remote failure.
if sudo -n systemctl start geoflow-clobe-sync.service; then
  echo clobe_initial_sync=complete
else
  echo clobe_initial_sync=needs_review
fi
