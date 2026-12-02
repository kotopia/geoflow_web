FROM mcr.microsoft.com/playwright/python:v1.55.0-jammy
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates curl sudo lsb-release libnss3-tools desktop-file-utils \
    && mkdir -p /home/pwuser/.pki/nssdb /etc/xdg/autostart \
    && certutil -N --empty-password -d sql:/home/pwuser/.pki/nssdb \
    && curl -fsS --connect-timeout 10 --max-time 45 --retry 2 --proto '=https' https://kiup.ibk.co.kr/IBK/uib/sw/interezen/agent/IPinside-LWS.x86_64.deb -o /tmp/ipinside.deb \
    && echo 'e0f1ed5ebd500dd94796ce68b2287525c44ebe5a069af111056cafe45f400c12  /tmp/ipinside.deb' | sha256sum -c - \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends /tmp/ipinside.deb \
    && certutil -L -d sql:/home/pwuser/.pki/nssdb -n 'Interezen CA' >/dev/null \
    && chown -R pwuser:pwuser /home/pwuser/.pki \
    && rm -f /tmp/ipinside.deb && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir playwright==1.55.0
COPY geoflow_ops/services/ibk_collector.py deploy/ibk/probe.py /opt/geoflow/
USER pwuser
WORKDIR /opt/geoflow
ENTRYPOINT ["python","probe.py"]
