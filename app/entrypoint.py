#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""奇安信 VPN（QianxinVPN）容器客户端

客户端在启动时检查 TUN 设备权限，启动 vpncore 并连接 VPN。
认证成功后，客户端通过容器的 1080 端口提供 SOCKS5 代理服务，
定期报告连接状态和流量。连接中断时，客户端退出。

环境变量：
    VPN_HOST   VPN 服务器地址，必填。
    VPN_PORT   VPN 服务器端口，默认为 443。
    VPN_USER   登录用户名，必填。
    VPN_PASS   登录密码。交互模式下可在启动时输入。
"""
import fcntl
import json
import os
import platform
import signal
import socket
import struct
import subprocess
import sys
import time
import urllib.request
import urllib.error
import urllib.parse

CORE = "http://127.0.0.1:36000/_inner/vpnservice"
PKG_NAME = "com.legendsec.vpnclient.linux_amd64"
CLIENT_VERSION = "1.2.1.463"
ARCH = os.uname().machine  # x86_64 / aarch64


def log(msg):
    print(f"[qianxinvpn] {msg}", flush=True)


def die(msg):
    log(f"错误: {msg}")
    sys.exit(1)


# ---------- HTTP ----------
def http_get(url, timeout=10):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except urllib.error.URLError as e:
        return 0, str(e)


def http_post_json(url, obj, timeout=20):
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", "replace")
            return r.status, try_json(body), body
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        return e.code, try_json(body), body
    except urllib.error.URLError as e:
        return 0, None, str(e)


def try_json(text):
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def get_proxy_port():
    _, body = http_get(f"{CORE}?method=ping", timeout=5)
    d = try_json(body or "")
    try:
        return d["result"]["proxy_port"]
    except (TypeError, KeyError):
        return None


def mac_addr():
    try:
        with open("/sys/class/net/eth0/address") as f:
            return f.read().strip().upper().replace(":", "-")
    except Exception:
        return "02-00-00-00-00-00"


# ---------- 进程管理 ----------
def check_tun():
    # Linux TUNSETIFF: 让内核分配临时接口名,关闭 fd 即释放非持久接口。
    TUNSETIFF = 0x400454CA
    IFF_TUN, IFF_NO_PI = 0x0001, 0x1000
    try:
        with open("/dev/net/tun", "r+b", buffering=0) as tun:
            fcntl.ioctl(tun, TUNSETIFF, struct.pack("16sH22x", b"", IFF_TUN | IFF_NO_PI))
    except OSError as exc:
        die(f"无法创建 TUN 接口 ({exc}), 请检查宿主机 /dev/net/tun 并在 docker run 中添加 "
            "--device /dev/net/tun --cap-add NET_ADMIN")


def start_services():
    """启动 vpncore(容器内 root,无需 vpnservice 守护)"""
    subprocess.Popen(["/usr/sbin/vpncore"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    # 等 36000 就绪
    for _ in range(30):
        time.sleep(0.5)
        if get_proxy_port():
            log(f"vpncore 已启动 (arch={ARCH})")
            return True
    return False


# ---------- 登录(与官方 GUI 相同的协议链) ----------
def login(host, port, user, pw, verbose=False):
    proxy = get_proxy_port()
    if not proxy:
        return False, "vpncore 未就绪"
    hub = f"http://127.0.0.1:{proxy}"
    # 旧版(<=386) vpncore 认证协议明文透传密码,无需客户端加密。
    enc_pw = pw

    # 1. portal
    _, d, raw = http_post_json(f"{hub}/_inner/message/sac_get_portal",
                               {"vpn_host": host, "vpn_port": port,
                                "vpn_timeout_conn": 60, "vpn_timeout_data": 30,
                                "package_name": PKG_NAME,
                                "client_version": CLIENT_VERSION})
    try:
        vpn_ip = d["vpn_ip"] or host
        svr = d["data"]["authsvrs"][0]
        auth_id, sub_id, sub_type = (int(svr["auth_id"]), int(svr["auth_sub_id"]),
                                     int(svr["auth_sub_type"]))
    except (TypeError, KeyError, IndexError, ValueError):
        return False, f"portal 失败: {raw[:200]}"

    # 2. 固定服务器
    http_post_json(f"{hub}/_inner/control/session_set_vpn",
                   {"vpn_host": host, "vpn_port": port,
                    "vpn_sni": host, "hostname": host})

    # 3. sac_auth
    auth_body = {
        "auth_id": auth_id, "auth_sub_id": sub_id, "auth_sub_type": sub_type,
        "auth_sub_uname": "", "auth_cert_base64": user, "auth_cert_type": "RSA",
        "emark": "", "password": enc_pw, "qrcode_flag": 0, "qrcode_token": "",
        "ticket": "", "username": user, "verify_code": enc_pw,
        "vpn_host": host, "vpn_port": str(port),
        "device_info": {
            "antivirus": 1, "devid": "", "imei": "", "manufacturer": "",
            "model": ARCH, "name": socket.gethostname() or "localhost",
            "os": "Linux", "os_version": platform.release() or "unknown",
            "package_name": PKG_NAME, "product": "", "rooted": 0, "serial": "",
            "wifi_address": [mac_addr()],
        },
    }
    _, d, raw = http_post_json(f"{hub}/_inner/message/sac_auth", auth_body, timeout=30)
    if d is None or str(d.get("errcode", "")) != "0":
        err = (d or {}).get("errmsg", raw[:200])
        return False, f"认证失败: [{(d or {}).get('errcode', '?')}] {err}"
    ticket = (d.get("data") or {}).get("ticket", "")
    if verbose:
        log(f"认证成功 ticket={str(ticket)[:16]}...")

    # 4. userdata
    http_post_json(f"{hub}/_inner/message/sac_get_userdata",
                   {"vpn_host": host, "vpn_port": str(port), "ticket": ticket,
                    "username": user, "hostbinds": [mac_addr()]}, timeout=30)

    # 5. 建隧道
    url = (f"{CORE}?method=login&host={vpn_ip}&port={port}&auth="
           f"&user={urllib.parse.quote(user)}&pass={urllib.parse.quote(pw)}"
           f"&ticket={urllib.parse.quote(ticket)}")
    _, raw = http_get(url, timeout=30)
    d = try_json(raw)
    err = (d or {}).get("error", {})
    if str(err.get("code", "0")) not in ("0", ""):
        return False, f"隧道建立失败: [{err.get('code')}] {err.get('message')}"

    # 6. 等 online
    for _ in range(15):
        time.sleep(1)
        _, body = http_get(f"{CORE}?method=status", timeout=5)
        sd = try_json(body or "")
        if sd and sd.get("result", {}).get("status") == "online":
            return True, sd["result"]
    return True, None  # 认证过但隧道慢


def print_status(r):
    t = r.get("tunnel_nc", {})
    up = int(t.get("flow_up_bytes", 0)) / 1024
    down = int(t.get("flow_down_bytes", 0)) / 1024
    log(f"已连接 ✓ 隧道IP={t.get('ip')} 流量 ↑{up:.1f}KiB ↓{down:.1f}KiB")


def main():
    host = os.environ.get("VPN_HOST")
    port = int(os.environ.get("VPN_PORT", "443"))
    user = os.environ.get("VPN_USER")
    pw = os.environ.get("VPN_PASS")

    if not host or not user:
        die("需要环境变量 VPN_HOST / VPN_USER")
    check_tun()
    if not pw:
        import getpass
        pw = getpass.getpass(f"[qianxinvpn] 请输入 {user} 的登录密码：")

    if not start_services():
        die("vpncore 启动失败")

    ok, result = login(host, port, user, pw)
    if not ok:
        die(result)

    if result:
        print_status(result)
    else:
        log("认证通过,隧道建立中...")

    # 启动 1080 → 37915 SOCKS5 转发(vpncore 的代理端口)
    proxy = get_proxy_port()
    if not proxy:
        die("获取代理端口失败,vpncore 状态异常")
    subprocess.Popen(["socat", "TCP-LISTEN:1080,fork,reuseaddr",
                      f"TCP:127.0.0.1:{proxy}"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    log(f"SOCKS5 代理已就绪: 容器 1080 端口(映射到 {proxy})")
    log("前台保活中,Ctrl+C 退出")

    # 保活: 周期状态 + 断线自动退出(让 docker restart 策略接管)
    def on_term(signum, frame):
        log("收到退出信号,断开 VPN")
        http_get(f"{CORE}?method=logout", timeout=5)
        sys.exit(0)

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)

    last_online = True
    while True:
        time.sleep(30)
        _, body = http_get(f"{CORE}?method=status", timeout=5)
        sd = try_json(body or "")
        online = bool(sd and sd.get("result", {}).get("status") == "online")
        if online != last_online:
            log(f"状态变化: {'online' if online else 'offline(将退出供重启)'}")
            if not online:
                sys.exit(1)  # 退出让 docker --restart 重新拉起重新登录
            last_online = online
        if online:
            print_status(sd["result"])


if __name__ == "__main__":
    main()
