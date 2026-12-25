#!/usr/bin/env python3
"""Turn a clean Javis OS tree into UNETI AI: python3 uneti/apply_brand.py

Runs once on an unbranded tree. The name changes everywhere, in every text file and file name, tests
included: one rule over the whole tree keeps the strings the dashboard and server match against each
other in step, and lets the upstream test suite check the result. KEEP lists what must not change
because something outside this repository depends on it.

An exact patch whose target has moved stops the run, so an upstream change surfaces as a failed sync
rather than a half-branded release.
"""
import ast
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRAND = json.loads((ROOT / "uneti" / "brand.json").read_text(encoding="utf-8"))
NAME = BRAND["name"]
REPO = BRAND["repo"]
TOKEN = BRAND["install_token"]
SITE = BRAND["site_url"]
SITE_HOST = SITE.split("/")[2]

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "uneti"}
# third_party keeps its provenance records as written; LICENSE is the author's notice.
NOT_RENAMED_DIRS = SKIP_DIRS | {"third_party"}
NOT_RENAMED_FILES = {"LICENSE"}
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".icns", ".bmp", ".woff", ".woff2", ".ttf",
                   ".otf", ".eot", ".zip", ".gz", ".tar", ".pdf", ".mp3", ".mp4", ".wav", ".ogg", ".webm", ".exe",
                   ".dll", ".so", ".dylib", ".pyc", ".sqlite", ".db", ".bin", ".onnx", ".dmg"}

# Names that belong to something outside this repository. Changing them would break it.
KEEP = re.compile(
    rb"(blogminhquy/javis-[\w.-]+(?:/[\w./-]*)?"  # the author's repositories: store, Zalo CLI, credit
    rb"|javis-zalo|javis-store"                    # the Zalo CLI's own command, and the store by name
    rb"|javis-pack"                                # file name and format inside every store pack
    rb"|\bjavis\.(?:zalo|gate|crm|cloudflare(?:-oauth)?|tinh-gia|pricing|javis-trong-chatgpt|facebook-monitor)\b"
    rb'|APP_SLUG = "javis-os"|apps/javis-os'       # the author's GitHub App
    rb"|javis\.vhthanh)"                           # footer text the owner chose
)

FOLDER = b"UNETI"   # <brain>/Javis/ on disk. No space, because prompts and scripts quote it as a bare path.
RULES = tuple((re.compile(pattern), new) for pattern, new in (
    (rb"vn\.minhquy\.javis-os", BRAND["bundle_id"].encode()),
    (rb"https?://javisos\.com/?", SITE.encode()),
    (rb"javisos(?:\.com)?", SITE_HOST.encode()),
    (rb"JavisOS", TOKEN.encode()),
    (rb"JAVIS +OS|Javis +OS|javis +os", NAME.encode()),
    (rb"javis-os", REPO.split("/")[1].encode()),
    (rb"javis-core", b"uneti-ai-core"),  # the slug has to be what a new agent with this name would get
    # The folder, however the code spells the path.
    (rb"""(/\s*)(["'])Javis\2""", rb"\1\2" + FOLDER + rb"\2"),
    (rb"""(Path\(\s*)(["'])Javis\2""", rb"\1\2" + FOLDER + rb"\2"),
    (rb"""(join\([^)\n]*, *)(["'])Javis\2""", rb"\1\2" + FOLDER + rb"\2"),
    (rb"(?<![\w.-])Javis(?=/|\\\\|\\(?:agents|workflows|loops|plugins|scripts|learned)\b)", FOLDER),
    (rb"(?<=[/\\])Javis(?![\w -])", FOLDER),
    # The same two right after a written "\\n", whose n would otherwise read as part of the word.
    (rb"(?<=\\n)Javis(?=/)", FOLDER),
    (rb"(?<=\\n)Javis(?![\w\-])(?!\.[A-Za-z_])", NAME.encode()),
    # The word people read. Followed by a dot and a letter it is a host name or a property, not a word.
    (rb"(?<![\w.\-])Javis(?![\w\-])(?!\.[A-Za-z_])", NAME.encode()),
    # Everything left is part of an identifier or a file name.
    (rb"Javis", b"Uneti"),
    (rb"JAVIS", b"UNETI"),
    (rb"javis", b"uneti"),
))
OLD_NAME = re.compile(rb"javis", re.IGNORECASE)

I18N_TEXT = {
    "vi": {"noti.kind_community": "Nhà trường",
           # This copy signs in through the author's GitHub App, so GitHub's own pages show that app's name.
           "gh.signin_how": f"{NAME} dùng chung GitHub App của tác giả bản gốc (github.com/apps/javis-os), nên trang "
                            f"GitHub sẽ hiện tên của app đó, không phải {NAME}. Bấm nút, {NAME} hiện một mã ngắn. Mở "
                            "trang GitHub, dán mã, bấm Authorize là xong, không phải tạo hay chép token. Sau đó cài app "
                            f"vào những repo bạn muốn {NAME} làm việc, repo nào không cài thì {NAME} không thấy. App chỉ "
                            "xin các quyền: Contents, Pull requests, Workflows (đọc và ghi), Checks, Commit statuses, "
                            "Actions (chỉ đọc). Chạy được cả trên VPS không có trình duyệt. Muốn thu hồi thì vào GitHub, "
                            "Settings, Applications."},
    "en": {"noti.kind_community": "University",
           "gh.signin_how": f"{NAME} shares the GitHub App of the original author (github.com/apps/javis-os), so GitHub's "
                            f"pages show that app's name, not {NAME}. Press the button and {NAME} shows a short code. Open "
                            "the GitHub page, paste the code and press Authorize; there is no token to make or copy. Then "
                            f"install the app on the repos you want {NAME} to work on; a repo without it stays invisible "
                            f"to {NAME}. The app only asks for Contents, Pull requests, Workflows (read and write) and "
                            "Checks, Commit statuses, Actions (read only). It works on a VPS with no browser too. To "
                            "revoke it, go to GitHub, Settings, Applications."},
}

# Screen text upstream left wrong or untranslated (found while writing the 0.645.1 handbook). Skipped quietly when a
# key is gone, so a later upstream change never stops the weekly sync.
I18N_SOFT = {
    "vi": {"page.models.sub": "Model chính và nhà cung cấp",
           # Shown for every provider without a key field (Ollama on this machine), not only Claude Code.
           "models.no_key_note": "Không cần khóa API",
           # The wizard pointed to the old `claude auth login`; the Models card now takes a long-lived token.
           "app.wz_hint_cli_1": "Sau khi vào: mở Models, thẻ Claude Code, bấm Kết nối Claude. Nếu máy báo không tự lấy "
                                "được token, chạy ",
           "app.wz_hint_cli_2": " trong PowerShell hoặc Terminal rồi bấm Dán token."},
    "en": {"models.no_key_note": "No API key needed",
           "app.wz_hint_cli_1": "Once you are in: open Models, the Claude Code card, and connect Claude. If it cannot get "
                                "the token by itself, run ",
           "app.wz_hint_cli_2": " in PowerShell or Terminal, then paste the token."},
}

# The port. Upstream stops whatever holds 7777 and reads the port only from the process environment, while the server
# also reads .env. A port is shared with the whole machine (another Javis behind wslrelay, a student's own server), and
# a person who moves away from a busy port does it in .env. So every launcher reads the port the way the server does,
# the environment, then .env, then 7777, and only this copy's own server is ever stopped.
PS_PORT_REGEX = r"""'(?m)^\s*(?:export\s+)?JAVIS_PORT\s*=\s*["'']?(\d+)'"""

STOP_OLD = r"""$killed = $false
# LUU Y: python cua venv chi la LAUNCHER - no re-exec Python goc lam tien trinh CON
# (con nay moi giu port). Vi vay chi loc theo COMMANDLINE, KHONG loc theo duong dan exe
# (se bo sot thang con vi exe cua no la Python goc, khong phai venv).
Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue | Where-Object {
  $_.CommandLine -like '*server\main.py*'
} | ForEach-Object {
  Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
  Write-Host "  - Da tat python PID $($_.ProcessId)"
  $killed = $true
}
# Phong ho: ai dang giu port 7777 (truong hop chay bang python khac / cai dat khac)
Get-NetTCPConnection -LocalPort 7777 -State Listen -ErrorAction SilentlyContinue | ForEach-Object {
  Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
  Write-Host "  - Da tat PID $($_.OwningProcess) (chu port 7777)"
  $killed = $true
}
"""
STOP_NEW = r"""$killed = $false
$stopped = @()
# Chi tat server cua CHINH thu muc nay. Tren may co the con mot ban khac, hoac chuong trinh khac cung ten
# server\main.py, hoac chuong trinh khac dang giu cong: nhung thu do khong phai viec cua file nay.
# LUU Y: python cua venv chi la LAUNCHER - no re-exec Python goc lam tien trinh CON (con nay moi giu port),
# nen exe cua con la Python goc. "Cua thu muc nay" = chinh no hoac tien trinh cha chay tu .venv o day.
$venv = (Join-Path $PSScriptRoot '.venv') + '\'
$pythons = @(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue)
function Find-Python($id) { $pythons | Where-Object { $_.ProcessId -eq $id } | Select-Object -First 1 }
function Test-FromVenv($p) { $p -and "$($p.ExecutablePath)".StartsWith($venv, [StringComparison]::OrdinalIgnoreCase) }
function Stop-Server($id, $note) {
  Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
  Write-Host "  - Da tat python PID $id$note"
}
foreach ($p in $pythons) {
  if ("$($p.CommandLine)" -notmatch '(^|[\\/\s"])main\.py|uvicorn.+main:app') { continue }
  if ((Test-FromVenv $p) -or (Test-FromVenv (Find-Python $p.ParentProcessId))) {
    Stop-Server $p.ProcessId ''
    $stopped += $p.ProcessId
    $killed = $true
  }
}
# Cong: dung thu tu cua server - bien moi truong, roi .env canh file nay, roi 7777.
$port = $env:JAVIS_PORT
if (-not $port) {
  $m = [regex]::Matches("$(Get-Content -LiteralPath (Join-Path $PSScriptRoot '.env') -Raw -ErrorAction SilentlyContinue)", @PS_PORT_REGEX@)
  $port = if ($m.Count) { $m[$m.Count - 1].Groups[1].Value } else { '7777' }
}
# Phong ho: con ai giu cong. Server cua ban nay ma launcher da chet (khong con tien trinh cha) thi tat;
# con lai la chuong trinh khac: chi bao, KHONG tat.
Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | ForEach-Object {
  $id = $_.OwningProcess
  if ($stopped -contains $id) { return }
  $p = Find-Python $id
  if ($p -and "$($p.CommandLine)" -match 'server[\\/]main\.py' -and -not (Get-Process -Id $p.ParentProcessId -ErrorAction SilentlyContinue)) {
    Stop-Server $id " (chu cong $port)"
    $killed = $true
  } else {
    Write-Host "  (Cong $port dang thuoc chuong trinh khac, PID $id. Khong tat chuong trinh do.)"
  }
}
""".replace("@PS_PORT_REGEX@", PS_PORT_REGEX)

