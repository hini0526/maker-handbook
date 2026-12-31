#!/bin/bash
set -euo pipefail
umask 077

LABEL="com.maker.ai-butler"
INSTALL_DIR="$HOME/ai-butler"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
CONFIG="$INSTALL_DIR/butler_config.json"
SHORTCUT="$HOME/Desktop/打开AI管家.command"
URL="http://127.0.0.1:8765"
DOMAIN="gui/$(id -u)"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "此安装脚本仅支持 macOS。" >&2
  exit 1
fi

SOURCE=""
if [[ -f "$SCRIPT_DIR/mac_ai_butler_web.py" ]]; then
  SOURCE="$SCRIPT_DIR/mac_ai_butler_web.py"
elif [[ -f "$HOME/Downloads/mac_ai_butler_web.py" ]]; then
  SOURCE="$HOME/Downloads/mac_ai_butler_web.py"
else
  echo "找不到 mac_ai_butler_web.py。请将它和本安装脚本放在同一文件夹，或放到 ~/Downloads。" >&2
  exit 1
fi

PYTHON_BIN="$(which python3 || true)"
if [[ -z "$PYTHON_BIN" || ! -x "$PYTHON_BIN" ]]; then
  echo "找不到 python3，请先安装 Python 3。" >&2
  exit 1
