#!/usr/bin/env bash
# Run only as the deployment operator. No OAuth, company data or DB access.
set -euo pipefail
umask 077
service=geoflow-stabilized.service
user=$(systemctl show "$service" -p User --value)
[[ -n "$user" && "$(id -u "$user")" != 0 ]] || exit 1
root=/opt/geoflow-clobe
home=/var/lib/geoflow-clobe
drop=/etc/systemd/system/$service.d
for path in "$root" "$home" "$drop/clobe.conf"; do
  if sudo -n test -e "$path" || sudo -n test -L "$path"; then
    echo clobe_existing_setup_requires_review=yes
    exit 1
  fi
done
version=0.180.0
arch=$(uname -m)
case "$arch" in x86_64|aarch64) ;; *) exit 1 ;; esac
name=codex-$arch-unknown-linux-musl
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
fetch() {
  curl --proto '=https' --proto-redir '=https' -fsSL --max-time 150 --retry 2 "$1" -o "$2"
}
tag=rust-v$version
fetch "https://api.github.com/repos/openai/codex/releases/tags/$tag" release.json
digest=$(python3 - "$name.tar.gz" "$tag" <<'PY'
import json, sys
release = json.load(open("release.json"))
if release["tag_name"] != sys.argv[2] or release["draft"] or release["prerelease"]:
    sys.exit("invalid_codex_release")
asset, = [x for x in release["assets"] if x["name"] == sys.argv[1]]
print(asset["digest"])
PY
)
[[ "$digest" =~ ^sha256:[a-f0-9]{64}$ ]]
fetch "https://github.com/openai/codex/releases/download/$tag/$name.tar.gz" codex.tar.gz
echo "${digest#sha256:}  codex.tar.gz" | sha256sum --check -
tar -xzOf codex.tar.gz -- "$name" > codex
chmod 700 codex
[[ "$(env -i PATH=/usr/bin:/bin HOME="$work" CODEX_HOME="$work" ./codex --version)" == "codex-cli $version" ]]
cat > config.toml <<'TOML'
mcp_oauth_credentials_store = "file"
mcp_oauth_callback_port = 52768
[mcp_servers.clobe]
url = "https://api.clobe.ai/mcp"
enabled_tools = ["get_my_context", "get_labels", "get_labeled_transactions", "get_tax_invoices", "preview_tax_invoice_bank_links"]
TOML
printf '[Service]\nEnvironment=GEOFLOW_CLOBE_CLI=%s/codex\nEnvironment=GEOFLOW_CLOBE_HOME=%s\n' "$root" "$home" > clobe.conf
cleanup_failed_setup() {
  if [[ "${drop_created:-}" == yes ]]; then
    sudo -n rm -f "$drop/clobe.conf"
    sudo -n systemctl daemon-reload
  fi
  if [[ "${home_created:-}" == yes ]]; then
    sudo -n mv -T "$home" "$home.failed.$$"
  fi
  sudo -n rm -f "$root/codex"
  sudo -n rmdir "$root"
}
sudo -n mkdir -m 0755 "$root"
trap 'cleanup_failed_setup' ERR
sudo -n install -m 0755 codex "$root/codex"
sudo -n mkdir -m 0700 "$home"
home_created=yes
sudo -n install -m 0600 -o "$user" config.toml "$home/config.toml"
sudo -n chown "$user" "$home"
cd /
sudo -n -u "$user" env -i PATH=/usr/bin:/bin HOME="$home" CODEX_HOME="$home" "$root/codex" mcp get clobe >/dev/null
sudo -n mkdir -p "$drop"
sudo -n install -m 0644 "$work/clobe.conf" "$drop/clobe.conf"
drop_created=yes
sudo -n systemctl daemon-reload
trap - ERR
echo "clobe_cli=$version clobe_profile=ready oauth=not_started"
