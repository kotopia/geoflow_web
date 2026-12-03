FROM mcr.microsoft.com/playwright/python:v1.55.0-jammy
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates curl dbus-x11 xauth x11-utils xvfb xfce4-session xfwm4 xfce4-panel libglib2.0-bin ethtool iproute2 policykit-1 libnss3-tools net-tools \
    && mkdir -p /home/pwuser/.pki/nssdb \
    && certutil -N --empty-password -d sql:/home/pwuser/.pki/nssdb \
    && curl -fsS --connect-timeout 10 --max-time 45 --retry 2 --proto '=https' https://kiup.ibk.co.kr/IBK/uib/sw/interezen/agent/IPinside-LWS.x86_64.deb -o /tmp/ipinside.deb \
    && echo 'e0f1ed5ebd500dd94796ce68b2287525c44ebe5a069af111056cafe45f400c12  /tmp/ipinside.deb' | sha256sum -c - \
    && dpkg-deb -x /tmp/ipinside.deb / \
    && ldconfig \
    && certutil -A -d sql:/home/pwuser/.pki/nssdb -n 'Interezen CA' -t 'CP,CP,' -i /opt/interezen/ipinside/interezen.opt \
    && certutil -L -d sql:/home/pwuser/.pki/nssdb -n 'Interezen CA' >/dev/null \
    && chown -R pwuser:pwuser /home/pwuser/.pki \
    && rm -f /tmp/ipinside.deb && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir playwright==1.55.0
RUN curl -fsS --connect-timeout 10 --max-time 90 --retry 2 --proto '=https' \
      https://supdate.nprotect.net/nprotect/nos_service/linux/setup/nprotect-online-security-1.0-1.x64.deb -o /tmp/nos.deb \
    && echo 'ea984973ca54f508c0a7e40389c12233e45b95104c26ee8908582d8dcaa299f6  /tmp/nos.deb' | sha256sum -c - \
    && DEBIAN_FRONTEND=noninteractive dpkg -i /tmp/nos.deb \
    && rm /tmp/nos.deb
COPY geoflow_ops/services/ibk_collector.py deploy/ibk/probe.py deploy/ibk/entrypoint.sh /opt/geoflow/
WORKDIR /opt/geoflow
ENTRYPOINT ["sh","/opt/geoflow/entrypoint.sh"]