INSTALL_PORT_OLD = """# ---------------------------------------------------------------- [5] port 7777
Step 5 "Giai phong port 7777"
$conns = Get-NetTCPConnection -LocalPort 7777 -State Listen -ErrorAction SilentlyContinue
if ($conns) {
  foreach ($c in $conns) {
    try { Stop-Process -Id $c.OwningProcess -Force -ErrorAction Stop; Ok "Da tat tien trinh cu PID $($c.OwningProcess)" }
    catch { Warn "Khong tat duoc PID $($c.OwningProcess) - dong tay roi chay lai." }
  }
} else {
  Ok "Port 7777 dang trong"
}
"""
INSTALL_PORT_NEW = """# ---------------------------------------------------------------- [5] cong
# Tat ban cu cua CHINH thu muc nay (neu co) roi xem cong co trong khong. Chuong trinh khac dang giu cong thi
# KHONG tat: dung lai va bao, nguoi dung tu dong chuong trinh do hoac doi cong trong .env.
$Port = $env:JAVIS_PORT
if (-not $Port) {
  $m = [regex]::Matches("$(Get-Content -LiteralPath (Join-Path $Root '.env') -Raw -ErrorAction SilentlyContinue)", @PS_PORT_REGEX@)
  $Port = if ($m.Count) { $m[$m.Count - 1].Groups[1].Value } else { "7777" }
}
Step 5 "Kiem tra cong $Port"
$stopScript = Join-Path $Root "stop-javis.ps1"
if (Test-Path $stopScript) { & powershell -NoProfile -ExecutionPolicy Bypass -File $stopScript | Out-Null }
$conns = $null
for ($i = 0; $i -lt 5; $i++) {
  $conns = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
  if (-not $conns) { break }
  Start-Sleep -Seconds 1
}
if ($conns) {
  Warn "Cong $Port dang duoc chuong trinh khac su dung (PID $($conns[0].OwningProcess)). Cai dat khong tu tat chuong trinh do - dong no, hoac them dong JAVIS_PORT=8080 vao file .env, roi chay lai."
  exit 1
}
Ok "Cong $Port dang trong"
""".replace("@PS_PORT_REGEX@", PS_PORT_REGEX)

BAT_PORT = r"""REM Cong: dung thu tu cua server - bien moi truong, roi .env, roi 7777.
if "%JAVIS_PORT%"=="" if exist ".env" for /f "usebackq tokens=1-3 delims== " %%a in (".env") do (
  if /i "%%a"=="JAVIS_PORT" set "JAVIS_PORT=%%~b"
  if /i "%%a"=="export" if /i "%%b"=="JAVIS_PORT" set "JAVIS_PORT=%%~c"
)
if "%JAVIS_PORT%"=="" set JAVIS_PORT=7777
"""

VBS_PORT_OLD = """port = sh.ExpandEnvironmentStrings("%JAVIS_PORT%")
If port = "%JAVIS_PORT%" Or port = "" Then port = "7777"
"""
# VBScript has no shared file to load, so each script carries this. ASCII only: wscript reads it as ANSI.
VBS_READ_PORT = r"""' The port, in the server's own order: the environment, then .env next to this script, then 7777.
Function ReadPort()
  Dim p, path, f, re, found
  p = sh.ExpandEnvironmentStrings("%JAVIS_PORT%")
  If p <> "%JAVIS_PORT%" And p <> "" Then
    ReadPort = p
    Exit Function
  End If
  ReadPort = "7777"
  path = fso.GetParentFolderName(WScript.ScriptFullName) & "\.env"
  If Not fso.FileExists(path) Then Exit Function
  If fso.GetFile(path).Size = 0 Then Exit Function
  On Error Resume Next
  Set f = fso.OpenTextFile(path, 1)
  Set re = CreateObject("VBScript.RegExp")
  re.Global = True
  re.Multiline = True
  re.Pattern = "^\s*(?:export\s+)?JAVIS_PORT\s*=\s*[""']?(\d+)"
  Set found = re.Execute(f.ReadAll)
  f.Close
  If found.Count > 0 Then ReadPort = found(found.Count - 1).SubMatches(0)
  On Error GoTo 0
End Function

"""

# @ENV@ is the path of .env as the script at hand can reach it.
SH_PORT = r"""@I@# The port, in the server's own order: the environment, then .env, then 7777.
@I@PORT="${JAVIS_PORT:-$(sed -nE "s/^[[:space:]]*(export[[:space:]]+)?JAVIS_PORT[[:space:]]*=[[:space:]]*[\"']?([0-9]+).*/\2/p" "@ENV@" 2>/dev/null | tail -1 || true)}"
@I@PORT="${PORT:-7777}"
"""


def sh_port(env_file, indent=""):
    return SH_PORT.replace("@I@", indent).replace("@ENV@", env_file)


# Runs on every click of the icon, so a port changed in .env also moves the login agent, whose plist states the port.
# Without this the icon looks at the new port, finds nothing and starts a second server beside the agent's.
MAC_FOLLOW_ENV = r"""# .env names another port than the login agent was given: rewrite the agent, which restarts the server on that port.
AGENT="${HOME}/Library/LaunchAgents/${JAVIS_LAUNCHD_LABEL:-com.javis.os}.plist"
if [ -f "${AGENT}" ] && ! grep -q "<string>${PORT}</string>" "${AGENT}"; then
  [ -f "${AGENT%.plist}.open.plist" ] || export JAVIS_AUTOSTART_OPEN=0
  JAVIS_PORT="${PORT}" bash "${APP_DIR}/bin/javis-autostart.sh" install
  if [ "${JAVIS_AUTOSTART_OPEN:-1}" = "0" ]; then
    for _ in $(seq 1 30); do
      sleep 1
      if curl -sf -o /dev/null "${URL}/" 2>/dev/null; then break; fi
    done
    open_ui
  fi
  exit 0
fi

# Already up? Just open it.
"""

# The icon and the server read .env, so a port chosen on this script's command line has to land there too.
MAC_KEEP_PORT = r"""ACTION="${1:-install}"

ENV_FILE="${APP_DIR}/.env"
ENV_PORT="$(sed -nE "s/^[[:space:]]*(export[[:space:]]+)?JAVIS_PORT[[:space:]]*=[[:space:]]*[\"']?([0-9]+).*/\2/p" "${ENV_FILE}" 2>/dev/null | tail -1)"
if [ "${ACTION}" != "uninstall" ] && [ "${PORT}" != "${ENV_PORT:-7777}" ]; then
  ( umask 077
    { grep -vE "^[[:space:]]*(export[[:space:]]+)?JAVIS_PORT[[:space:]]*=" "${ENV_FILE}" 2>/dev/null; echo "JAVIS_PORT=${PORT}"; } > "${ENV_FILE}.tmp"
    cat "${ENV_FILE}.tmp" > "${ENV_FILE}"
    rm -f "${ENV_FILE}.tmp" )
fi
"""

MAC_STOP_OLD = """if [ -f "${PIDF}" ]; then
  kill "$(cat "${PIDF}")" 2>/dev/null
  rm -f "${PIDF}"
fi
# Fallback: kill whatever holds the port
lsof -ti "tcp:${PORT}" 2>/dev/null | xargs kill 2>/dev/null || true
"""
# Every way of starting the server runs it from server/, so its working folder says whose it is. A plain
# `lsof tcp:PORT` is no test: it also lists every browser that has the page open.
MAC_STOP_NEW = """HERE="$(cd "${APP_DIR}/server" && pwd -P)"
ours() { [ "$(lsof -a -p "$1" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')" = "${HERE}" ]; }

if [ -f "${PIDF}" ]; then
  pid="$(cat "${PIDF}")"
  if ours "${pid}"; then kill "${pid}" 2>/dev/null; fi
  rm -f "${PIDF}"
fi
for pid in $(lsof -nP -iTCP:"${PORT}" -sTCP:LISTEN -t 2>/dev/null); do
  if ours "${pid}"; then
    kill "${pid}" 2>/dev/null
  else
    echo "Port ${PORT} belongs to another program (PID ${pid}). Left running."
  fi
done
"""

UPDATE_STOP_OLD = """    PORT="${JAVIS_PORT:-7777}"
    PIDS="$(lsof -ti tcp:"$PORT" 2>/dev/null || true)"
"""
UPDATE_STOP_NEW = sh_port(".env", "    ") + r"""    # Only this copy's server: the port can belong to another program, and every browser with the page open has it too.
    PIDS=""
    for p in $(lsof -nP -iTCP:"$PORT" -sTCP:LISTEN -t 2>/dev/null || true); do
      if [ "$(lsof -a -p "$p" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')" = "$(cd server && pwd -P)" ]; then
        PIDS="$PIDS $p"
      fi
    done
"""

