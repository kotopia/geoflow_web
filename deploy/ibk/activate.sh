#!/usr/bin/env bash
# Run on the approved production host after checking out the release.
set -euo pipefail
repo=$1
revision=$(git -C "$repo" rev-parse HEAD)
unit=geoflow-ibk-collector.service
worker=$(systemctl show "$unit" -p User --value)
[[ -n "$worker" && "$worker" != root ]]
[[ $(dpkg --print-architecture) == amd64 ]]
if ! command -v podman >/dev/null; then
    sudo -n apt-get update -qq
    sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove podman uidmap slirp4netns fuse-overlayfs
fi
runtime=/var/lib/geoflow-ibk/podman-run
sudo -n install -d -m 0700 -o "$worker" -g "$(id -gn "$worker")" "$runtime"
worker_uid=$(id -u "$worker")
user_manager="user@${worker_uid}.service"
bus="unix:path=/run/user/$worker_uid/bus"
sudo -n systemctl start "$user_manager"
as_worker=(sudo -n -H -u "$worker" env "XDG_RUNTIME_DIR=$runtime" "DBUS_SESSION_BUS_ADDRESS=$bus" "GEOFLOW_IBK_IMAGE_TAG=$revision")
"${as_worker[@]}" systemd-run --user --scope --quiet /usr/bin/true
[[ $("${as_worker[@]}" podman info --format '{{.Host.Security.Rootless}}') == true ]]
context=$(mktemp -d)
trap 'rm -rf -- "$context"' EXIT
mkdir -p "$context/deploy/ibk" "$context/geoflow_ops/services"
install -m 0644 "$repo"/deploy/ibk/{Dockerfile,probe.py,entrypoint.sh} "$context/deploy/ibk/"
install -m 0644 "$repo/geoflow_ops/services/ibk_collector.py" "$context/geoflow_ops/services/"
chmod 0755 "$context" "$context/deploy" "$context/deploy/ibk" "$context/geoflow_ops" "$context/geoflow_ops/services"
"${as_worker[@]}" podman build -f "$context/deploy/ibk/Dockerfile" -t "localhost/geoflow-ibk:$revision" "$context"
"${as_worker[@]}" /bin/sh "$repo/deploy/ibk/run.sh" </dev/null
# Switch future worker invocations only after a successful bank-owned readiness signal.
dir="/etc/systemd/system/$unit.d"
sudo -n install -d -m 0755 "$dir"
printf '[Unit]\nRequires=%s\nAfter=%s\n[Service]\nEnvironment=XDG_RUNTIME_DIR=%s\nEnvironment=DBUS_SESSION_BUS_ADDRESS=%s\nEnvironment=GEOFLOW_IBK_IMAGE_TAG=%s\n' \
    "$user_manager" "$user_manager" "$runtime" "$bus" "$revision" > "$context/dropin"
sudo -n install -m 0644 "$context/dropin" "$dir/30-ibk-container.new"
sudo -n mv "$dir/30-ibk-container.new" "$dir/30-ibk-container.conf"
sudo -n systemctl daemon-reload
