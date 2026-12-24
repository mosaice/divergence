#!/bin/sh
set -eu

# Install prebuilt `dv` binary from GitHub Releases with SHA256 verification.
# POSIX /bin/sh only (no bashisms).
#
# Environment variables:
#   DV_REPO         GitHub repo owner/name (default: mosaice/divergence)
#   DV_VERSION      Release version or "latest" (default: latest)
#   DV_INSTALL_DIR  Destination directory (default: $HOME/.local/bin)
#   DV_BASE_URL     Optional override base URL for offline/local testing

DV_REPO="${DV_REPO:-mosaice/divergence}"
DV_VERSION="${DV_VERSION:-latest}"
DV_INSTALL_DIR="${DV_INSTALL_DIR:-$HOME/.local/bin}"
DV_BASE_URL="${DV_BASE_URL:-}"

say() {
  printf '%s\n' "dv-install: $*"
}

die() {
  printf '%s\n' "dv-install: error: $*" >&2
  exit 1
}

detect_target() {
  os="$(uname -s)"
  arch="$(uname -m)"
  case "${os}:${arch}" in
    Darwin:arm64 | Darwin:aarch64)
      printf '%s\n' "aarch64-apple-darwin"
      ;;
    Darwin:x86_64 | Darwin:amd64)
      printf '%s\n' "x86_64-apple-darwin"
      ;;
    Linux:x86_64 | Linux:amd64)
      printf '%s\n' "x86_64-unknown-linux-gnu"
      ;;
    Linux:aarch64 | Linux:arm64)
      printf '%s\n' "aarch64-unknown-linux-gnu"
      ;;
    *)
      die "unsupported platform ${os}/${arch}; download manually from https://github.com/${DV_REPO}/releases/latest"
      ;;
  esac
}

download() {
  url="$1"
  dest="$2"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$url" -o "$dest"
  elif command -v wget >/dev/null 2>&1; then
    wget -qO "$dest" "$url"
  else
    die "neither curl nor wget is available"
  fi
}

sha256_file() {
  file="$1"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$file" | awk '{ print $1 }'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$file" | awk '{ print $1 }'
  else
    die "neither sha256sum nor shasum is available"
  fi
}

TARGET="$(detect_target)"
ASSET="dv-${TARGET}.tar.gz"

if [ -n "$DV_BASE_URL" ]; then
  BASE_URL="${DV_BASE_URL%/}"
elif [ "$DV_VERSION" = "latest" ]; then
  BASE_URL="https://github.com/${DV_REPO}/releases/latest/download"
else
  case "$DV_VERSION" in
    v*) TAG="$DV_VERSION" ;;
    *) TAG="v$DV_VERSION" ;;
  esac
  BASE_URL="https://github.com/${DV_REPO}/releases/download/${TAG}"
fi

WORK_DIR="$(mktemp -d)"
TMP_BIN=""
cleanup() {
  rm -rf "$WORK_DIR"
  if [ -n "$TMP_BIN" ] && [ -e "$TMP_BIN" ]; then
    rm -f "$TMP_BIN"
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

say "downloading ${ASSET} from ${BASE_URL}"
download "${BASE_URL}/${ASSET}" "${WORK_DIR}/${ASSET}"
download "${BASE_URL}/SHA256SUMS" "${WORK_DIR}/SHA256SUMS"

EXPECTED="$(awk -v f="$ASSET" '{ name = $2; sub(/^\*/, "", name); if (name == f) { print $1; exit } }' "${WORK_DIR}/SHA256SUMS")"
if [ -z "$EXPECTED" ]; then
  die "checksum entry for ${ASSET} not found in SHA256SUMS"
fi

ACTUAL="$(sha256_file "${WORK_DIR}/${ASSET}")"
if [ "$ACTUAL" != "$EXPECTED" ]; then
  die "SHA256 mismatch for ${ASSET}: expected ${EXPECTED}, got ${ACTUAL}"
fi
say "checksum verified (${ACTUAL})"

tar -xzf "${WORK_DIR}/${ASSET}" -C "$WORK_DIR"
if [ ! -f "${WORK_DIR}/dv" ]; then
  die "archive ${ASSET} did not contain dv binary"
fi

mkdir -p "$DV_INSTALL_DIR"
TMP_BIN="${DV_INSTALL_DIR}/.dv.tmp.$$"
cp "${WORK_DIR}/dv" "$TMP_BIN"
chmod 755 "$TMP_BIN"
mv -f "$TMP_BIN" "${DV_INSTALL_DIR}/dv"
TMP_BIN=""

say "installed to ${DV_INSTALL_DIR}/dv"
"${DV_INSTALL_DIR}/dv" --version || true

case ":${PATH}:" in
  *":${DV_INSTALL_DIR}:"*) ;;
  *)
    say "note: ${DV_INSTALL_DIR} is not in PATH; add it with:"
    say "  export PATH=\"${DV_INSTALL_DIR}:\$PATH\""
    ;;
esac