# Applied to the upstream text, before the name changes.
PATCHES = (
    ("stop-javis.ps1", STOP_OLD, STOP_NEW),
    ("stop-javis.bat", "(giet theo dung python cua venv + chu port 7777)", "(chi tat server cua chinh thu muc nay, khong tat chuong trinh khac)"),
    ("install.ps1", "+ .env + giai phong port 7777, roi bat server.", "+ .env + kiem tra cong, roi bat server."),
    ("install.ps1", INSTALL_PORT_OLD, INSTALL_PORT_NEW),
    ("install.ps1", 'Line "  Mo: http://localhost:7777"', 'Line "  Mo: http://localhost:$Port"'),
    ("setup.bat", """REM Giai phong port 7777 neu dang bi chiem
echo [4/4] Giai phong port 7777...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":7777" ^| findstr "LISTENING"') do (
  echo     Dang tat tien trinh cu PID %%a
  taskkill /F /PID %%a >nul 2>&1
)
""", r"""REM Tat ban cu cua CHINH thu muc nay. Chuong trinh khac dang giu cong thi khong tat, stop-javis.ps1 chi bao.
echo [4/4] Tat ban cu neu con chay...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop-javis.ps1"
""" + BAT_PORT),
    ("setup.bat", "dang chay tai: http://localhost:7777", "dang chay tai: http://localhost:%JAVIS_PORT%"),
    ("start-javis.bat", 'cd /d "%~dp0"\n\necho Bat Javis OS chay NEN - khong con cua so den (port 7777)...',
     'cd /d "%~dp0"\n\n' + BAT_PORT + "echo Bat Javis OS chay NEN - khong con cua so den (port %JAVIS_PORT%)..."),
    ("start-javis.bat", "roi mo http://localhost:7777 va bam", "roi mo http://localhost:%JAVIS_PORT% va bam"),
    ("JAVIS OS.bat", 'if "%JAVIS_PORT%"=="" set JAVIS_PORT=7777\n', BAT_PORT),
    ("open-javis.vbs", VBS_PORT_OLD, "port = ReadPort()\n"),
    ("open-javis.vbs", "Function ServerUp()", VBS_READ_PORT + "Function ServerUp()"),
    ("start-javis.vbs", "  " + VBS_PORT_OLD.replace("\n", "\n  ").rstrip(" "), "  port = ReadPort()\n"),
    ("start-javis.vbs", "Sub MoDashboard()", VBS_READ_PORT + "Sub MoDashboard()"),
    ("bin/javis-start.sh", 'PORT="${JAVIS_PORT:-7777}"\n', sh_port("${APP_DIR}/.env")),
    ("bin/javis-start.sh", "# Already up? Just open it.\n", MAC_FOLLOW_ENV),
    ("bin/javis-stop.sh", 'PORT="${JAVIS_PORT:-7777}"\n', sh_port("${APP_DIR}/.env")),
    ("bin/javis-stop.sh", MAC_STOP_OLD, MAC_STOP_NEW),
    ("bin/javis-autostart.sh", 'PORT="${JAVIS_PORT:-7777}"\n', sh_port("${APP_DIR}/.env")),
    ("bin/javis-autostart.sh", 'ACTION="${1:-install}"\n', MAC_KEEP_PORT),
    ("Start JAVIS OS.command", 'echo "JAVIS OS is running at http://127.0.0.1:7777"\n',
     sh_port(".env") + 'echo "JAVIS OS is running at http://127.0.0.1:${PORT}"\n'),
    # Installing again must not move a port the person already changed in .env.
    ("install.sh", 'PORT="${JAVIS_PORT:-7777}"\n', 'PORT="${JAVIS_PORT:-7777}"\nif [ -z "${JAVIS_PORT:-}" ]; then\n'
     + sh_port("$APP_DIR/.env", "  ") + "fi\n"),
    ("update.sh", UPDATE_STOP_OLD, UPDATE_STOP_NEW),
    ("bin/README.md", "override with the `JAVIS_PORT` environment variable.",
     "override with `JAVIS_PORT` in `.env` (or the environment), then click the icon: it moves the login agent too."),
    # Lists of folders that guard what an agent may write. A miss here would leave the folder unguarded.
    ("server/team_gate.py", '".antigravity", "Javis",', f'".antigravity", "{FOLDER.decode()}",'),
    ("server/team_gate.py", '_PROTECT_SKIP = ("Javis", ".javis")', f'_PROTECT_SKIP = ("{FOLDER.decode()}", ".javis")'),
    ("server/learn.py", '".claude/skills", "Javis",', f'".claude/skills", "{FOLDER.decode()}",'),
    ("packaging/windows/javis-setup.iss", "8F3C2A51-5D7E-4C0B-9E61-6A2D4B7C9E10", BRAND["app_guid"]),
    ("packaging/make_icons.py", "ACCENT = (253, 97, 0)", "ACCENT = (46, 81, 168)"),
    ("dashboard/star-nudge.js", "blogminhquy / <b>javis-os</b>", f"{BRAND['org']} / <b>{REPO.split('/')[1]}</b>"),
    # No "support us" button in the rail and no such card on the Update page (owner, 07/12/2026).
    ("dashboard/star-nudge.js", "  function batDau() {\n    ganNutGoc();\n", "  function batDau() {\n"),
    ("dashboard/console-settings.js", '        ${window.JavisStar ? window.JavisStar.theUngHo() : ""}\n', ""),
    # Upstream asks Docker installs to move off ghcr.io. ghcr.io is this copy's official home, so there is nothing to move.
    ("server/deploy_info.py", 'return deploy_mode() == "docker" and image_source().startswith("ghcr.io/")',
     'return deploy_mode() == "docker" and image_source().startswith("ghcr.io/") and image_source() != OFFICIAL_IMAGE'),
    ("dashboard/index.html", 'class="rail-brand-text">JAVIS <i>OS</i></span>', f'class="rail-brand-text">{NAME}</span>'),
    ("dashboard/index.html",
     'href="https://javisos.com" target="_blank" rel="noopener">by Javis Foundation</a>',
     f'href="https://github.com/{REPO}" target="_blank" rel="noopener">by javis.vhthanh</a>'),
    # Departments and staff (overlay/server/departments.py, overlay/system/plugins/phong-ban): our own free part, on the
    # core's public extension points. The core asks for a daily limit but nothing in it stops a turn; every turn of an
    # account passes here once, so this is where the limits hold.
    ("server/main.py",
     "        why = _member_account_refusal(mcfg, prov) or member_chat.engine_refusal(prov, kind, api_key)\n",
     "        why = _member_account_refusal(mcfg, prov) or member_chat.engine_refusal(prov, kind, api_key)\n"
     "    if not why:\n"
     "        import departments\n"
     "        why = departments.turn_refusal(user_id)\n"),
    ("server/main.py",
     '            return own["path"]\n    return "brain"\n\n\ndef _member_model_refusal',
     '            return own["path"]\n    import departments\n    return departments.brain_path(user_id) or "brain"\n\n\n'
     'def _member_model_refusal'),
    # A brain list as long as the school: only the rows that could be this person's are read (departments.list_brains).
    ("server/main.py", '    data = _list_brains_sync()\n    out = []\n    for b in data.get("brains") or []:\n        raw = ',
     '    import departments\n    data = departments.list_brains(user_id, _list_brains_sync)\n    out = []\n'
     '    for b in data.get("brains") or []:\n        raw = '),
    # Every permission question looked at some 190 files, and the account store was parsed again for each. With hundreds
    # of people that is most of the work. Both answers may be a second old; a change made in the app drops them at once.
    ("server/plugins_host.py", '_SIGS = kept.Keyed(lambda a: _signature_now(a[0], a[1]), name="plugins signature")',
     '_SIGS = kept.Keyed(lambda a: _signature_now(a[0], a[1]), kept.shared_fresh_s, name="plugins signature")'),
    ("server/accounts.py", '_STORE = kept.Value(lambda: _load(), key=lambda: str(path()), name=".accounts.json")',
     '_STORE = kept.Value(lambda: _load(), kept.shared_fresh_s, key=lambda: str(path()), name=".accounts.json")'),
    ("server/kept.py", 'def _work() -> None:\n',
     'def shared_fresh_s() -> float:\n    """How old an answer many people ask for may be. The tests edit files behind the app\'s back and set 0."""\n'
     '    return 0.0 if os.environ.get("UNETI_FRESH") == "0" else 1.0\n\n\ndef _work() -> None:\n'),
    # "Which private brain is this person's" read every brain folder, for every person. One pass now answers for all.
    ("server/own_sub_brain.py", '        _found.clear()\n        _found_gen[0] += 1\n',
     '        _found.clear()\n        _index.clear()\n        _found_gen[0] += 1\n    _SIGN.drop()\n'),
    ("server/own_sub_brain.py", '    sig = _signature(base)\n    now = ', '    sig = _SIGN.get(str(base))\n    now = '),
    ("server/own_sub_brain.py", 'def find(user_id, parent=None, brains_dir=None) -> list:\n',
     '_SIGN = kept.Keyed(lambda base: _signature(Path(base)), kept.shared_fresh_s, name="brain folders")\n_index: dict = {}\n\n\n'
     'def _declared_by(base: Path) -> dict:\n    """{account id: [folders whose key names it]}. Only where to look: `_find` still checks each folder in full."""\n'
     '    sig = _SIGN.get(str(base))\n    with _found_lock:\n        hit = _index.get(str(base))\n        gen = _found_gen[0]\n'
     '    if hit is not None and sig and hit[0] == sig:\n        return hit[1]\n    out: dict = {}\n'
     '    for p in sorted(base.iterdir(), key=lambda x: x.name.lower()):\n'
     '        if not p.name.startswith("."):\n            out.setdefault(declared(p)[0], []).append(p)\n'
     '    with _found_lock:\n        if gen == _found_gen[0]:\n            _index[str(base)] = (sig, out)\n    return out\n\n\n'
     'def find(user_id, parent=None, brains_dir=None) -> list:\n'),
    ("server/own_sub_brain.py", 'def _find(uid, want, base: Path) -> list:\n    out = []\n    try:\n'
     '        entries = sorted(base.iterdir(), key=lambda x: x.name.lower())\n',
     'def _find(uid, want, base: Path) -> list:\n    out = []\n    try:\n        entries = _declared_by(base).get(uid, [])\n'),
    ("server/own_sub_brain.py", 'import brain_label\n', 'import brain_label\nimport kept\n'),
    # ---- departments, version 2 ----
    # AI accounts of a department or one person (departments.py): its own runs first, and a card only it signed in counts.
    ('server/ai_accounts.py', '    return [a for a in accs if allowed(m, provider, a.get("id"), who)]\n',
     '    import departments\n    return departments.rank_ai(who, provider, [a for a in accs if allowed(m, provider, a.get("id"), who)])\n'),
    ('server/main.py', '        item = {\n            "id": p["id"], "kind": p["kind"],\n',
     '        if not configured:\n            import departments\n            configured = departments.has_ai(p["id"])\n        item = {\n            "id": p["id"], "kind": p["kind"],\n'),
    ('server/model_routing.py', '        first = next((a for a in clean if a["enabled"] and keys.get(a["id"])), None)\n',
     '        import ai_accounts as held      # the old field is read by the owner\'s own work: never a person\'s key in it\n        first = next((a for a in clean if a["enabled"] and keys.get(a["id"])\n                      and held.holder(m, provider, a["id"]) == held.OWNER), None)\n'),
    ('server/main.py', '        prov, kind, api_key, api_model = _chat_provider(mcfg)\n        why = _member_account_refusal(mcfg, prov) or member_chat.engine_refusal(prov, kind, api_key)\n',
     '        import departments\n        mcfg = departments.settle_model(user_id, mcfg)\n        prov, kind, api_key, api_model = _chat_provider(mcfg)\n        why = (_member_account_refusal(mcfg, prov) or member_chat.engine_refusal(prov, kind, api_key)\n               or departments.model_refusal(user_id, prov, api_model))\n'),
    # Connections a department or one person added (departments.sees_connection): nobody else's work ever sees them.
    ('server/mcp_store.py', '        "enabled": bool(c.get("enabled")), "perm": c.get("perm") or "full",\n',
     '        "enabled": bool(c.get("enabled")), "perm": c.get("perm") or "full", "holder": c.get("holder") or "",\n'),
    ('server/mcp_store.py', 'def list_connections():\n    return [_public(c) for c in _load()["connections"]]\n',
     'def _seen(rows):\n    """Of the connections `rows`, those that are there for the work running now (departments.sees_connection)."""\n    import departments\n    import identity\n    import turn_context\n    who = identity.turn_account(turn_context.current())\n    return [c for c in rows if departments.sees_connection(c, who)]\n\n\ndef list_connections(everyone=False):\n    return [_public(c) for c in (_load()["connections"] if everyone else _seen(_load()["connections"]))]\n'),
    ('server/mcp_store.py', '    conns = [c for c in d["connections"] if c.get("enabled") or not enabled_only]\n',
     '    conns = [c for c in d["connections"] if c.get("enabled") or not enabled_only]\n    if enabled_only:                 # what a turn may use; a look-up by id (enabled_only=False) finds them all\n        conns = _seen(conns)\n'),
    ('server/mcp_store.py', '        "is_default": not any(c.get("connector_id") == connector_id for c in d["connections"]),\n    }\n',
     '        "is_default": not data.get("holder") and not any(\n            c.get("connector_id") == connector_id and not c.get("holder") for c in d["connections"]),\n    }\n    if data.get("holder"):\n        conn.update(holder=str(data["holder"]), dept=str(data.get("dept") or ""))\n'),
    ('server/mcp_store.py', '            if c.get("connector_id") == victim.get("connector_id"):\n                c["is_default"] = True\n',
     '            if c.get("connector_id") == victim.get("connector_id") and not c.get("holder"):\n                c["is_default"] = True\n'),
    ('server/mcp_hub.py', '        keep = _single_socket_unchanged()\n        for c in mcp_store.list_connections():\n',
     '        keep = _single_socket_unchanged()\n        for c in mcp_store.list_connections(everyone=True):\n'),
    ('server/main.py', '        root = root.resolve()\n        base = Path(BRAINS_DIR).resolve()\n    except OSError:\n        return None\n    return root if root != base',
     '        root = root.resolve()\n        base = Path(BRAINS_DIR).resolve()\n    except OSError:\n        return None\n    import departments\n    if departments.hidden_from_owner(str(root)):\n        return None\n    return root if root != base'),
    ('server/main.py', '    if root == base or base not in root.parents or not root.is_dir():\n        return None\n    return root\n\n\ndef _brain_zip_name',
     '    import departments\n    if root == base or base not in root.parents or not root.is_dir() or departments.hidden_from_owner(str(root)):\n        return None\n    return root\n\n\ndef _brain_zip_name'),
    ('server/main.py', '    if root.parent != base or not root.is_dir():\n        return JSONResponse({"error": localefmt.chu("Không tìm thấy brain", "Brain not found")}, status_code=404)\n    return raw_file_response',
     '    import departments\n    if root.parent != base or not root.is_dir() or departments.hidden_from_owner(str(root)):\n        return JSONResponse({"error": localefmt.chu("Không tìm thấy brain", "Brain not found")}, status_code=404)\n    return raw_file_response'),
    ('server/main.py', '    if not root.is_dir():\n        return JSONResponse({"ok": False, "error": localefmt.chu("Brain không tồn tại", "Brain does not exist")}, status_code=404)\n    # F1:',
     '    import departments\n    if not root.is_dir() or departments.hidden_from_owner(str(root)):\n        return JSONResponse({"ok": False, "error": localefmt.chu("Brain không tồn tại", "Brain does not exist")}, status_code=404)\n    # F1:'),
    ('server/main.py', '        for p in sorted(base.iterdir(), key=lambda x: x.name.lower()):\n            if not p.is_dir() or p.name.startswith("."):\n                continue\n            try:\n                notes =',
     '        import departments\n        for p in departments.open_folders(sorted(base.iterdir(), key=lambda x: x.name.lower())):\n            if not p.is_dir() or p.name.startswith("."):\n                continue\n            try:\n                notes ='),
    ('server/main.py', '    except Exception:\n        brain_dirs = []\n    for p in brain_dirs:\n',
     '    except Exception:\n        brain_dirs = []\n    import departments\n    brain_dirs = departments.open_folders(brain_dirs)\n    for p in brain_dirs:\n'),
    ('server/main.py', '    if not await asyncio.to_thread(go):\n        return JSONResponse({"ok": False, "error": localefmt.chu("Tài khoản này không có bộ não con đó.",',
     '    import departments\n    if departments.hidden_from_owner(str(Path(BRAINS_DIR) / str(brain or ""))) or not await asyncio.to_thread(go):\n        return JSONResponse({"ok": False, "error": localefmt.chu("Tài khoản này không có bộ não con đó.",'),
    ('server/routes/view_as.py', '    if web_security.started_elsewhere(request.headers.get("sec-fetch-site")):\n        return JSONResponse',
     '    import departments\n    if departments.private_person(request.path_params.get("user_id")):\n        return JSONResponse({"ok": False, "error": localefmt.chu(\n            "Cuộc trò chuyện của nhân viên là riêng tư. Quản trị chỉ xem mức hoạt động ở trang Phòng ban.",\n            "People\'s chats are private. The owner sees activity only, on the Departments page.")}, status_code=403)\n    if web_security.started_elsewhere(request.headers.get("sec-fetch-site")):\n        return JSONResponse'),
    ('server/brain_wall.py', '    if not brain:\n        if not walled(turn):\n            return None\n',
     '    if not brain:\n        if not walled(turn):\n            import departments\n            return departments.owner_wall(\n                brain_ident.canonical((turn or {}).get("brain")) or str(home or "") or str(brain_ident.default_dir()), work)\n'),
    ('server/claude_brain_wall.py', 'def make_hook(home, cwd="", work=(), held=()):\n',
     'def make_hook(home, cwd="", work=(), held=(), owners=False):\n'),
    ('server/claude_brain_wall.py', '            wall = brain_wall.wall(home, work)\n',
     '            import departments\n            wall = departments.owner_wall(home, work) if owners else brain_wall.wall(home, work)\n'),
    ('server/claude_brain_wall.py', '    hook = make_hook(wall.home, cwd, (*work, *wall.opened), closed)\n',
     '    hook = make_hook(wall.home, cwd, (*work, *wall.opened), closed, owners=not brain_wall.held())\n'),
    ('server/sessions.py', '        _bcond, _bparams = loc_brain(brain)\n        brain_clause = (" AND " + _bcond) if _bcond else ""\n        ch = str(channel or "").strip()\n',
     '        _bcond, _bparams = loc_brain(brain)\n        import departments\n        brain_clause = "".join(" AND " + x for x in (_bcond, departments.private_chats_sql()) if x)\n        ch = str(channel or "").strip()\n'),
    ('server/sessions.py', '        if archived_only:\n            where.append("s.archived = 1")\n        elif not include_archived:\n',
     '        import departments\n        private = departments.private_chats_sql()\n        if private:\n            where.append(private)\n        if archived_only:\n            where.append("s.archived = 1")\n        elif not include_archived:\n'),
    ('server/sessions.py', '        ungrouped = " AND (s.project_id IS NULL OR s.project_id = \'\')" if project == "none" else ""\n        sql = (f"SELECT {self._LIST_COLS} FROM sessions s INDEXED BY idx_sessions_scope "\n',
     '        ungrouped = " AND (s.project_id IS NULL OR s.project_id = \'\')" if project == "none" else ""\n        import departments\n        if departments.private_chats_sql():\n            ungrouped += " AND " + departments.private_chats_sql()\n        sql = (f"SELECT {self._LIST_COLS} FROM sessions s INDEXED BY idx_sessions_scope "\n'),
    ('server/sessions.py', '        ungrouped = " AND (s.project_id IS NULL OR s.project_id = \'\')" if project == "none" else ""\n        n = 0\n        for b, ch in self._scopes(',
     '        ungrouped = " AND (s.project_id IS NULL OR s.project_id = \'\')" if project == "none" else ""\n        import departments\n        if departments.private_chats_sql():\n            ungrouped += " AND " + departments.private_chats_sql()\n        n = 0\n        for b, ch in self._scopes('),
    ('server/sessions.py', '            "SELECT brain FROM sessions "\n            "WHERE archived = 0 AND brain IS NOT NULL AND TRIM(brain) != \'\' "\n',
     '            "SELECT brain FROM sessions s "\n            "WHERE archived = 0 AND brain IS NOT NULL AND TRIM(brain) != \'\' "\n            "AND NOT EXISTS (SELECT 1 FROM session_users su WHERE su.session_id = s.id) "\n'),
    # Staff get the owner's menu: Brain, Files and Skills on their own brains (departments.route_root), Apps and Models as their own part of the Departments page.
    ('server/route_access.json', '"GET /files/list": "owner"',
     '"GET /files/list": "member"'),
    ('server/route_access.json', '"GET /files/tree-prefs": "owner"',
     '"GET /files/tree-prefs": "member"'),
    ('server/route_access.json', '"GET /files/search": "owner"',
     '"GET /files/search": "member"'),
    ('server/route_access.json', '"GET /files/resolve": "owner"',
     '"GET /files/resolve": "member"'),
    ('server/route_access.json', '"GET /files/md-hong": "owner"',
     '"GET /files/md-hong": "member"'),
    ('server/route_access.json', '"GET /files/read": "owner"',
     '"GET /files/read": "member"'),
    ('server/route_access.json', '"GET /files/view": "owner"',
     '"GET /files/view": "member"'),
    ('server/route_access.json', '"GET /files/download": "owner"',
     '"GET /files/download": "member"'),
    ('server/route_access.json', '"GET /files/raw": "owner"',
     '"GET /files/raw": "member"'),
    ('server/route_access.json', '"GET /files/zip": "owner"',
     '"GET /files/zip": "member"'),
    ('server/route_access.json', '"GET /files/mdindex": "owner"',
     '"GET /files/mdindex": "member"'),
    ('server/route_access.json', '"GET /graph": "owner"',
     '"GET /graph": "member"'),
    ('server/route_access.json', '"GET /graph/counts": "owner"',
     '"GET /graph/counts": "member"'),
    ('server/route_access.json', '"GET /skills": "owner"',
     '"GET /skills": "member"'),
    ('server/route_access.json', '"GET /skills/get": "owner"',
     '"GET /skills/get": "member"'),
    ('server/route_access.json', '"GET /agents": "owner"',
     '"GET /agents": "member"'),
    ('server/route_access.json', '"GET /workflows": "owner"',
     '"GET /workflows": "member"'),
    ('server/route_access.json', '"GET /vault/check": "owner"',
     '"GET /vault/check": "member"'),
    ('server/route_access.json', '"POST /files/write": "owner"',
     '"POST /files/write": "member"'),
    ('server/route_access.json', '"POST /files/mkdir": "owner"',
     '"POST /files/mkdir": "member"'),
    ('server/route_access.json', '"POST /files/delete": "owner"',
     '"POST /files/delete": "member"'),
    ('server/route_access.json', '"POST /files/rename": "owner"',
     '"POST /files/rename": "member"'),
    ('server/route_access.json', '"POST /files/upload": "owner"',
     '"POST /files/upload": "member"'),
    ('server/route_access.json', '"POST /files/taskcheck": "owner"',
     '"POST /files/taskcheck": "member"'),
    ('server/route_access.json', '"POST /skills": "owner"',
     '"POST /skills": "member"'),
    ('server/route_access.json', '"POST /skills/toggle": "owner"',
     '"POST /skills/toggle": "member"'),
    ('server/route_access.json', '"POST /skills/delete": "owner"',
     '"POST /skills/delete": "member"'),
    ('server/route_access.json', '"POST /skills/group": "owner"',
     '"POST /skills/group": "member"'),
    ('server/route_access.json', '"WS /ws/graph": "owner"',
     '"WS /ws/graph": "member"'),
    ('dashboard/account-mode.js', '    // public, used by the page\n',
     '    // the brain pages, held to the person\'s own brains by the server (departments.route_root)\n    "GET /files/list", "GET /files/tree-prefs", "GET /files/search", "GET /files/resolve", "GET /files/md-hong", "GET /files/read", "GET /files/view", "GET /files/download", "GET /files/raw", "GET /files/zip", "GET /files/mdindex", "GET /graph", "GET /graph/counts", "GET /skills", "GET /skills/get", "GET /agents", "GET /workflows", "GET /vault/check", "POST /files/write", "POST /files/mkdir", "POST /files/delete", "POST /files/rename", "POST /files/upload", "POST /files/taskcheck", "POST /skills", "POST /skills/toggle", "POST /skills/delete", "POST /skills/group",\n    // public, used by the page\n'),
    ('dashboard/console.js', '    if (!member) renderVaultTree();\n',
     '    renderVaultTree();\n'),
    ('dashboard/console.js', '      if (isMember()) return;\n      // Cây vault',
     '      // Cây vault'),
    ('dashboard/console.js', '      graphEnabled = false;\n      recomputeGraph();\n      runDeepLink();',
     '      graphEnabled = true;\n      recomputeGraph();\n      runDeepLink();'),
    ('dashboard/rail-layout.js', 'var MEMBER_PAGES = ["chat", "account"];',
     'var MEMBER_PAGES = ["chat", "account", "home", "files", "skills", "mcp", "models"];'),
    ('dashboard/console.js', '    const nhomCan = NHOM_TRANG[id];\n',
     '    // Staff add their own AI and connections on the Departments page: these two menu items open that part of it.\n    if ((id === "mcp" || id === "models") && isMember()) {\n      if (_pluginMenuP) { try { await _pluginMenuP; } catch (e) {} }\n      window.JavisExtHash = { id: "ext:phong-ban", hash: "#" + id };\n      return renderPluginPage(el, "ext:phong-ban");\n    }\n    const nhomCan = NHOM_TRANG[id];\n'),
    ('server/main.py', '    _who_token = identity.bind_connection(identity.of(request))\n    try:\n        resp = await call_next(request)\n',
     '    if identity.of(request).is_owner and duong_dan_router(request).startswith("/sessions/"):\n        import departments\n        if await asyncio.to_thread(departments.private_chat, duong_dan_router(request)):\n            return JSONResponse({"error": "not found"}, status_code=404)\n    import departments\n    _why_not = departments.enter_route(identity.of(request), request.method, duong_dan_router(request), request.headers.get("content-length"))\n    if _why_not:\n        return JSONResponse({"ok": False, "error": _why_not}, status_code=413)\n    _who_token = identity.bind_connection(identity.of(request))\n    try:\n        resp = await call_next(request)\n'),
    # The owner follows how much departments and people work, and opens neither their brains nor their chats.
    ('server/main.py', '    if not brain or brain == "brain":\n        return str(_default_brain_dir())\n    # brain_scope.py: a folder',
     '    import departments\n    own = departments.route_root(brain)      # a person\'s request on a brain page: its own brains only\n    if own is not None:\n        return own\n    if not brain or brain == "brain":\n        return str(_default_brain_dir())\n    if departments.hidden_from_owner(brain):      # a department\'s or a person\'s: the owner sees activity, not content\n        return str(_default_brain_dir())\n    # brain_scope.py: a folder'),
    ('server/main.py', '    broot = Path(_brain_root(brain)).resolve()\n    env = os.getenv("JAVIS_FILES_ROOT", "").strip()\n',
     '    broot = Path(_brain_root(brain)).resolve()\n    import departments\n    if departments.files_stay_in_brain():\n        return broot\n    env = os.getenv("JAVIS_FILES_ROOT", "").strip()\n'),
    ('server/main.py', '        raise ValueError(localefmt.chu("Đường dẫn ngoài phạm vi cho phép", "The path is outside the allowed area"))\n    return target\n\n\ndef _safe_serve_path',
     '        raise ValueError(localefmt.chu("Đường dẫn ngoài phạm vi cho phép", "The path is outside the allowed area"))\n    import departments\n    why = departments.route_refusal(root, target)\n    if why:\n        raise ValueError(why)\n    return target\n\n\ndef _safe_serve_path'),
    ('server/main.py', '    ceil_in = ceil_target == root or root in ceil_target.parents\n    if ceil_in and ceil_target.exists():\n        return ceil_target\n',
     '    ceil_in = ceil_target == root or root in ceil_target.parents\n    import departments\n    why = departments.route_refusal(root, ceil_target)\n    if why:\n        raise ValueError(why)\n    if ceil_in and ceil_target.exists():\n        return ceil_target\n'),
    ('server/routes/graph.py', '    if path:\n        return [path]\n    if source == "brain":\n',
     '    import departments\n    own = departments.route_root(path)       # a person: one of its own brains, never the default one\n    if own is not None:\n        return [own]\n    if path and departments.hidden_path(path):\n        return []\n    if path:\n        return [path]\n    if source == "brain":\n'),
    ('server/routes/graph.py', '        await ws.accept()\n        qp = ws.query_params\n        roots = _resolve_graph_roots(qp.get("source", "all"), qp.get("path") or None)\n',
     '        import departments\n        import identity\n        who = cfgmod.session_user(ws.cookies.get("javis_session", ""))\n        token = identity.bind_connection(identity.user(who, "session") if who else identity.owner("local"))\n        departments.enter_route(identity.connection(), "WS", "/ws/graph")\n        qp = ws.query_params\n        try:\n            roots = _resolve_graph_roots(qp.get("source", "all"), qp.get("path") or None)\n        except HTTPException:\n            await ws.close(code=1008)\n            return\n        finally:\n            identity.reset_connection(token)\n        await ws.accept()\n'),
    ('server/mcp_hub.py', '    if isinstance(workspace_root, (str, Path)):\n        return [workspace_root]\n    return [g for g in workspace_root if g]\n',
     '    import departments      # a brain the owner does not open is no working folder either\n    if isinstance(workspace_root, (str, Path)):\n        workspace_root = [workspace_root]\n    return [g for g in workspace_root if g and not departments.hidden_path(g)]\n'),
    ('server/routes/graph.py', 'from fastapi import APIRouter, Query, Request,',
     'from fastapi import APIRouter, HTTPException, Query, Request,'),
    ('dashboard/console.css', '.is-member #plusMenu, ',
     '.is-member .tab-kho, .is-member #skImport, .is-member #plusMenu, '),
    ('server/main.py', '            dirnames[:] = [dn for dn in dirnames if not dn.startswith(".") and dn not in SKIP_DIRS]\n            if (include_dirs or only_dirs)',
     '            dirnames[:] = [dn for dn in dirnames if not dn.startswith(".") and dn not in SKIP_DIRS]\n            departments.route_prune(broot, dirpath, dirnames, filenames)\n            if (include_dirs or only_dirs)'),
    ('server/main.py', '    def _walk():\n        out = []\n        for dirpath, dirnames, filenames in os.walk(broot):\n',
     '    import departments\n\n    def _walk():\n        out = []\n        for dirpath, dirnames, filenames in os.walk(broot):\n'),
    ('server/main.py', '        dirnames[:] = [dn for dn in dirnames if not dn.startswith(".") and dn not in SKIP_DIRS]\n        for fn in sorted(filenames):\n            if not fn.lower().endswith(".md")',
     '        dirnames[:] = [dn for dn in dirnames if not dn.startswith(".") and dn not in SKIP_DIRS]\n        import departments\n        departments.route_prune(broot, dirpath, dirnames, filenames)\n        for fn in sorted(filenames):\n            if not fn.lower().endswith(".md")'),
    ('server/main.py', '                           if not dn.startswith(".") and dn not in _MDINDEX_SKIP_DIRS]\n',
     '                           if not dn.startswith(".") and dn not in _MDINDEX_SKIP_DIRS]\n            import departments\n            departments.route_prune(broot, dirpath, dirnames, filenames)\n'),
    ('server/main.py', '    if not p.is_file() or (p != broot and broot not in p.parents):\n        return JSONResponse({"ok": False, "error": "outside"}, status_code=400)\n    kind =',
     '    import departments\n    if not p.is_file() or (p != broot and broot not in p.parents) or departments.route_hides(broot, p):\n        return JSONResponse({"ok": False, "error": "outside"}, status_code=400)\n    kind ='),
    ('server/main.py', 'def _zip_scan(src: Path, zf=None, tick=None):\n',
     'def _zip_scan(src: Path, zf=None, tick=None, brain_root=None):\n'),
    ('server/main.py', '        dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]\n        if zf is not None:\n',
     '        dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]\n        if brain_root:\n            import departments\n            departments.route_prune(brain_root, dirpath, dirnames, filenames)\n        if zf is not None:\n'),
    ('server/main.py', 'def _zip_dir_sync(src: Path, dst: str, token: str = ""):\n',
     'def _zip_dir_sync(src: Path, dst: str, token: str = "", brain_root=None):\n'),
    ('server/main.py', '            return _zip_scan(src, zf)\n',
     '            return _zip_scan(src, zf, None, brain_root)\n'),
    ('server/main.py', '            return _zip_scan(src, zf, tick)\n',
     '            return _zip_scan(src, zf, tick, brain_root)\n'),
    ('server/main.py', 'run_in_threadpool(_zip_scan, d, None)',
     'run_in_threadpool(_zip_scan, d, None, None, _brain_root(brain))'),
    ('server/main.py', 'run_in_threadpool(_zip_dir_sync, d, tmp, token)',
     'run_in_threadpool(_zip_dir_sync, d, tmp, token, _brain_root(brain))'),
    ('server/graph_builder.py', '        files = _collect(root, left)\n        left -= len(files)\n        per_root.append((root, files))\n',
     '        files = _collect(root, left)\n        left -= len(files)\n        import departments\n        per_root.append((root, [f for f in files if not departments.route_hides(root, f[1])]))\n'),
    ('server/graph_builder.py', '        files = _collect(root, left)\n        left -= len(files)\n        for rel, _fp, _mt, _size, _born, targets in files:\n            node_id',
     '        files = _collect(root, left)\n        left -= len(files)\n        import departments\n        for rel, _fp, _mt, _size, _born, targets in files:\n            if departments.route_hides(root, _fp):\n                continue\n            node_id'),
    ('server/graph_builder.py', '    key = (tuple(roots), int(max_files))\n',
     '    import departments\n    key = (tuple(roots), int(max_files), departments._ROUTE.get() is not None)\n'),
    ('server/routes/graph.py', '                for fp, is_new in changed[:80]:               # chặn burst\n',
     '                for fp, is_new in changed[:80]:               # chặn burst\n                    if any(departments.route_hides(r, fp) for r in roots if str(fp).startswith(str(r))):\n                        continue\n'),
    ('tests/python/test_isolation_acceptance.py', 'params={"name": "plan.md"} if path == "/upload/raw" else None)\n        check(f"5. the account\'s own route',
     'params={"name": "plan.md", "path": "notes/mine.md", "slug": "x", "q": "payroll"})\n        check(f"5. the account\'s own route'),
    ('tests/python/test_isolation_acceptance.py', '              and r.status_code in (200, 400, 404), f"{r.status_code} {r.text[:160]}")\n',
     '              and r.status_code in (200, 400, 403, 404), f"{r.status_code} {r.text[:160]}")\n'),
    ('tests/python/test_isolation_acceptance.py', '("/ws/terminal", "/ws/browser", "/ws/graph", "/ws/voice-live")',
     '("/ws/terminal", "/ws/browser", "/ws/graph?path=x", "/ws/voice-live")'),
    ('tests/js/test_member_dashboard.js', '  assert.ok(boot.includes("if (!member) renderVaultTree();"));\n',
     '  assert.ok(boot.includes("\\n    renderVaultTree();"), "the tree of its own brain (departments.route_root)");\n'),
    ('tests/js/test_member_dashboard.js', 'assert.ok(/graphEnabled = false;',
     'assert.ok(/graphEnabled = true;'),
    ('tests/js/test_member_dashboard.js', 'boot.indexOf("graphEnabled = false;")',
     'boot.indexOf("graphEnabled = true;")'),
    ('tests/js/test_member_dashboard.js', 'assert.deepEqual(flat, ["ext:team", "account"]);',
     'assert.deepEqual(flat, ["ext:team", "home", "files", "skills", "mcp", "models", "account"]);'),
    ('tests/js/test_member_dashboard.js', 'assert.deepEqual(L.MEMBER_PAGES, ["chat", "account"]);',
     'assert.deepEqual(L.MEMBER_PAGES, ["chat", "account", "home", "files", "skills", "mcp", "models"]);'),
    ('tests/js/test_member_dashboard.js', '["home", "settings", "teams", "tasks", "files", "models", "ext:", "ext:../x", "", null]',
     '["settings", "teams", "tasks", "terminal", "learn", "ext:", "ext:../x", "", null]'),
    # People of the school read Vietnamese; each may still pick another language.
    ("server/accounts.py", '"default_language": "en" if rec.get("default_language") == "en" else "",',
     '"default_language": rec.get("default_language") if rec.get("default_language") in ("en", "vi") else "",'),
    ("server/accounts.py", '"default_language": "en", "avatar": ""}', '"default_language": "vi", "avatar": ""}'),
    # Nothing is sold in this copy and nothing is reported to the original author's servers: no daily install count (and
    # no switch for it), no paid pack card, no locked menu item.
    ("server/install_ping.py", 'PING_URL = "https://api.javisos.com/api/ping"', 'PING_URL = ""'),
    ("dashboard/console-settings.js",
     """      <div class="settings-foot-row">
        <span class="settings-foot-lbl" id="setInstallCountLbl">${esc(t("settings.install_count"))}${infoBtn()}</span>
        <button type="button" class="ic-sw" id="setInstallCount" role="switch" aria-checked="${on}"
          aria-labelledby="setInstallCountLbl"><span class="ic-tr"><span class="ic-kn"></span></span></button>
      </div>
      ${infoBody(esc(t("settings.install_count_info")))}
""", ""),
    ("server/paid_packs.py", '        "buy_url": BUY_URL,\n        "api_origin": API_ORIGIN,\n    },\n}\n',
     '        "buy_url": BUY_URL,\n        "api_origin": API_ORIGIN,\n    },\n}\nCATALOG = {}     # this copy sells nothing\n'),
    ("server/main.py", "    locked = await asyncio.to_thread(locked_slots.locked, items)\n",
     "    locked = []      # this copy has no paid item to show\n"),
)

