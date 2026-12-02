#!/bin/sh
set -eu
# Start the vendor service after the local display is available, as in its systemd unit.
if [ -z "${DISPLAY:-}" ]; then
    exec xvfb-run --auto-servernum --server-args="-screen 0 1280x800x24 -nolisten tcp" sh "$0" "$@"
fi
xauth_file=$(mktemp /tmp/geoflow-ibk-xauth.XXXXXX)
cp "$XAUTHORITY" "$xauth_file"
chown pwuser:pwuser "$xauth_file"
if [ "$#" -eq 0 ]; then
    for exe in "/usr/local/nProtect/nProtect Online Security V1/nosintgdmn" "/usr/local/nProtect/nProtect Online Security V1/NOS/nosmain"; do
        if [ -x "$exe" ]; then
            ldd "$exe" | awk '/not found/ {print "Missing vendor dependency:", $1}'
        fi
    done
fi
/etc/init.d/nosintgdmn start </dev/null >/dev/null 2>&1
cd /opt/interezen/ipinside
# The package starts this service at boot and LWSManager in the browser user's session.
./LWSDaemon </dev/null >/dev/null 2>&1 &
export HOME=/home/pwuser USER=pwuser LOGNAME=pwuser
export XAUTHORITY="$xauth_file"
exec setpriv --reuid=pwuser --regid=pwuser --init-groups dbus-run-session -- python /opt/geoflow/probe.py "$@"
