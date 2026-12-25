FROM debian:13-slim

# 安装包缓存于 vendor/(构建前主机侧运行 scripts/fetch-vendor.sh 生成)。
# 构建时校验 SHA256 并用 apt 安装官方 deb,不访问网络下载客户端。
COPY vendor/ /tmp/vendor/
RUN export DEBIAN_FRONTEND=noninteractive \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        python3 \
        libstdc++6 \
        socat \
        iproute2 \
        net-tools \
        ca-certificates \
    && ARCH=$(dpkg --print-architecture) \
    && case "$ARCH" in \
        amd64) SHA=d4cb3fcedc1d61ea0ccae362f0d908c8092e916496b559c6e149b25519d44162 ;; \
        arm64) SHA=1e47c16a48425d02289ed898a0e0e0b211837245127fd8222302a254e57f44a4 ;; \
        *) echo "unsupported arch: $ARCH" >&2; exit 1 ;; \
    esac \
    && PKG=/tmp/vendor/qianxinvpn-$ARCH.tar.gz \
    && echo "$SHA  $PKG" | sha256sum -c - \
    && tar -xzf "$PKG" -C /tmp/vendor --wildcards '*/vpn-client*.deb' \
    && DEB=$(find /tmp/vendor -name 'vpn-client*.deb' | head -n1) \
    && test -n "$DEB" \
    && apt-get install -y --no-install-recommends "$DEB" \
    && test -x /usr/sbin/vpncore \
    && rm -rf /tmp/vendor \
    && rm -rf /var/lib/apt/lists/*

COPY app/entrypoint.py /opt/qianxinvpn/app/entrypoint.py

# 1080 = 对外 SOCKS5(socat 转发到 vpncore 的 37915)
EXPOSE 1080

# vpncore 控制端口存活即视为健康(未登录时也可响应 ping)
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python3 -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:36000/_inner/vpnservice?method=ping', timeout=4).status == 200 else 1)"

# 容器内 vpncore 需要 root 运行(default),创建 TUN 必须传入:
#   --device /dev/net/tun --cap-add NET_ADMIN
ENTRYPOINT ["python3", "/opt/qianxinvpn/app/entrypoint.py"]