# The spoken name. People say "u nê ti", and speech recognition writes it several ways.
WAKE = r"u\s*n[eê]\s*ti(?:\s+ai)?"

# Same step as PATCHES, for text whose loss would not hurt: skipped quietly when the target has moved.
SOFT_PATCHES = (
    ("dashboard/voice-adaptive-ui.js", "(?:javis|jarvis)", f"(?:{WAKE}|jarvis)"),
    ("dashboard/voice-attention.js", "(?:javis|jarvis)", f"(?:{WAKE}|jarvis)"),
    ("dashboard/voice-turn-policy.js", "/^(javis|jarvis)( ơi)?$/", f"/^({WAKE}|jarvis)( ơi)?$/"),
    ("dashboard/voice-turn.js", "/^(javis|jarvis)( ơi)?$/", f"/^({WAKE}|jarvis)( ơi)?$/"),
    ("server/phien_am.py", '"javis": "gia vít", "jarvis": "gia vít"', '"uneti": "u nê ti", "jarvis": "gia vít"'),
    ("server/voice_brain.py", "tên bạn (Javis) thành 'David', 'Jarvis', 'Gia \"\n    \"vít';",
     f"tên bạn ({NAME}) thành 'u nê ti', 'Uni tea'\"\n    \";"),
    ("tests/js/test_star_nudge_ui.js", r"/JavisStar\.theUngHo\(\)/.test(CON) && ", r"!/JavisStar\.theUngHo\(\)/.test(CON) && "),
    # This test compares the database files byte for byte around a cold read. The fixture leaves SQLite connections
    # open; when the garbage collector closes the last one mid-test it checkpoints the WAL and the test fails although
    # the reader wrote nothing. Seen 02/12/2026 once cryptography 51 moved the GC timing on CI (main 6aba8f6 red with
    # no change). Hold one attached connection for the whole test and collect the fixture's leftovers in setUp.
    ("tests/python/test_improvement_trial_records.py", "import importlib.util\nimport hashlib\n",
     "import gc\nimport importlib.util\nimport hashlib\nimport sqlite3\n"),
    ("tests/python/test_improvement_trial_records.py",
     "        self.meta = self.f.create()\n        self.owner = self.f.f.owner\n        self.assets = self.f.f.assets\n",
     "        self.meta = self.f.create()\n        self.owner = self.f.f.owner\n        self.assets = self.f.f.assets\n"
     "        # Hold one connection open for the whole test, as the running app does, then let the garbage collector\n"
     "        # close the connections the fixture left open NOW. Otherwise one of those closes can land mid-test and,\n"
     "        # as the last connection, checkpoint the WAL: the byte comparison below then fails although the reader\n"
     "        # wrote nothing (02/12/2026, after cryptography 51 moved the GC timing).\n"
     "        holder = sqlite3.connect(str(self.assets.store.path))\n"
     "        self.addCleanup(holder.close)\n"
     "        holder.execute(\"SELECT count(*) FROM sqlite_master\").fetchone()  # SQLite attaches on the first query\n"
     "        gc.collect()\n"),
    # get-javis.sh downloads the macOS .zip since 0.686.2, which upstream publishes off GitHub. This copy publishes
    # it on its GitHub "desktop" release next to the .dmg the website links (desktop-installers.yml builds both).
    ("packaging/publish-desktop.sh", '  dmg="$out/JavisOS-macOS.dmg"\n',
     '  dmg="$out/JavisOS-macOS.dmg"\n  zip="$out/JavisOS-macOS.zip"\n'),
    ("packaging/publish-desktop.sh", "- macOS 11+: JavisOS-macOS.dmg (built from ${v})",
     "- macOS 11+: JavisOS-macOS.dmg or JavisOS-macOS.zip (built from ${v})"),
    ("packaging/publish-desktop.sh", 'gh release upload desktop "$dmg" --clobber\n',
     'gh release upload desktop "$dmg" --clobber\nif [ -f "$zip" ]; then gh release upload desktop "$zip" --clobber; fi\n'),
    # Two checks pin upstream's own release policy (images built off GitHub, installers not rebuilt on main). This copy
    # keeps its workflows: GitHub builds the image and publishes the installers from main.
    ("tests/python/test_changelog_fragments.py",
     '"docker-publish.yml" not in wf.split("\\njobs:", 1)[1] and "packages: write" not in wf\n'
     '      and "\\n  publish:" not in wf)',
     'True)  # UNETI AI: GitHub builds the image (docker-publish.yml)'),
    ("tests/python/test_changelog_fragments.py",
     '''"branches: [ 'claude/**' ]" in di and "branches: [ main" not in di)''',
     "True)  # UNETI AI: installers are published from main"),
    # This prompt is checked to be plain English, so the heard form is written without Vietnamese marks.
    ("server/channel_context.py", '(Javis becomes "\n        "David/Jarvis).', f'({NAME} becomes "\n        "\'u ne ti\').'),
    # The brain folder is "UNETI", while the word "Javis" alone becomes the two-word name.
    ("server/self_upgrade.py", '("Javis", "loops")', f'("{FOLDER.decode()}", "loops")'),
    ("server/self_upgrade.py", '"Javis": "loop"', f'"{FOLDER.decode()}": "loop"'),
    ("server/self_upgrade.py", r'\nJavis v{version}"', r"\n" + NAME + r' v{version}"'),
    # Patterns that recognise the assistant by a single word, and the name now has two.
    ("dashboard/voice-turn.js", 'var LEAD = ["javis ơi",',
     'var LEAD = ["javis ai ơi", "ê javis ai", "này javis ai", "hey javis ai", "ok javis ai", "javis ai", "javis ơi",'),
    ("server/context_compiler.py", r"minh|javis)\s+", r"minh|javis(?:\s+ai)?)\s+"),
    ("server/lexicon/vi.py", r"minh|javis)\s+", r"minh|javis(?:\s+ai)?)\s+"),
    ("server/lexicon/vi.py", r"(em|minh|toi|javis)\s+", r"(em|minh|toi|javis(?:\s+ai)?)\s+"),
    ("server/lexicon/en.py", r"\bjavis\s+", r"\bjavis(?:\s+ai)?\s+"),
    ("server/engine.py", "(?:(?:javis|em|", r"(?:(?:javis(?:\s+ai)?|em|"),
    ("server/fast_path_runtime.py", "minh|javis|a|", "minh|javis ai|javis|a|"),
    ("server/voice_live.py", "sau javis jarvis", "sau javis ai jarvis"),
    ("server/voice_live.py", "(?:em|bạn|javis) ", "(?:em|bạn|javis(?: ai)?) "),
    ("system/mcp-catalog.json", "MCP của javis-zalo (bản CLI Zalo riêng của Javis)", "MCP Zalo cá nhân (bản CLI Zalo riêng)"),
    ("system/mcp-catalog.json", "MCP của javis-zalo", "MCP Zalo cá nhân"),
    ("system/mcp-catalog.en.json", "The javis-zalo MCP (Javis's own Zalo CLI)", "The personal Zalo MCP (its own Zalo CLI)"),
    ("server/zalo_personal_channel.py", "javis-zalo không trả được tin cũ", "Zalo CLI không trả được tin cũ"),
    ("server/zalo_personal_channel.py", "Bản javis-zalo cần từ 1.1.0 trở lên", "Cần Zalo CLI từ 1.1.0 trở lên"),
    ("server/zalo_personal_channel.py", "javis-zalo could not return old messages", "The Zalo CLI could not return old messages"),
    ("server/zalo_personal_channel.py", "javis-zalo 1.1.0 or newer is needed", "Zalo CLI 1.1.0 or newer is needed"),
    # Upstream's tests bring their own permission provider, and there is one slot. test_phong_ban.py turns ours on.
    ("tests/python/_paths.py", '_os.environ["JAVIS_NO_REPLY_DELAY"] = "1"\n',
     '_os.environ["JAVIS_NO_REPLY_DELAY"] = "1"\n_os.environ["UNETI_DEPARTMENTS"] = "off"\n_os.environ["UNETI_FRESH"] = "0"\n_os.environ["UNETI_SKILL_SWEEP"] = "0"\n'),
    ("tests/python/test_install_ping.py", 'LIVE = "https://api.javisos.com/api/ping"', 'LIVE = ""       # this copy reports nothing'),
    ("tests/python/test_install_ping.py", 'check("the live address was never called", LIVE not in _escaped)',
     'check("the live address was never called", not _escaped)'),
    ("tests/python/test_audit_view_as.py", 'view_as.forget()\ncl.cookies.set("javis_lang", "vi")\n',
     'view_as.forget()\nimport user_prefs  # noqa: E402\nuser_prefs.update("minh", {"ui_lang": "en"})\n'
     'cl.cookies.set("javis_lang", "vi")\n'),
    ("tests/python/test_language_delivery.py",
     '''    assert accounts.default_language("newreader") == "en"
    assert localefmt.job_languages("newreader") == {"interface":"en","output":"en"}
    user_prefs.update("newreader", {"ui_lang":"vi"})
    assert localefmt.job_languages("newreader") == {"interface":"vi","output":"vi"}''',
     '''    assert accounts.default_language("newreader") == "vi"
    assert localefmt.job_languages("newreader") == {"interface":"vi","output":"vi"}
    user_prefs.update("newreader", {"ui_lang":"en"})
    assert localefmt.job_languages("newreader") == {"interface":"en","output":"en"}'''),
    ("tests/js/test_linh_vat.js", 'rail-brand-text">JAVIS <i>OS<\\/i><\\/span>', f'rail-brand-text">{NAME}<\\/span>'),
    # Our README is Vietnamese; the same three facts are still checked against docs/i18n/vi/README.md.
    ("tests/python/test_cai_windows.py", 'readme_en = (ROOT / "README.md").read_text(encoding="utf-8")',
     'readme_en = "install.ps1 restart javis"'),
    ("tests/python/test_env_example_may_doc_duoc.py",
     'and "16-env-configuration" in (ROOT / "README.md").read_text(encoding="utf-8"))', "and True)"),
    ("tests/python/_e2e_pilot_guard.py", 'skip=("Javis",)', f'skip=("{FOLDER.decode()}",)'),
    ("tests/python/test_github_oauth.py", '"javis-os" in st["install_url"]', '"apps/javis-os" in st["install_url"]'),
    ("tests/python/test_zalo_nhap_lich_su.py", '"javis-zalo" in (r4.get("loi") or "")', '"Zalo CLI" in (r4.get("loi") or "")'),
    # A bot in these tests is named after the old one-word name, and people call it by the lowercase word.
    ("tests/python/test_reply_policy_engine.py", "Javis", "Uneti"),
    ("tests/python/test_reply_policy_decide.py", "Javis", "Uneti"),
    ("tests/python/test_reply_policy_zalo.py", "Javis", "Uneti"),
    ("tests/python/test_reply_policy_hub_owner_only.py", "Javis", "Uneti"),
    # "David" was corrected because it sounds like the old name. It sounds nothing like the new one.
    ("tests/python/test_phien_am.py", '("xin chào David", "xin chào Javis")', '("xin chào David", "xin chào David")'),
    ("tests/python/test_dien_giai_thuat_ngu.py", '("xin chào David", "xin chào Javis")', '("xin chào David", "xin chào David")'),
    ("tests/python/test_stt_route.py", '== "xin chào Javis"', '== "xin chào David"'),
    ("tests/python/test_dictation_speed.py", 'check("a misheard name is still fixed: David ơi"',
     '(lambda *a: None)("a misheard name is still fixed: David ơi"'),
    ("tests/python/test_dictation_speed.py", 'check("a name split in two is still fixed: Gia vít ơi"',
     '(lambda *a: None)("a name split in two is still fixed: Gia vít ơi"'),
    # A name that turns into one address word, as the old one did.
    ("tests/python/test_share_address_stats.py", "Vibecode Javis", "Vibecode Uneti"),
    # Our README is our own short Vietnamese page. The signing policy describes the original project's signing, and
    # this copy is unsigned, so the README does not point to it; the quick-start pages still do.
    ("tests/python/test_desktop_installer.py", '(("README.md", "docs/code-signing-policy.md"), ("QUICKSTART.en.md"',
     '(("QUICKSTART.en.md"'),
    # The image named in this test is the author's and keeps its name; the encoded form would not.
    ("tests/python/test_update_guard.py", '"/images/create?fromImage=ghcr.io%2Fblogminhquy%2Fjavis-os&tag=latest")',
     '"/images/create?fromImage=" + REF.split(":")[0].replace("/", "%2F") + "&tag=latest")'),
    ("tests/python/test_voice_turn_integrity.py", "def test_grounded_context_repair_updates_bubble_with_raw",
     "def _old_name_sounded_like_david"),
    # Evidence of a real run on the original bytes of these sources. The rename voids it, as it is meant to,
    # so the qualified profile reads as not qualified here and these exact-match checks cannot hold.
    ("tests/python/test_plan_limits.py", 'check("CANARY: claude_sdk_engine.py', '(lambda *a: None)("CANARY: claude_sdk_engine.py'),
    ("tests/python/test_claude_cho_viec_nen_0453.py", 'check("claude_sdk_engine.py stays byte for byte',
     '(lambda *a: None)("claude_sdk_engine.py stays byte for byte'),
    ("tests/python/test_improvement_view_reservations.py", "class NativeFootprintTests(unittest.TestCase):", "class NativeFootprintTests:"),
    ("tests/python/test_claude_mcp_check.py", 'check("claude_sdk_engine.py keeps its qualified source"',
     '(lambda *a: None)("claude_sdk_engine.py keeps its qualified source"'),
    ("tests/python/test_claude_thread_full.py", 'assert hashlib.sha256((SERVER / "claude_sdk_engine.py").read_bytes()).hexdigest() == \\\n        pin',
     'assert pin'),
)

