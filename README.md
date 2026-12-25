# QianxinVPN-docker — QianxinVPN(奇安信 VPN)容器化客户端

把 QianxinVPN 官方客户端封装成 Docker 镜像。
一条命令启动 + 自动完成密码认证,容器对外暴露 **1080 SOCKS5 代理**。

支持 **x86_64 / arm64** 双架构

## 二进制来源与信任

官方安装包缓存于仓库 `vendor/` 目录并提交入库,避免官方下架旧版本后无法构建。
缓存由 `scripts/fetch-vendor.sh` 在**构建前于主机侧**从奇安信官方应用商店
(<https://appstore.qianxin.com/app/download>)下载并校验 SHA256 生成;
Docker 构建时再次校验后通过 apt 安装其中的 deb,构建期不下载客户端。

| 架构 | 官方版本 | FILE_ID | 安装包 SHA256 |
|---|---|---|---|
| amd64 | 1.2.1.386 | 1047 | `d4cb3fcedc1d61ea0ccae362f0d908c8092e916496b559c6e149b25519d44162` |
| arm64 | 1.2.1.376 | 1046 | `1e47c16a48425d02289ed898a0e0e0b211837245127fd8222302a254e57f44a4` |

## 构建

```bash
cd QianxinVPN-docker

# 构建前准备官方安装包(主机侧,已缓存且校验通过则跳过下载)
sh scripts/fetch-vendor.sh

# 双架构构建(需要 buildx;多平台必须 --push 到 registry,--load 仅支持单平台)
docker buildx build --platform linux/amd64,linux/arm64 -t <registry>/qianxinvpn-docker:latest --push .

# 只构建本机架构
docker build -t qianxinvpn-docker:latest .
```

## 运行

即使只使用 SOCKS5 代理,也需要宿主机提供 `/dev/net/tun` 并授予容器 `NET_ADMIN`。
启动时会尝试创建临时 TUN 接口并立即释放,失败则在输入密码和连接 VPN 前报错退出。
运行时请带 `--init`:容器 PID 1 是 Python 启动器,不会回收孤儿子进程,
需要 Docker 注入 init 进程来收割僵尸进程并转发退出信号。

### 一次性启动(前台)

```bash
docker run --rm -it \
  --init \
  --device /dev/net/tun --cap-add NET_ADMIN \
  -e VPN_HOST=your_vpn_host \
  -e VPN_PORT=your_vpn_port \
  -e VPN_USER=your_vpn_user \
  -e VPN_PASS='your_vpn_password' \
  -p 1080:1080 \
  qianxinvpn-docker:latest
```

### 交互输密码(不把密码写进环境变量)

```bash
docker run --rm -it \
  --init \
  --device /dev/net/tun --cap-add NET_ADMIN \
  -e VPN_HOST=your_vpn_host \
  -e VPN_USER=your_vpn_user \
  -p 1080:1080 \
  qianxinvpn-docker:latest
# 容器内会提示输入密码
```

### 后台常驻 + 断线自动重连

```bash
docker run -d --name qianxinvpn-docker --restart=on-failure \
  --init \
  --device /dev/net/tun --cap-add NET_ADMIN \
  -e VPN_HOST=your_vpn_host \
  -e VPN_USER=your_vpn_user \
  -e VPN_PASS='your_vpn_password' \
  -p 1080:1080 \
  qianxinvpn-docker:latest
```

> `-it` 交互模式提示重输(最多 3 次);纯后台模式用 `VPN_PASS` 原值重试一次,
> 配合 `--restart=on-failure` 兜底。后台模式请尽量保证 `VPN_PASS` 在启动时刻有效。

## 使用 SOCKS5 代理

```bash
# 测试
curl --socks5 127.0.0.1:1080 http://10.211.1.8/

# git
git config --global http.proxy socks5://127.0.0.1:1080

# ssh(编辑 ~/.ssh/config)
#   Host *.internal.example.com
#       ProxyCommand nc -X 5 -x 127.0.0.1:1080 %h %p
```

## 环境变量

| 变量 | 必填 | 说明 |
|---|---|---|
| `VPN_HOST` | ✅ | VPN 服务器地址 |
| `VPN_PORT` | ⬜ | 端口,默认 443 |
| `VPN_USER` | ✅ | 用户名 |
| `VPN_PASS` | ⬜ | 密码(如启用动态口令需拼接动态码);留空则交互输入 |

## 目录结构

```
QianxinVPN-docker/
├── Dockerfile          # 双架构构建(debian:13-slim,安装 vendor/ 缓存的官方客户端)
├── scripts/
│   └── fetch-vendor.sh # 构建前主机侧运行:官方安装包下载 + SHA256 校验 + 缓存
├── vendor/             # 官方安装包缓存
└── app/
    └── entrypoint.py   # 启动器
```