fi
# 保留虚拟环境路径，不解析符号链接。
case "$PYTHON_BIN" in
  /*) ;;
  *) PYTHON_BIN="$(cd "$(dirname "$PYTHON_BIN")" && pwd)/$(basename "$PYTHON_BIN")" ;;
esac

if ! "$PYTHON_BIN" -c 'import requests; from google import genai' >/dev/null 2>&1; then
  echo "当前 Python 缺少运行依赖 requests 或 google-genai：$PYTHON_BIN" >&2
  printf '请先运行：%q -m pip install requests google-genai\n' "$PYTHON_BIN" >&2
  echo "安装完成后，再重新运行本安装脚本。" >&2
  exit 1
fi

# edge-tts 是可选依赖；安装失败不影响后台服务，服务会自动使用系统离线语音。
if ! "$PYTHON_BIN" -c 'import edge_tts' >/dev/null 2>&1; then
  echo "正在安装可选的免费自然语音组件 edge-tts……"
  "$PYTHON_BIN" -m pip install edge-tts || true
  if ! "$PYTHON_BIN" -c 'import edge_tts' >/dev/null 2>&1; then
    echo "⚠️ edge-tts 未安装，将自动使用 macOS 系统离线语音。" >&2
    printf '可稍后运行：%q -m pip install edge-tts，安装后重新运行本安装脚本。\n' "$PYTHON_BIN" >&2
  fi
fi

"$PYTHON_BIN" -c 'import ast,sys; ast.parse(open(sys.argv[1],encoding="utf-8").read())' "$SOURCE"

# 在修改现有服务前完成密钥读取和配置检查。
EXISTING="$CONFIG"
if [[ ! -f "$EXISTING" ]]; then
  if [[ -f "$SCRIPT_DIR/butler_config.json" ]]; then
    EXISTING="$SCRIPT_DIR/butler_config.json"
  elif [[ -f "$(dirname "$SOURCE")/butler_config.json" ]]; then
    EXISTING="$(dirname "$SOURCE")/butler_config.json"
  elif [[ -f "$HOME/Downloads/butler_config.json" ]]; then
    EXISTING="$HOME/Downloads/butler_config.json"
  fi
fi

HAS_KEY="$("$PYTHON_BIN" - "$EXISTING" <<'PY'
import json, os, sys
path = sys.argv[1]
data = {}
if os.path.exists(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError()
    except Exception:
        sys.stderr.write("配置文件无法读取，未做修改，请检查：" + path + "\n")
        sys.exit(1)
key = data.get("gemini_api_key", "")
print("yes" if isinstance(key, str) and key.strip() else "no")
PY
)"

INPUT_KEY=""
if [[ -n "${GEMINI_API_KEY:-}" ]]; then
  INPUT_KEY="$GEMINI_API_KEY"
elif [[ "$HAS_KEY" != "yes" ]]; then
  if [[ -t 0 ]]; then
    IFS= read -r -s -p "请输入 Gemini API Key（输入不显示；直接回车可稍后在网页中填写）：" INPUT_KEY || INPUT_KEY=""
    echo
  elif { exec 3</dev/tty; } 2>/dev/null; then
    printf '请输入 Gemini API Key（输入不显示；直接回车可稍后在网页中填写）：' >&2
    IFS= read -r -s INPUT_KEY <&3 || INPUT_KEY=""
    exec 3<&-
    echo >&2
  else
    echo "当前不是交互终端，可稍后在网页设置中填写 Gemini API Key。"
  fi
fi

mkdir -p "$INSTALL_DIR" "$HOME/Library/LaunchAgents" "$HOME/Desktop"
chmod 700 "$INSTALL_DIR"

TMP_PROGRAM="$INSTALL_DIR/.mac_ai_butler_web.py.tmp"
trap 'rm -f "$TMP_PROGRAM"' EXIT
cp "$SOURCE" "$TMP_PROGRAM"
chmod 644 "$TMP_PROGRAM"

# 通过内置命令和管道传递密钥，不将其放入命令行参数。
printf '%s' "$INPUT_KEY" | "$PYTHON_BIN" -c '
import json, os, sys, tempfile
config, existing = sys.argv[1:]
data = {
    "node1_ip": "192.168.1.x",
    "watch_symbols": ["BTCUSDT", "ETHUSDT"],
    "poll_seconds": 30,
    "cooldown_minutes": 60,
    "alarm_seconds": 10,
    "quiet_hours_enabled": True,
    "quiet_start_hour": 23,
    "quiet_end_hour": 7,
    "voice_enabled": True,
    "gemini_model": "gemini-3.5-flash-lite",
}
if os.path.isfile(existing):
    with open(existing, encoding="utf-8") as f:
        data.update(json.load(f))
ip = data.get("node1_ip")
if not isinstance(ip, str) or not ip.strip() or "x" in ip.lower():
    data["node1_ip"] = "192.168.1.x"
if data.get("gemini_model") == "gemini-2.5-flash":
    data["gemini_model"] = "gemini-3.5-flash-lite"
key = sys.stdin.read().strip()
if key:
    data["gemini_api_key"] = key
fd, tmp = tempfile.mkstemp(prefix=".butler_config.", dir=os.path.dirname(config))
try:
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        os.fchmod(f.fileno(), 0o600)
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, config)
    os.chmod(config, 0o600)
finally:
    if os.path.exists(tmp):
        os.unlink(tmp)
' "$CONFIG" "$EXISTING"
unset INPUT_KEY

# 先停止旧服务，再替换程序。
launchctl bootout "$DOMAIN/$LABEL" >/dev/null 2>&1 || true
if launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; then
  launchctl unload "$PLIST" >/dev/null 2>&1 || true
fi
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if ! launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; then
    break
  fi
  sleep 0.3
done

mv -f "$TMP_PROGRAM" "$INSTALL_DIR/mac_ai_butler_web.py"
touch "$INSTALL_DIR/butler.log"
chmod 600 "$INSTALL_DIR/butler.log"

"$PYTHON_BIN" - "$PLIST" "$PYTHON_BIN" "$INSTALL_DIR" "$LABEL" <<'PY'
import os, plistlib, sys, tempfile
plist, python, directory, label = sys.argv[1:]
data = {
    "Label": label,
    "ProgramArguments": [python, "-u", os.path.join(directory, "mac_ai_butler_web.py")],
    "WorkingDirectory": directory,
    "RunAtLoad": True,
    "KeepAlive": True,
    "StandardOutPath": os.path.join(directory, "butler.log"),
    "StandardErrorPath": os.path.join(directory, "butler.log"),
    "EnvironmentVariables": {
        "PATH": os.path.dirname(python) + ":/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
    },
}
fd, tmp = tempfile.mkstemp(prefix=".ai-butler.", dir=os.path.dirname(plist))
try:
    with os.fdopen(fd, "wb") as f:
        plistlib.dump(data, f)
    os.chmod(tmp, 0o644)
    os.replace(tmp, plist)
finally:
    if os.path.exists(tmp):
        os.unlink(tmp)
PY

launchctl enable "$DOMAIN/$LABEL" >/dev/null 2>&1 || true
STARTED=no
if launchctl bootstrap "$DOMAIN" "$PLIST" >/dev/null 2>&1; then
  STARTED=yes
else
  sleep 1
  if launchctl bootstrap "$DOMAIN" "$PLIST" >/dev/null 2>&1; then
    STARTED=yes
  elif launchctl load -w "$PLIST" >/dev/null 2>&1; then
    if launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1; then
      STARTED=yes
    fi
  fi
fi

if [[ "$STARTED" != "yes" ]]; then
  echo "后台服务启动失败，请查看日志：tail -n 100 ~/ai-butler/butler.log" >&2
  exit 1
fi

cat > "$SHORTCUT" <<'SH'
#!/bin/bash
if ! /usr/bin/curl -fsS --max-time 2 http://127.0.0.1:8765/api/health >/dev/null 2>&1; then
  if /bin/launchctl print "gui/$(id -u)/com.maker.ai-butler" >/dev/null 2>&1; then
    /bin/launchctl kickstart "gui/$(id -u)/com.maker.ai-butler" >/dev/null 2>&1 || true
  else
    /bin/launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.maker.ai-butler.plist" >/dev/null 2>&1 || \
      /bin/launchctl load -w "$HOME/Library/LaunchAgents/com.maker.ai-butler.plist" >/dev/null 2>&1 || true
  fi
  sleep 1
fi
open http://127.0.0.1:8765
SH
chmod +x "$SHORTCUT"

READY=no
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
  if "$PYTHON_BIN" -c '
import json, urllib.request
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
with opener.open("http://127.0.0.1:8765/api/health", timeout=1) as r:
    assert json.load(r).get("service") == "mac-ai-butler-web"
' >/dev/null 2>&1; then
    READY=yes
    break
  fi
  sleep 0.5
done

if [[ "$READY" == "yes" ]]; then
  echo "✅ AI 桌面量化管家已安装并启动：$URL"
  open "$URL" || true
else
  echo "⚠️ 后台服务已加载，但网页尚未响应。请查看 ~/ai-butler/butler.log，并确认 8765 端口没有被其他程序占用。" >&2
fi

cat <<'HELP'

常用管理命令：

查看实时日志：
  tail -f ~/ai-butler/butler.log

停止后台（双击桌面「打开AI管家」或下次登录会重新启动）：
  launchctl bootout gui/$(id -u)/com.maker.ai-butler

重新启动后台：
  launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.maker.ai-butler.plist

彻底卸载（同时删除已保存的设置、API Key 和日志）：
  launchctl bootout gui/$(id -u)/com.maker.ai-butler; rm -f ~/Library/LaunchAgents/com.maker.ai-butler.plist ~/Desktop/打开AI管家.command && rm -rf ~/ai-butler
HELP

if [[ "$READY" != "yes" ]]; then
  exit 1
fi