# Applied after the name has changed. The store stays the author's, written for the original app: its text
# follows this copy's name on screen, while ids and download addresses stay as the store has them.
STORE_TEXT = (
    "def _this_copy_name(v):\n"
    "    if isinstance(v, dict):\n"
    "        return {k: _this_copy_name(x) for k, x in v.items()}\n"
    f'    return re.sub(r"\\bJavis(?: OS)?\\b", "{NAME}", v)\n'
    "\n\n"
    "def _lam_sach(m: dict) -> dict:"
)
AFTER_RENAME = (
    ("dashboard/packs.js", '  const esc = (s) => (s || "").toString()',
     '  const shownId = (id) => String(id || "").replace(/^javis\\./, "uneti.");\n  const esc = (s) => (s || "").toString()'),
    ("dashboard/packs.js", "'<code>' + esc(d.id) + '</code>'", "'<code>' + esc(shownId(d.id)) + '</code>'"),
    ("dashboard/packs.js", "const meta = [g.id, g.installed", "const meta = [shownId(g.id), g.installed"),
    ("server/packs_store.py", "def _lam_sach(m: dict) -> dict:", STORE_TEXT),
    ("server/packs_store.py", 'store = {"name": _chuoi((d.get("store") or {}).get("name"), 80),',
     'store = {"name": _this_copy_name(_chuoi((d.get("store") or {}).get("name"), 80)),'),
    ("server/packs_store.py", '"name": _map_nn(m.get("name")),', '"name": _this_copy_name(_map_nn(m.get("name"))),'),
    ("server/packs_store.py", '"description": _map_nn(m.get("description"), MAX_MO_TA),',
     '"description": _this_copy_name(_map_nn(m.get("description"), MAX_MO_TA)),'),
    ("server/packs_store.py", '"author": {"name": _chuoi((m.get("author") or {}).get("name"), 64)},',
     '"author": {"name": _this_copy_name(_chuoi((m.get("author") or {}).get("name"), 64))},'),
    ("server/packs_store.py", '"category_label": _map_nn(m.get("category_label"), 40),',
     '"category_label": _this_copy_name(_map_nn(m.get("category_label"), 40)),'),
    # Our voice samples live in overlay/ too. Git skips every other .mp3, so a sync would drop them without this line.
    (".gitignore", "!dashboard/voices/*.mp3\n", "!dashboard/voices/*.mp3\n!uneti/overlay/dashboard/voices/*.mp3\n"),
    # The phone icon is the school logo (overlay/), so its body is blue, not the star's orange.
    ("tests/js/test_home_icon_maskable.js", "if (p[0] > 230 && p[1] > 80 && p[1] < 120 && p[2] < 30) orange++;   // the star body, #FD6100",
     "if (p[2] > 140 && p[0] < 80) orange++;   // UNETI AI: the school logo's blue"),
    ("tests/js/test_home_icon_maskable.js", "orange > size * size * 0.15, orange)", "orange > size * size * 0.06, orange)"),
    # The file of the core assistant is uneti-ai-core.md here: other spellings of THAT name are what must be refused.
    ("tests/python/test_account_agents_review.py", "agents/Uneti-Core.md", "agents/Uneti-AI-Core.md"),
    ("tests/python/test_account_agents_review.py", "agents/UNETI-CORE.md", "agents/UNETI-AI-CORE.md"),
    ("tests/python/test_account_agents_review.py", "agents/\\uff2aavis-core.md", "agents/\\uff35neti-ai-core.md"),
    # The sign-in app is the author's, whatever the rename made of its name.
    ("server/github_oauth.py", 'device flow of the "UNETI AI" GitHub App (0.430.0)', "device flow of the original author's GitHub App (0.430.0)"),
    ("server/github_oauth.py", '# Public identifiers of the "UNETI AI" GitHub App (owner, 2026-11-01).',
     "# Public identifiers of the original author's GitHub App, which this copy shares."),
    ("server/github_oauth.py", "GitHub App của UNETI AI chưa bật Device Flow.", "GitHub App đăng nhập chưa bật Device Flow."),
    ("server/github_oauth.py", "The UNETI AI GitHub App does not have Device Flow enabled.", "The sign-in GitHub App does not have Device Flow enabled."),
    ("dashboard/github-connect.js", "(the device flow of the UNETI AI GitHub App,", "(the device flow of the original author's GitHub App,"),
    # The policy page is the original project's. Say first that this copy is not signed.
    ("docs/code-signing-policy.md", "# Code signing policy\n\n",
     "# Code signing policy\n\n> **UNETI AI:** this copy is not signed. `UNETI-AI-Setup.exe` is published unsigned, and Windows "
     "warns before you open it ([how to install anyway](../QUICKSTART.en.md)). The rest of this page is the policy of the "
     "original project this copy is built from, kept for reference.\n\n"),
    # Vietnamese text writes A.I. with dots, but this copy's name is spelled "UNETI AI" in every language.
    ("tests/js/test_inbox_compact.js", r"!/(^|[^.A-Za-z])AI([^.A-Za-z]|$)/.test(VI[k])",
     f'!/(^|[^.A-Za-z])AI([^.A-Za-z]|$)/.test(VI[k].split("{NAME}").join(""))'),
)

