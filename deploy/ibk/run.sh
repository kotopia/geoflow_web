#!/bin/sh
set -eu
# No published ports, host mounts, host secrets, or container stdout logging.
exec /usr/bin/podman run --rm --pull=never --log-driver=none --interactive \
    --timeout=245 --shm-size=256m --memory=1g --pids-limit=256 \
    localhost/geoflow-ibk:"${GEOFLOW_IBK_IMAGE_TAG:?}" "$@"
