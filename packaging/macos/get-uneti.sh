#!/bin/bash
# ============================================================
# UNETI AI - one-line install for macOS, no "cannot be opened" block
#
#   curl -fsSL https://raw.githubusercontent.com/uneti-ai/uneti-ai/main/packaging/macos/get-uneti.sh | bash
#
# Downloads the same UNETI-AI-macOS.zip the website links to, copies UNETI AI.app into
# Applications, then runs its first-time install right here in this Terminal window.
# A .zip since 0.686.2: it is built on any machine (packaging/macos/build-zip.sh), where a .dmg
# needed a Mac.
# Why no Gatekeeper prompt: macOS only checks files a browser saved (they carry a quarantine
# flag), and the app is not signed with an Apple Developer ID yet. A file curl downloads
# carries no such flag.
# ============================================================
set -euo pipefail

URL="https://github.com/uneti-ai/uneti-ai/releases/download/desktop/UNETI-AI-macOS.zip"
[ "$(uname -s)" = "Darwin" ] || { echo "This installer is for macOS. On Linux run ./install.sh from the repo."; exit 1; }

TMP="$(mktemp -d)"
cleanup() { rm -rf "${TMP}"; }
trap cleanup EXIT

echo ""
echo "  UNETI AI: dang tai bo cai... (downloading)"
curl -fL --progress-bar -o "${TMP}/UNETI-AI-macOS.zip" "${URL}"
# ditto keeps each file's permissions, so the app's launcher stays executable.
ditto -x -k "${TMP}/UNETI-AI-macOS.zip" "${TMP}/app"
[ -d "${TMP}/app/UNETI AI.app" ] || { echo "The download has no UNETI AI.app"; exit 1; }

# /Applications when it is writable (an admin account), else ~/Applications.
DEST="/Applications"
[ -w "${DEST}" ] || { DEST="${HOME}/Applications"; mkdir -p "${DEST}"; }
# Replace only the app bundle; the brain lives in ~/UNETI-AI and is never touched here.
rm -rf "${DEST}/UNETI AI.app"
cp -R "${TMP}/app/UNETI AI.app" "${DEST}/"
xattr -dr com.apple.quarantine "${DEST}/UNETI AI.app" 2>/dev/null || true
echo "  Da chep UNETI AI vao ${DEST} (copied to ${DEST})"

APP="${DEST}/UNETI AI.app"
if [ -d "${HOME}/UNETI-AI/.git" ] && [ -x "${HOME}/UNETI-AI/.venv/bin/python" ]; then
  echo "  UNETI AI da cai san, dang mo... (already installed, opening)"
  open "${APP}"
  exit 0
fi
# First install in THIS window. stdin is the curl pipe, so give the installer the keyboard
# back: install.sh asks for the UNETI AI admin account and may ask for the Mac password.
bash "${APP}/Contents/Resources/bootstrap.sh" < /dev/tty