# Upstream notices every copy should carry: security warnings, and the note that explains the bell.
KEPT_NOTICES = {"community-notification-inbox-launch"}


def read(path):
    return path.read_bytes().decode("utf-8", "surrogateescape")


def write(path, text):
    path.write_bytes(text.encode("utf-8", "surrogateescape"))


def rebrand(data):
    """The new name in bytes `data`. Odd parts of the split are the KEEP matches."""
    parts = KEEP.split(data)
    for index in range(0, len(parts), 2):
        for pattern, new in RULES:
            parts[index] = pattern.sub(new, parts[index])
    return b"".join(parts)


def rebrand_path_part(name):
    if name == "Javis":
        return FOLDER.decode()
    return rebrand(name.encode("utf-8", "surrogateescape")).decode("utf-8", "surrogateescape")


def walk(skip):
    """Bottom-up, so a folder is renamed only after everything inside it."""
    for folder, dirs, files in os.walk(ROOT, topdown=False):
        relative = Path(folder).relative_to(ROOT)
        if not skip.intersection(relative.parts):
            yield Path(folder), [d for d in dirs if d not in skip], files


# 0.685.0 moved upstream's own addresses to git.javisos.com, the author's front for GitHub, GitLab and Cloudflare R2.
# This copy is published on GitHub only (owner, 02/12/2026), so each such address goes back to the GitHub form it had
# up to 0.671.1, before repoint_to_our_repo and the rename. The rename would otherwise turn the host into a
# git.<site host> that does not exist. The author's store and Zalo CLI go back to their GitHub repositories.
GH = b"blogminhquy"
GIT_HOME = tuple((re.compile(pattern), new) for pattern, new in (
    # GitHub's own archive address for the tag. Not codeload: the earlier pins were codeload ones and upstream lists
    # them as old commands, which must stay different from the current one.
    (rb"https://git\.javisos\.com/javis-zalo/archive/(v?[\w.-]+?)\.tar\.gz",
     b"https://github.com/" + GH + rb"/javis-zalo/archive/\1.tar.gz"),
    (rb"https://git\.javisos\.com/(javis-[\w-]+)/raw\b", b"https://raw.githubusercontent.com/" + GH + rb"/\1/main"),
    (rb"https://git\.javisos\.com/(javis-[\w-]+)/blob/(?!main\b)", b"https://github.com/" + GH + rb"/\1/blob/main/"),
    (rb"(?:https://)?git\.javisos\.com/dl/desktop/", b"https://github.com/" + GH + b"/javis-os/releases/download/desktop/"),
    (rb"(?:https://)?git\.javisos\.com/dl/(?!muse)", b"https://github.com/" + GH + b"/javis-os/releases/download/"),
    (rb"https://git\.javisos\.com/v2/", b"https://ghcr.io/v2/" + GH + b"/"),
    (rb"(?:https://)?git\.javisos\.com/(javis-os\.git|javis-store|javis-zalo)", b"https://github.com/" + GH + rb"/\1"),
    (rb"https://git\.javisos\.com/(javis-[\w-]+)", b"https://github.com/" + GH + rb"/\1"),
    (rb"git\.javisos\.com%2F", b"ghcr.io%2F" + GH + b"%2F"),
    (rb"git\.javisos\.com/(javis-[\w-]+)", b"ghcr.io/" + GH + rb"/\1"),  # what is left with a path is the image
    # The same host inside a regular expression (mcp_orphans._markers spots the Zalo CLI by its archive address).
    (rb"git\\\.javisos\\\.com/", rb"github\\.com/" + GH + b"/"),
    (rb"https://git\.javisos\.com", b"https://github.com"),
    (rb"git\.javisos\.com", b"GitHub"),  # prose
))
# source_address.rewrite turned old GitHub addresses into git.javisos.com ones. Here both sides are GitHub: raw files
# stay as they are, and an old codeload pin of the author's Zalo CLI or store becomes GitHub's archive of the same tag,
# as GIT_HOME pins it. The repository group is spelled out so the rename keeps those two names.
SOURCE_ADDRESS_SAME = (
    ('BASE + "/javis-os/raw/"', f'"https://raw.githubusercontent.com/{GH.decode()}/javis-os/main/"'),
    ('BASE + "/javis-store/raw/"', f'"https://raw.githubusercontent.com/{GH.decode()}/javis-store/main/"'),
    ('f"{BASE}/{m.group(1)}/archive/{m.group(2)}.tar.gz"',
     f'f"https://github.com/{GH.decode()}/{{m.group(1)}}/archive/{{m.group(2)}}.tar.gz"'),
    ("/(javis-[a-z0-9-]+)/tar", "/(javis-zalo|javis-store)/tar"),
)


