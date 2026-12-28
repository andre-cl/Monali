#!/usr/bin/env bash
# Arma el AppImage de Monali Lite (x86_64) en lite/target/paquetes.
# Sin linuxdeploy: el programa solo pide glibc y fontconfig, que ya trae cualquier escritorio.
# Las dos herramientas van con versión y huella fijas.
set -euo pipefail
cd "$(dirname "$0")/.."

cache=target/appimage
dir=$cache/AppDir
base=https://github.com/AppImage

bajar() { # url, sha256, destino
  if ! echo "$2  $3" | sha256sum --check --status 2>/dev/null; then
    curl --proto '=https' --fail --silent --show-error --location "$1" --output "$3"
    echo "$2  $3" | sha256sum --check --quiet
  fi
}

cargo build --release --locked -p monali-lite
rm -rf "$dir"
mkdir -p "$dir" target/paquetes
bajar "$base/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage" \
  ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0 "$cache/appimagetool"
bajar "$base/type2-runtime/releases/download/20251108/runtime-x86_64" \
  2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d "$cache/runtime"

install -Dm755 target/release/monali-lite "$dir/usr/bin/monali-lite"
install -Dm644 ../LICENSE ../NOTICE -t "$dir/usr/share/doc/monali-lite"
install -m644 app/monali-lite.desktop "$dir/monali-lite.desktop"
install -m644 ../frontend/public/icon-512.png "$dir/monali-lite.png"
ln -s usr/bin/monali-lite "$dir/AppRun"

version=$(sed -n 's/^version = "\(.*\)"/\1/p' Cargo.toml | head -1)
chmod +x "$cache/appimagetool"
# --appimage-extract-and-run: no necesita FUSE (tampoco en CI).
ARCH=x86_64 "$cache/appimagetool" --appimage-extract-and-run --no-appstream \
  --runtime-file "$cache/runtime" "$dir" "target/paquetes/monali-lite_${version}_x86_64.AppImage"
