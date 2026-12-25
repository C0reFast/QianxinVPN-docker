#!/bin/sh
# 构建前在主机侧运行:从奇安信官方应用商店下载 QianxinVPN Linux 客户端,
# 校验 SHA256 后缓存到仓库 vendor/ 目录并提交入库,避免官方下架旧版本后
# 无法构建。需要主机有 curl 和 sha256sum。
#
#   sh scripts/fetch-vendor.sh            # 下载缺失的包
#   sh scripts/fetch-vendor.sh --force    # 忽略缓存重新下载校验
set -eu

BASE=https://appstore.qianxin.com
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
VENDOR="$ROOT/vendor"
FORCE=${1:-}

# amd64 使用 386 旧版:认证协议明文透传,启动器无需内置密码加密实现。
fetch() {
  arch=$1 file_id=$2 sha=$3
  pkg="$VENDOR/qianxinvpn-$arch.tar.gz"
  mkdir -p "$VENDOR"
  if [ "$FORCE" != "--force" ] && [ -f "$pkg" ] \
     && echo "$sha  $pkg" | sha256sum -c - >/dev/null 2>&1; then
    echo "$pkg: 缓存命中,校验通过"
    return
  fi
  echo "downloading $arch (file/$file_id)..."
  curl -fsSL --retry 3 "$BASE/file/download/$file_id" -o "$pkg.tmp"
  echo "$sha  $pkg.tmp" | sha256sum -c -
  mv "$pkg.tmp" "$pkg"
}

fetch amd64 1047 d4cb3fcedc1d61ea0ccae362f0d908c8092e916496b559c6e149b25519d44162
fetch arm64 1046 1e47c16a48425d02289ed898a0e0e0b211837245127fd8222302a254e57f44a4

echo "vendor packages ready in $VENDOR (请提交入库)"