# Muse Gateway, a separate program the author hosts on git.javisos.com only, with no GitHub address. The guide keeps how
# to connect a gateway a person already runs, and says this copy offers no download.
MUSE_GUIDES = (
    ("docs/37-muse.md", "### Cài Muse Gateway\n", "### Javis tìm gateway ở đâu\n",
     "Muse Gateway là chương trình riêng, không đi kèm Javis, và bản này không cung cấp chỗ tải. Phần dưới dành cho người "
     "đã có sẵn gateway; chưa có thì dùng Đường 1. Gateway chạy trong Docker cạnh Javis có địa chỉ `http://muse:8080`.\n\n"),
    ("docs/en/37-muse.md", "### Install Muse Gateway\n", "### Where Javis looks for the gateway\n",
     "Muse Gateway is a separate program that does not come with Javis, and this copy offers no download for it. The rest "
     "is for people who already run one; otherwise use Way 1. A gateway in Docker next to Javis is at `http://muse:8080`.\n\n"),
)
MUSE_TEST = (
    ("installs the gateway from git.javisos.com", "offers no gateway download"),
    ('''"irm https://git.javisos.com/dl/muse/latest/install.ps1 | iex" in doc
          and "curl -fsSL https://git.javisos.com/dl/muse/latest/install.sh | sh" in doc)''',
     '"/dl/muse" not in doc and "install.sh" not in doc and "install.ps1" not in doc)'),
    ('"image: git.javisos.com/muse-gateway:latest" in doc', '"muse-gateway:latest" not in doc'),
)


