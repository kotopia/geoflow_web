#!/bin/sh
set -eu
# Each container has its own display, accessible only over its local Unix socket.
export DISPLAY=:99
export XAUTHORITY=/home/pwuser/.ibk-xauthority
install -m 0600 -o pwuser -g pwuser /dev/null "$XAUTHORITY"
as_browser_user() {
    setpriv --reuid=pwuser --regid=pwuser --init-groups "$@"
}
cookie=$(mcookie)
printf 'add %s MIT-MAGIC-COOKIE-1 %s\n' "$DISPLAY" "$cookie" | as_browser_user xauth -q
unset cookie
as_browser_user Xvfb "$DISPLAY" -screen 0 1280x800x24 -nolisten tcp -auth "$XAUTHORITY" </dev/null >/dev/null 2>&1 &
display_pid=$!
attempt=0
until timeout 2 xdpyinfo >/dev/null 2>&1; do
    kill -0 "$display_pid" && [ "$attempt" -lt 10 ] || { echo 'IBK local display unavailable' >&2; exit 1; }
    attempt=$((attempt + 1))
    sleep 1
done
if [ "$#" -eq 0 ]; then
    echo "IBK private display ready" >&2
    for exe in "/usr/local/nProtect/nProtect Online Security V1/nosintgdmn" "/usr/local/nProtect/nProtect Online Security V1/NOS/nosmain"; do
        if [ -x "$exe" ]; then
            timeout -k 1 5 ldd "$exe" | awk '/not found/ {print "Missing vendor dependency:", $1}'
        fi
    done
fi
/etc/init.d/nosintgdmn start </dev/null >/dev/null 2>&1 &
cd /opt/interezen/ipinside
# The package starts this service at boot and LWSManager in the browser user's session.
./LWSDaemon </dev/null >/dev/null 2>&1 &
install -d -m 0700 -o pwuser -g pwuser /run/ibk-desktop
export XDG_RUNTIME_DIR=/run/ibk-desktop XDG_CURRENT_DESKTOP=XFCE XDG_SESSION_TYPE=x11
export HOME=/home/pwuser USER=pwuser LOGNAME=pwuser
if [ "$#" -eq 0 ]; then echo "IBK starting browser session" >&2; fi
exec timeout -k 3 225 setpriv --reuid=pwuser --regid=pwuser --init-groups dbus-run-session -- python /opt/geoflow/probe.py "$@"
