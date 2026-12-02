#!/bin/sh
set -eu
/etc/init.d/nosintgdmn start </dev/null >/dev/null 2>&1
cd /opt/interezen/ipinside
# The package starts this service at boot and LWSManager in the browser user's session.
./LWSDaemon </dev/null >/dev/null 2>&1 &
export HOME=/home/pwuser USER=pwuser LOGNAME=pwuser
exec setpriv --reuid=pwuser --regid=pwuser --init-groups python /opt/geoflow/probe.py "$@"