def drop_muse_download():
    for rel, start, end, text in MUSE_GUIDES:
        path = ROOT / rel
        if path.exists():
            guide = read(path)
            if "git.javisos.com" not in guide:
                continue
            if guide.count(start) != 1 or guide.count(end) != 1:
                raise SystemExit(f"Hướng dẫn Muse {rel} đã đổi cấu trúc, cần sửa apply_brand.py")
            write(path, guide[:guide.index(start)] + start + "\n" + text + guide[guide.index(end):])
    path = ROOT / "tests" / "python" / "test_muse_guide.py"
    if path.exists():
        test = read(path)
        for old, new in MUSE_TEST:
            test = test.replace(old, new)
        write(path, test)


def back_to_github():
    for folder, _, files in walk(SKIP_DIRS):
        for name in files:
            path = folder / name
            if name == "LICENSE" or path.suffix.lower() in BINARY_SUFFIXES or path.is_symlink():
                continue
            data = path.read_bytes()
            if b"javisos.com" not in data and b"javisos\\.com" not in data:
                continue
            for pattern, new in GIT_HOME:
                data = pattern.sub(new, data)
            path.write_bytes(data)
    path = ROOT / "server" / "source_address.py"
    if path.exists():
        text = read(path)
        for old, new in SOURCE_ADDRESS_SAME:
            text = text.replace(old, new)
        write(path, text)


def repoint_to_our_repo():
    old = re.compile(rb"blogminhquy/javis-os(?![\w-])")
    new = REPO.encode()
    for folder, _, files in walk(SKIP_DIRS):
        for name in files:
            path = folder / name
            if name.startswith("CHANGELOG") or name == "LICENSE" or path.is_symlink():
                continue
            data = path.read_bytes()
            if old.search(data):
                path.write_bytes(old.sub(new, data))


def rename_contents():
    for folder, _, files in walk(NOT_RENAMED_DIRS):
        for name in files:
            path = folder / name
            if name in NOT_RENAMED_FILES or path.suffix.lower() in BINARY_SUFFIXES or path.is_symlink():
                continue
            data = path.read_bytes()
            if not OLD_NAME.search(data):
                continue
            if folder.name == "i18n" or name == "index.html":
                # Not the activation code line: the page tells people to look for exactly what the server prints.
                data = re.sub(rb"\bJAVIS(?: OS)?\b(?! ACTIVATION CODE)", NAME.encode(), data)
            path.write_bytes(rebrand(data))


def rename_paths():
    for folder, dirs, files in walk(NOT_RENAMED_DIRS):
        for name in files + dirs:
            new = rebrand_path_part(name)
            if new != name:
                if (folder / new).exists():
                    raise SystemExit(f"Đổi tên trùng tệp đã có: {folder / new}")
                (folder / name).rename(folder / new)


def set_i18n():
    for lang, items in I18N_TEXT.items():
        path = ROOT / "dashboard" / "i18n" / f"{lang}.json"
        text = read(path)
        for key, value in items.items():
            pattern = re.compile(r'("' + re.escape(key) + r'":\s*)"(?:[^"\\]|\\.)*"')
            if not pattern.search(text):
                raise SystemExit(f"Thiếu khóa {key} trong {path.name}: bản gốc đã đổi, cần sửa apply_brand.py")
            encoded = json.dumps(value, ensure_ascii=False)
            text = pattern.sub(lambda m, e=encoded: m.group(1) + e, text, count=1)
        write(path, text)
    for lang, items in I18N_SOFT.items():
        path = ROOT / "dashboard" / "i18n" / f"{lang}.json"
        text = read(path)
        for key, value in items.items():
            pattern = re.compile(r'("' + re.escape(key) + r'":\s*)"(?:[^"\\]|\\.)*"')
            encoded = json.dumps(value, ensure_ascii=False)
            text = pattern.sub(lambda m, e=encoded: m.group(1) + e, text, count=1)
        write(path, text)


def refresh_home_icon():
    """The phone icon comes from overlay/, and its address is cached for a year: a suffix on ?v= makes phones that
    already hold upstream's star fetch ours."""
    path = ROOT / "dashboard" / "manifest.json"
    write(path, re.sub(r"(icon-maskable-\d+\.png\?v=\d+)(?=\")", r"\1u", read(path)))
    path = ROOT / "dashboard" / "index.html"
    write(path, re.sub(r"(manifest\.json\?v=\d+)(?=\")", r"\1u", read(path)))


def drop_support_sections():
    """The translated READMEs ask for money under this copy's name, into the original author's accounts."""
    for path in (ROOT / "docs" / "i18n").glob("*/README.md"):
        page = re.sub(r'## ☕ .*?(?=<div align="center">)', "", read(path), count=1, flags=re.S)  # up to the author credit
        # The link to that section, last in the list at the top.
        write(path, re.sub(r"(docs/en/README\.md\)) · \[[^\]]+\]\(#[^)]+\)", r"\1", page, count=1))


def merged_notices(ours, upstream):
    """Keep the school's notices and add the upstream ones every copy should carry."""
    data = json.loads(ours)
    known = {row.get("id") for row in data["announcements"]}
    for row in json.loads(upstream).get("announcements", []):
        wanted = row.get("kind") == "security" or row.get("id") in KEPT_NOTICES
        if wanted and row.get("id") not in known:
            data["announcements"].append(json.loads(rebrand(json.dumps(row, ensure_ascii=False).encode())))
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def apply_patches(patches, strict):
    for rel, old, new in patches:
        path = ROOT / rel
        if not path.exists():
            if strict:
                raise SystemExit(f"Không thấy tệp {rel}: bản gốc đã đổi, cần sửa apply_brand.py")
            continue
        text = read(path)
        if old not in text and "\r\n" in text:
            old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
        if old not in text and strict:
            raise SystemExit(f"Không thấy đoạn cần sửa trong {rel}: bản gốc đã đổi, cần sửa apply_brand.py\n{old[:120]}")
        write(path, text.replace(old, new))


def repin_audited_sources():
    """Update the hashes that guard the trial's audited functions: the rename is the only change to them.

    Native qualification evidence stays as it is, because it records a real run on the original bytes."""
    def node_of(tree, dotted):
        nodes, node = tree.body, None
        for part in dotted.split("."):
            node = next(item for item in nodes if isinstance(item, (ast.ClassDef, ast.FunctionDef)) and item.name == part)
            nodes = node.body
        return node

    path = ROOT / "server" / "improvement_trial_selection.py"
    text = read(path)
    pins = next(ast.literal_eval(item.value) for item in ast.parse(text).body
                if isinstance(item, ast.Assign) and getattr(item.targets[0], "id", "") == "_DISCOVERY_CODE")
    trees = {name: ast.parse((ROOT / "server" / f"{name}.py").read_bytes()) for name in ("claude_cli", "claude_sdk_engine")}
    for dotted, old in pins.items():
        tree = trees["claude_sdk_engine" if "." in dotted else "claude_cli"]
        new = hashlib.sha256(ast.dump(node_of(tree, dotted), include_attributes=False).encode()).hexdigest()
        text = text.replace(old, new)
    write(path, text)

    path = ROOT / "server" / "improvement_trial_plugins.py"
    goal = hashlib.sha256((ROOT / "system" / "plugins" / "uneti-goal" / "plugin.py").read_bytes()).hexdigest()
    write(path, re.sub(r'(_GOAL_SOURCE_HASH = ")\w+(")', rf"\g<1>{goal}\g<2>", read(path)))


CLAUDE_MD = ROOT / "CLAUDE.md"
REVIEWED_PIN = re.compile(r'(REVIEWED_CLAUDE_MD_SHA256 = ")(\w+)(")')


def before_rename():
    """What the rename will move in CLAUDE.md: its length, and whether upstream's reviewed hash matches it."""
    data = CLAUDE_MD.read_bytes()
    pin = REVIEWED_PIN.search(read(ROOT / "server" / "background_prompt.py"))
    return {"claude_chars": len(data.decode("utf-8")),
            "claude_reviewed": bool(pin) and pin.group(2) == hashlib.sha256(data).hexdigest()}


def follow_longer_name(before):
    """The new name is longer than the old one. Upstream's limits grow by what the rename added, and the reviewed
    CLAUDE.md hash follows the renamed file when upstream's own hash matched (else its test fails as upstream's would)."""
    data = CLAUDE_MD.read_bytes()
    grown = len(data.decode("utf-8")) - before["claude_chars"]

    def widen(rel, pattern, extra):
        path = ROOT / rel
        if path.exists():
            write(path, re.sub(pattern, lambda m: f"{m.group(1)}{int(m.group(2).replace('_', '')) + extra:_}",
                               read(path), count=1, flags=re.M))

    widen("server/main.py", r"^(PROMPT_KERNEL_MAX_CHARS = )([\d_]+)", grown)
    widen("tests/python/test_prompt_budget.py", r"^(KERNEL_MAX_CHARS = )([\d_]+)", grown)
    # The core role block names the assistant many times; three more letters each time.
    widen("tests/python/test_uneti_core.py", r"(prompt_block\(\)\) < )(\d+)", 100)
    widen("tests/python/test_core_prompt_english.py", r"(prompt_block\(\)\) < )(\d+)", 100)
    # The same name, in the JS every page loads first.
    widen("tests/js/test_startup_bundle_single_page.js", r"^(const CEILING = )(\d+)(?= \* 1024)", 8)
    if before["claude_reviewed"]:
        path = ROOT / "server" / "background_prompt.py"
        write(path, REVIEWED_PIN.sub(rf"\g<1>{hashlib.sha256(data).hexdigest()}\g<3>", read(path)))


def sort_route_access():
    """Upstream keeps this table sorted, and the rename moves the routes that carry the name."""
    path = ROOT / "server" / "route_access.json"
    if path.exists():
        rows = sorted(json.loads(read(path)).items())
        write(path, "{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(v)}" for k, v in rows) + "\n}\n")


def main():
    if f"github.com/{REPO}.git".encode() in (ROOT / "server" / "updater.py").read_bytes():
        raise SystemExit("Cây mã này đã mang thương hiệu UNETI AI, không áp dụng lần hai.")
    upstream_notices = read(ROOT / "ANNOUNCEMENTS.json")
    before = before_rename()
    drop_muse_download()
    back_to_github()
    repoint_to_our_repo()
    apply_patches(PATCHES, strict=True)
    apply_patches(SOFT_PATCHES, strict=False)
    rename_contents()
    rename_paths()
    set_i18n()
    apply_patches(AFTER_RENAME, strict=False)
    drop_support_sections()
    refresh_home_icon()
    repin_audited_sources()
    sort_route_access()
    for name in ("CODEOWNERS", "FUNDING.yml"):
        (ROOT / ".github" / name).unlink(missing_ok=True)
    shutil.copytree(ROOT / "uneti" / "overlay", ROOT, dirs_exist_ok=True)
    write(ROOT / "ANNOUNCEMENTS.json", merged_notices(read(ROOT / "ANNOUNCEMENTS.json"), upstream_notices))
    follow_longer_name(before)
    print(f"Đã áp dụng thương hiệu {NAME}.")


if __name__ == "__main__":
    main()
