#!/usr/bin/env python3
"""
Mac 本地 AI 桌面管家 + 15m EMA20/60/200 量化盯盘引擎（网页版）
访问：http://127.0.0.1:8765
依赖：pip3 install requests google-genai
可选自然语音：pip3 install edge-tts（未安装时自动使用 macOS 系统离线语音）
运行：python3 mac_ai_butler_web.py

1. 1000 根 15m K 线精确计算已收盘 K 线的 EMA20、EMA60、EMA200，自动切换 data-api.binance.vision / api.binance.com。
2. 15m 收盘多头成型（EMA20>60>200）或跌破 EMA200 即触发：01 号蜂鸣器 + Mac 弹窗 + 中文语音播报。
3. 夜间静音时段（默认 23:00-07:00）只弹 Mac 通知，不响蜂鸣器、不语音。
4. 配置自动持久化到同目录 butler_config.json（权限 600）。
"""

from __future__ import annotations

import os
import time
import json
import re
import math
import copy
import datetime
import subprocess
import tempfile
import signal
import sys
import fcntl
import asyncio
import atexit
import queue
import importlib
import importlib.util
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, unquote

import requests

HOST = "127.0.0.1"
PORT = 8765
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, "butler_config.json")
ALERT_STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alert_state.json")
ALERT_STATE_MAX_AGE = 7 * 24 * 3600
LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "butler.log")
LOG_MAX_BYTES = 2 * 1024 * 1024
LOG_KEEP_BYTES = 512 * 1024
log_lock = threading.RLock()
DEFAULT_CFG = {
    "node1_ip": "192.168.1.x",
    "watch_symbols": ["BTCUSDT", "ETHUSDT"],
    "poll_seconds": 30,
    "cooldown_minutes": 60,
    "alarm_seconds": 10,
    "quiet_hours_enabled": True,
    "quiet_start_hour": 23,
    "quiet_end_hour": 7,
    "voice_enabled": True,
    "voice_name": "zh-CN-XiaoxiaoNeural",
    "alert_bull_enabled": True,
    "alert_bear_enabled": True,
    "bark_enabled": False,
    "bark_url": "",
    "bark_quiet_mode": "passive",
    "gemini_model": "gemini-3.5-flash-lite",
}

BINANCE_ENDPOINTS = [
    "https://data-api.binance.vision/api/v3/klines",
    "https://api.binance.com/api/v3/klines",
]

cfg_lock = threading.RLock()
events_lock = threading.RLock()
ema_lock = threading.RLock()
cache_lock = threading.RLock()
ai_lock = threading.RLock()
chat_send_lock = threading.Lock()
node_lock = threading.Lock()
last_alert_candle = {}
last_alert_time = {}
alert_lock = threading.RLock()
events = deque(maxlen=20)
ema_cache = {}
ema_updated_at = None
monitor_wake = threading.Event()
stop_event = threading.Event()
monitor_thread = None

ai_client = None
chat = None
ai_ready = False
ai_error = ""
# 网页中明确保存的新密钥优先于本次进程启动时的环境变量。
runtime_key_override = None
known_secrets = set()
chat_history = deque(maxlen=40)
node_cache = {"ip": None, "time": 0.0, "data": None}

LAN = requests.Session()
LAN.trust_env = False  # 局域网硬件直连，不经过系统代理


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def redact(value):
    text = str(value)
    secrets = set(known_secrets)
    env_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_key:
        secrets.add(env_key)
    for secret in sorted(secrets, key=len, reverse=True):
        if secret:
            text = text.replace(secret, "[已隐藏]")
    text = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "[已隐藏]", text)
    return text


def log_event(message, level="info"):
    message = redact(message)
    item = {"time": now_iso(), "level": level, "message": message}
    with events_lock:
        events.appendleft(item)
    with log_lock:
        print(f"[{item['time']}] [{level}] {message}", flush=True)


def normalize_symbol(symbol):
    if not isinstance(symbol, str):
        raise ValueError("币种必须是文本，例如 SOLUSDT")
    sym = symbol.upper().strip()
    if not sym:
        raise ValueError("请输入币种，例如 SOLUSDT")
    if not sym.endswith("USDT"):
        sym += "USDT"
    if sym == "USDT" or not re.fullmatch(r"[A-Z0-9]{1,20}USDT", sym):
        raise ValueError("币种格式不正确，例如 SOL 或 SOLUSDT")
    return sym


def validate_ip(value):
    if not isinstance(value, str):
        raise ValueError("01 号 IP 格式不正确")
    ip = value.strip()
    match = re.fullmatch(r"(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?::(\d{1,5}))?", ip)
    if not match or any(int(match.group(i)) > 255 for i in range(1, 5)):
        raise ValueError("请输入有效的 01 号局域网 IP，例如 192.168.1.x")
    if match.group(5) and not 1 <= int(match.group(5)) <= 65535:
        raise ValueError("端口必须在 1–65535 之间")
    return ip


def int_range(value, name, low, high):
    if isinstance(value, bool):
        raise ValueError(f"{name}必须是整数")
    try:
        if isinstance(value, float) and not value.is_integer():
            raise ValueError()
        if isinstance(value, str):
            if not re.fullmatch(r"\d+", value.strip()):
                raise ValueError()
            value = int(value)
        if not isinstance(value, (int, float)):
            raise ValueError()
        result = int(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"{name}必须是整数") from None
    if not low <= result <= high:
        raise ValueError(f"{name}必须在 {low}–{high} 之间")
    return result


def normalize_watchlist(values):
    if not isinstance(values, list):
        raise ValueError("监控币种必须是列表")
    out = []
    for value in values:
        sym = normalize_symbol(value)
        if sym not in out:
            out.append(sym)
    if len(out) > 30:
        raise ValueError("最多同时监控 30 个币种")
    return out


def validate_model(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,100}", value.strip()):
        raise ValueError("Gemini 模型名称不正确")
    return value.strip()


def validate_key(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("Gemini API Key 必须是文本")
    key = value.strip()
    if key:
        known_secrets.add(key)
    if len(key) > 512 or any(c.isspace() or ord(c) < 32 for c in key):
        raise ValueError("Gemini API Key 格式不正确")
    return key


def normalize_bark_url(raw):
    """接受 Bark Key、推送链接或完整示例链接，统一为 scheme://host/key。"""
    if not isinstance(raw, str):
        raise ValueError("Bark 推送链接或 Key 必须是文本")
    value = raw.strip()
    if not value:
        return ""
    if len(value) > 4096:
        raise ValueError("Bark 推送链接过长")
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or "\\" in value:
        raise ValueError("Bark 推送链接包含无效字符")

    m_url = re.search(r"https?://\S+", value, re.IGNORECASE)
    if m_url:
        value = m_url.group(0).rstrip(".,;)]}\"'，。；）】》")
    elif "://" not in value:
        if re.match(r"^[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?::\d+)?/", value):
            value = "https://" + value.split()[0].rstrip(".,;)]}\"'，。；）】》")
        else:
            if "/" in value or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
                raise ValueError("Bark 格式不正确，请粘贴设备 Key 或 http/https 推送链接")
            result = "https://api.day.app/" + value
    if "://" in value:
        try:
            parsed = urlsplit(value)
            scheme = parsed.scheme.lower()
            if scheme not in ("http", "https"):
                raise ValueError()
            host = parsed.hostname
            port = parsed.port
            if not host or parsed.username is not None or parsed.password is not None:
                raise ValueError()
            if any(c.isspace() for c in parsed.netloc):
                raise ValueError()
            if port is not None and not 1 <= port <= 65535:
                raise ValueError()
        except ValueError:
            raise ValueError("Bark 链接无效，只支持 http 或 https 地址，且服务器地址必须正确") from None
        segments = [seg for seg in parsed.path.split("/") if seg]
        if not segments:
            raise ValueError("Bark 链接缺少设备 Key，请复制 Bark App 中的完整推送链接")
        key = segments[0]
        decoded = unquote(key)
        if not decoded or decoded in (".", "..") or any(
            c.isspace() or ord(c) < 32 or ord(c) == 127 or c in "/\\?#%" for c in decoded
        ):
            raise ValueError("Bark 链接中的设备 Key 无效")
        if re.search(r"%(?![0-9A-Fa-f]{2})", key):
            raise ValueError("Bark 链接中的设备 Key 编码无效")
        result = f"{scheme}://{parsed.netloc}/{key}"

    remember_bark_secret(result)
    return result


def remember_bark_secret(url):
    if not url:
        return
    known_secrets.add(url)
    key = urlsplit(url).path.strip("/")
    # 极短的自定义 Key 不做全局替换，避免破坏正常日志；发送错误会另行脱敏。
    for value in (key, unquote(key)):
        if len(value) >= 6:
            known_secrets.add(value)


def mask_bark_url(url):
    if not url:
        return ""
    parsed = urlsplit(url)
    key = parsed.path.strip("/")
    masked = key[:4] + "…" + key[-2:] if len(key) > 8 else "…"
    return f"{parsed.scheme}://{parsed.netloc}/{masked}"


def validate_bark_quiet_mode(value):
    if not isinstance(value, str) or value not in ("passive", "mute"):
        raise ValueError("夜间 Bark 推送模式只能是 passive（静默推送）或 mute（完全不推送）")
    return value


VOICE_PRESETS = {
    "zh-CN-XiaoxiaoNeural": "晓晓 · 温柔女声",
    "zh-CN-YunxiNeural": "云希 · 阳光男声",
    "zh-CN-YunjianNeural": "云健 · 新闻男声",
    "zh-CN-XiaoyiNeural": "晓伊 · 轻快女声",
    "macos-say": "macOS 系统离线语音",
}


def validate_voice_name(value):
    if not isinstance(value, str) or value not in VOICE_PRESETS:
        raise ValueError("不支持的语音音色，请选择晓晓、云希、云健、晓伊或 macOS 系统离线语音")
    return value


def load_cfg():
    c = copy.deepcopy(DEFAULT_CFG)
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if not isinstance(saved, dict):
                raise ValueError("配置文件不是 JSON 对象")
            key = saved.get("gemini_api_key", "")
            if isinstance(key, str) and key.strip():
                c["gemini_api_key"] = key.strip()
                known_secrets.add(key.strip())
            c.update(saved)
            try:
                normalize_bark_url(saved.get("bark_url", ""))
            except ValueError:
                pass
            os.chmod(CONFIG_FILE, 0o600)
        except Exception as e:
            print(f"读取配置失败，使用默认配置：{redact(e)}", flush=True)
            c = copy.deepcopy(DEFAULT_CFG)

    # 兼容旧版终端程序保存的配置。
    ip = c.get("node1_ip")
    try:
        c["node1_ip"] = validate_ip(ip)
    except ValueError:
        c["node1_ip"] = DEFAULT_CFG["node1_ip"]
    if c.get("gemini_model") == "gemini-2.5-flash":
        c["gemini_model"] = DEFAULT_CFG["gemini_model"]
    validators = {
        "watch_symbols": normalize_watchlist,
        "poll_seconds": lambda v: int_range(v, "刷新间隔", 5, 3600),
        "cooldown_minutes": lambda v: int_range(v, "冷却时间", 0, 10080),
        "alarm_seconds": lambda v: int_range(v, "默认报警秒数", 1, 60),
        "quiet_start_hour": lambda v: int_range(v, "静音开始时间", 0, 23),
        "quiet_end_hour": lambda v: int_range(v, "静音结束时间", 0, 23),
        "gemini_model": validate_model,
        "voice_name": validate_voice_name,
        "bark_url": normalize_bark_url,
        "bark_quiet_mode": validate_bark_quiet_mode,
    }
    for name, validator in validators.items():
        try:
            c[name] = validator(c.get(name))
        except ValueError:
            c[name] = copy.deepcopy(DEFAULT_CFG[name])
    for name in ("quiet_hours_enabled", "voice_enabled", "alert_bull_enabled", "alert_bear_enabled", "bark_enabled"):
        if not isinstance(c.get(name), bool):
            c[name] = DEFAULT_CFG[name]
    if not isinstance(c.get("gemini_api_key", ""), str):
        c.pop("gemini_api_key", None)
    return c


def save_cfg(c):
    """原子写入，临时文件创建时即为 600，写入失败时抛出异常。"""
    directory = os.path.dirname(CONFIG_FILE)
    fd, tmp = tempfile.mkstemp(prefix=".butler_config.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            os.fchmod(f.fileno(), 0o600)
            json.dump(c, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, CONFIG_FILE)
        os.chmod(CONFIG_FILE, 0o600)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


cfg = load_cfg()
env_initial_key = os.environ.get("GEMINI_API_KEY", "").strip()
if env_initial_key:
    known_secrets.add(env_initial_key)


def commit_cfg(changes):
    with cfg_lock:
        new = copy.deepcopy(cfg)
        new.update(changes)
        save_cfg(new)
        cfg.update(new)
        for old_key in list(cfg):
            if old_key not in new:
                del cfg[old_key]


def effective_api_key():
    with cfg_lock:
        if runtime_key_override:
            return runtime_key_override
        env_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if env_key:
            return env_key
        return str(cfg.get("gemini_api_key", "") or "").strip()


def is_quiet_now():
    if not cfg.get("quiet_hours_enabled", True):
        return False
    h = datetime.datetime.now().hour
    s = int(cfg.get("quiet_start_hour", 23))
    e = int(cfg.get("quiet_end_hour", 7))
    return (h >= s or h < e) if s > e else (s <= h < e)


def mac_notify(title: str, message: str):
    try:
        script = f'display notification {json.dumps(message)} with title {json.dumps(title)} sound name "Glass"'
        subprocess.run(["osascript", "-e", script], check=False, timeout=5)
    except Exception:
        pass


voice_queue = queue.Queue(maxsize=8)
voice_worker_lock = threading.Lock()
voice_worker = None
voice_temp_lock = threading.Lock()
voice_temp_files = set()


def _cleanup_voice_temp_files():
    with voice_temp_lock:
        for name in list(voice_temp_files):
            try:
                os.unlink(name)
            except OSError:
                pass
            voice_temp_files.discard(name)


atexit.register(_cleanup_voice_temp_files)
VOICE_TEST_TEXT = "以太坊 15 分钟多头成型，现价 1575 点 2，1 小时顺势，语音播报已就绪。"


def edge_tts_available():
    try:
        return importlib.util.find_spec("edge_tts") is not None
    except Exception:
        return False


def format_speech_text(text):
    spoken = "" if text is None else str(text)
    names = {
        "BTC": "比特币",
        "ETH": "以太坊",
        "BNB": "BNB",
        "SOL": "SOL",
        "HYPE": "HYPE",
    }

    def coin(match):
        base = match.group(1)
        return names.get(base, base)

    spoken = re.sub(r"(?<![A-Za-z0-9])([A-Z0-9]+)USDT(?![A-Za-z0-9])", coin, spoken)
    spoken = re.sub(r"多头成型\s*[（(]\s*20\s*>\s*60\s*>\s*200\s*[）)]", "多头成型，20、60、200 均线多头排列", spoken)
    spoken = re.sub(r"(?<![0-9])20\s*>\s*60\s*>\s*200(?![0-9])", "20、60、200 均线多头排列", spoken)
    spoken = re.sub(r"(?<![A-Za-z0-9])EMA\s?(200|60|20)(?![0-9])", lambda m: (" " if m.start() > 0 and "\u4e00" <= spoken[m.start() - 1] <= "\u9fff" else "") + m.group(1) + " 均线", spoken)
    spoken = re.sub(r"(?<![0-9A-Za-z.])15m(?![A-Za-z0-9])", "15 分钟", spoken, flags=re.IGNORECASE)
    spoken = re.sub(r"(?<![0-9A-Za-z.])1[Hh](?![A-Za-z0-9])", "1 小时", spoken)
    spoken = spoken.replace("🚨", "").replace("|", "，")
    spoken = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", spoken)
    return re.sub(r"[ \t]+", " ", spoken).strip()


def _voice_allowed(force=False):
    return force or (bool(cfg.get("voice_enabled", True)) and not is_quiet_now())


def _say_offline(spoken_text):
    if spoken_text.startswith("-"):
        spoken_text = " " + spoken_text
    try:
        result = subprocess.run(
            ["say", "-v", "Tingting", spoken_text],
            timeout=30, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        err = result.stderr or b""
        if isinstance(err, bytes):
            err = err.decode("utf-8", "ignore")
        missing = "not found" in err.lower() or "voice" in err.lower() and (
            "invalid" in err.lower() or "does not exist" in err.lower()
        )
        if result.returncode == 0 and not missing:
            return True
    except subprocess.TimeoutExpired:
        # 系统语音播报超时后不再从头重复播报。
        log_event("系统语音播报超时，已停止本次播报", "warning")
        return False
    except Exception:
        pass
    try:
        result = subprocess.run(
            ["say", spoken_text], timeout=30, check=False,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if result.returncode == 0:
            return True
    except Exception as e:
        log_event("系统语音播报失败：" + redact(type(e).__name__), "warning")
        return False
    log_event("系统语音播报失败", "warning")
    return False


def _play_voice(spoken_text, voice_name, force=False):
    if not _voice_allowed(force):
        return
    if voice_name != "macos-say" and edge_tts_available():
        tmp_path = None
        try:
            import edge_tts

            with voice_temp_lock:
                with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
                    tmp_path = f.name
                voice_temp_files.add(tmp_path)

            communicate = edge_tts.Communicate(spoken_text, voice=voice_name)
            asyncio.run(asyncio.wait_for(communicate.save(tmp_path), timeout=10))
            if not os.path.isfile(tmp_path) or os.path.getsize(tmp_path) <= 0:
                raise RuntimeError("Edge-TTS 生成了空音频")
            # 合成期间用户可能关闭语音，或刚好进入夜间静音。
            if not _voice_allowed(force):
                return
            result = subprocess.run(["afplay", tmp_path], timeout=30, check=False)
            if result.returncode != 0:
                raise RuntimeError(f"afplay 退出码 {result.returncode}")
            return
        except Exception as e:
            reason = "超时" if isinstance(e, (asyncio.TimeoutError, subprocess.TimeoutExpired)) else type(e).__name__
            log_event(f"Edge-TTS 语音播报失败（{reason}），自动改用 macOS 系统离线语音", "warning")
        finally:
            if tmp_path:
                with voice_temp_lock:
                    try:
                        os.unlink(tmp_path)
                        voice_temp_files.discard(tmp_path)
                    except FileNotFoundError:
                        voice_temp_files.discard(tmp_path)
                    except OSError as e:
                        log_event("清理语音临时文件失败：" + redact(e), "warning")
    if _voice_allowed(force):
        _say_offline(spoken_text)


def _voice_worker_loop():
    while True:
        item = voice_queue.get()
        try:
            if item is None:
                return
            spoken_text, override, force = item
            if _voice_allowed(force):
                voice = override or cfg.get("voice_name", "zh-CN-XiaoxiaoNeural")
                if voice not in VOICE_PRESETS:
                    voice = "macos-say"
                _play_voice(spoken_text, voice, force=force)
        except Exception as e:
            try:
                log_event("语音播报失败：" + redact(type(e).__name__), "warning")
            except Exception:
                pass
        finally:
            voice_queue.task_done()


def speak_mac(text, voice_override=None, force=False):
    """将语音加入串行队列并立即返回；队列已满或被静音时返回 False。"""
    global voice_worker
    if voice_override is not None:
        validate_voice_name(voice_override)
    if not _voice_allowed(force):
        return False
    spoken = format_speech_text(redact("" if text is None else text))
    if not spoken:
        return False
    with voice_worker_lock:
        try:
            if voice_worker is None or not voice_worker.is_alive():
                voice_worker = threading.Thread(target=_voice_worker_loop, name="voice-announcer", daemon=True)
                voice_worker.start()
            voice_queue.put_nowait((spoken, voice_override, bool(force)))
            return True
        except queue.Full:
            log_event("语音播报队列已满，已跳过一条播报", "warning")
            return False
        except Exception as e:
            log_event("无法启动语音播报：" + redact(type(e).__name__), "warning")
            return False


def mac_speak(text: str):
    return speak_mac(text)


def voice_test(voice_name=None, text=None):
    with cfg_lock:
        selected = cfg.get("voice_name", "zh-CN-XiaoxiaoNeural") if voice_name is None else validate_voice_name(voice_name)
    if text is None:
        text = VOICE_TEST_TEXT
    if not isinstance(text, str):
        raise ValueError("测试语音内容必须是文本")
    text = text.strip() or VOICE_TEST_TEXT
    if len(text) > 300:
        raise ValueError("测试语音内容不能超过 300 个字符")
    engine = "edge-tts" if selected != "macos-say" and edge_tts_available() else "macos-say"
    if not speak_mac(text, voice_override=selected, force=True):
        raise RuntimeError("语音播报队列已满或暂时不可用，请稍后重试")
    message = f"已加入语音播报队列：{VOICE_PRESETS[selected]}"
    if selected != "macos-say" and engine == "macos-say":
        message += "（未安装 edge-tts，使用 macOS 系统离线语音）"
    return {"ok": True, "engine": engine, "voice_name": selected, "message": message}


def set_voice_name(voice_name: str) -> dict:
    """切换 Mac 语音播报音色并保存。voice_name 可选：zh-CN-XiaoxiaoNeural（晓晓，温柔女声）、zh-CN-YunxiNeural（云希，阳光男声）、zh-CN-YunjianNeural（云健，新闻男声）、zh-CN-XiaoyiNeural（晓伊，轻快女声）、macos-say（系统离线语音），也可直接传中文名如晓晓、云希、云健、晓伊。"""
    aliases = {
        "晓晓": "zh-CN-XiaoxiaoNeural",
        "云希": "zh-CN-YunxiNeural",
        "云健": "zh-CN-YunjianNeural",
        "晓伊": "zh-CN-XiaoyiNeural",
        "系统离线语音": "macos-say",
        "离线语音": "macos-say",
    }
    try:
        if isinstance(voice_name, str):
            voice_name = aliases.get(voice_name.strip(), voice_name.strip())
        selected = validate_voice_name(voice_name)
        commit_cfg({"voice_name": selected})
        log_event("语音音色已切换为：" + VOICE_PRESETS[selected])
        return {"ok": True, "voice_name": selected, "name": VOICE_PRESETS[selected], "edge_tts_available": edge_tts_available()}
    except ValueError as e:
        return {"ok": False, "error": str(e)}


def test_voice(voice_name: str = "") -> dict:
    """播放一条测试语音，仅在用户要求测试或试听语音播报时调用。voice_name 留空则使用当前音色；也可传入晓晓、云希、云健、晓伊、系统离线语音或对应的 voice_name，仅试听而不改变当前设置。"""
    aliases = {
        "晓晓": "zh-CN-XiaoxiaoNeural",
        "云希": "zh-CN-YunxiNeural",
        "云健": "zh-CN-YunjianNeural",
        "晓伊": "zh-CN-XiaoyiNeural",
        "系统离线语音": "macos-say",
        "离线语音": "macos-say",
    }
    try:
        selected = voice_name.strip() if isinstance(voice_name, str) else voice_name
        if selected == "":
            selected = None
        elif isinstance(selected, str):
            selected = aliases.get(selected, selected)
        return voice_test(selected)
    except (ValueError, RuntimeError) as e:
        return {"ok": False, "error": redact(e)}

def _node1_url(path: str) -> str:
    ip = validate_ip(cfg.get("node1_ip", ""))
    return f"http://{ip}{path}"


def node_get(path, timeout=3, params=None):
    r = LAN.get(_node1_url(path), params=params, timeout=timeout, allow_redirects=False)
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, dict):
        raise ValueError("01 号返回的数据不是 JSON 对象")
    return data


# ====== 01 号硬件控制工具 ======
def _read_desk_status(timeout=3) -> dict:
    try:
        d = node_get("/api/status", timeout=timeout)
        return {
            "ok": True,
            "indoor_temp_c": d.get("in_t"),
            "indoor_humi_pct": d.get("in_h"),
            "outdoor_temp_c": d.get("out_t"),
            "pomodoro_running": d.get("pomo_r"),
            "pomodoro_remaining_sec": d.get("pomo_s"),
            "alarm_on": d.get("alarm", False),
            "humi_low_threshold": d.get("humi_low"),
        }
    except Exception as e:
        return {"ok": False, "error": redact(e)}


def get_desk_status() -> dict:
    """获取 01 号板子实时室内温湿度、室外天气、番茄钟和报警状态"""
    return _read_desk_status(timeout=3)


def dashboard_node_status():
    ip = cfg.get("node1_ip")
    cached = node_cache
    ttl = 1.5 if cached["data"] and cached["data"].get("ok") else 3.0
    if cached["ip"] == ip and cached["data"] is not None and time.monotonic() - cached["time"] < ttl:
        return copy.deepcopy(cached["data"])
    if not node_lock.acquire(timeout=1.8):
        if cached["ip"] == ip and cached["data"] is not None:
            return copy.deepcopy(cached["data"])
        return {"ok": False, "error": "01 号连接超时"}
    try:
        cached = node_cache
        ttl = 1.5 if cached["data"] and cached["data"].get("ok") else 3.0
        if cached["ip"] == ip and cached["data"] is not None and time.monotonic() - cached["time"] < ttl:
            return copy.deepcopy(cached["data"])

        # 硬性等待上限，避免硬件响应异常时卡住网页。
        done = threading.Event()
        result = {}

        def worker():
            try:
                result["data"] = _read_desk_status(timeout=(0.7, 0.8))
            finally:
                done.set()

        threading.Thread(target=worker, daemon=True).start()
        if done.is_set() or done.wait(1.6):
            data = result.get("data", {"ok": False, "error": "01 号连接失败"})
        else:
            data = {"ok": False, "error": "01 号连接超时"}
        previous = cached["data"] if cached["ip"] == ip else None
        if previous is not None and bool(previous.get("ok")) != bool(data.get("ok")):
            log_event("01 号已重新连接" if data.get("ok") else "01 号连接中断", "info" if data.get("ok") else "warning")
        set_node_cache(ip, data)
        return copy.deepcopy(data)
    finally:
        node_lock.release()


def set_node_cache(ip, data):
    global node_cache
    node_cache = {"ip": ip, "time": time.monotonic(), "data": data}


def invalidate_node_cache():
    global node_cache
    old = node_cache
    node_cache = {**old, "time": 0.0}


def control_pomodoro(action: str) -> dict:
    """控制 01 号番茄钟，action 可选: start（开始）、pause（暂停）、rst（重置为25分钟）、toggle（切换）"""
    action = action.lower().strip()
    if action == "reset":
        action = "rst"
    if action not in ("start", "pause", "rst", "toggle"):
        return {"ok": False, "error": "action 只能是 start / pause / rst / toggle"}
    qs = "" if action == "toggle" else f"?{action}=1"
    try:
        result = node_get(f"/api/pomo{qs}")
        if result.get("ok") is not False:
            label = {"start": "开始", "pause": "暂停", "rst": "重置", "toggle": "切换"}[action]
            log_event(f"番茄钟已{label}")
        return result
    except Exception as e:
        return {"ok": False, "error": redact(e)}
    finally:
        invalidate_node_cache()


def control_buzzer_alarm(on: bool, sec: int = 0, mode: str = "bear", msg: str = "") -> dict:
    """开启或关闭 01 号板子的蜂鸣器报警。on=True 报警，on=False 消音；sec 指定报警秒数（1-60，不填默认用配置值）。mode: bull（轻快多头提示音）或 bear（紧急跌破警告音）；msg 为 OLED 显示的简短英文内容，可用 | 分行。"""
    dur = int(sec) if sec and int(sec) > 0 else int(cfg.get("alarm_seconds", 10))
    dur = max(1, min(60, dur))
    if mode not in ("bull", "bear"):
        return {"ok": False, "error": "mode 只能是 bull 或 bear"}
    if not isinstance(msg, str):
        return {"ok": False, "error": "msg 必须是文本"}
    msg = "".join(c if 32 <= ord(c) < 127 else "?" for c in msg.strip())[:32]
    try:
        params = {"on": 1, "sec": dur, "mode": mode, "msg": msg} if on else {"on": 0}
        result = node_get("/api/alarm", params=params)
        if result.get("ok") is not False:
            log_event(f"01 号{'多头提示音' if mode == 'bull' else '跌破警告音'}报警 {dur} 秒" if on else "01 号蜂鸣器已消音")
        return result
    except Exception as e:
        return {"ok": False, "error": redact(e)}
    finally:
        invalidate_node_cache()


def beep_once() -> dict:
    """让 01 号板子蜂鸣器短响一声"""
    try:
        return node_get("/api/beep")
    except Exception as e:
        return {"ok": False, "error": redact(e)}


# ====== 1000 根 15m K 线精确 EMA20 / EMA60 / EMA200 计算 ======
def calc_ema(values, period=200):
    k = 2.0 / (period + 1)
    ema = sum(values[:period]) / period
    emas = [None] * (period - 1) + [ema]
    for v in values[period:]:
        ema = ema + (v - ema) * k
        emas.append(ema)
    return emas


def market_value(v):
    return round(v, 4) if abs(v) >= 1 or v == 0 else round(v, 10)


def alert_price(v):
    return f"{v:.2f}" if abs(v) >= 1 or v == 0 else f"{v:.10f}".rstrip("0")


def evaluate_closed_15m(closes):
    """仅根据已收盘的 15 分钟 K 线计算指标和边沿触发信号。"""
    e20 = calc_ema(closes, 20)
    e60 = calc_ema(closes, 60)
    e200 = calc_ema(closes, 200)

    bull_now = e20[-1] > e60[-1] > e200[-1]
    bull_prev = e20[-2] > e60[-2] > e200[-2]
    bull_align = bull_now and not bull_prev
    break_down = closes[-1] < e200[-1] and closes[-2] >= e200[-2]

    if closes[-1] < e200[-1]:
        status = "break_down"
    elif bull_now:
        status = "bull_align"
    else:
        status = "above_ema200"

    return {
        "ema20": e20[-1],
        "ema60": e60[-1],
        "ema200": e200[-1],
        "previous": {
            "close": closes[-2],
            "ema20": e20[-2],
            "ema60": e60[-2],
            "ema200": e200[-2],
        },
        "status": status,
        "bull_align": bull_align,
        "break_down": break_down,
    }


def fetch_15m_ema(symbol: str) -> dict:
    """获取 1000 根 15 分钟 K 线，计算已收盘 K 线的 EMA20、EMA60、EMA200"""
    sym = symbol.upper().strip()
    if not sym.endswith("USDT"):
        sym += "USDT"
    last_err = None
    for url in BINANCE_ENDPOINTS:
        try:
            r = requests.get(url, params={"symbol": sym, "interval": "15m", "limit": 1000}, timeout=8)
            r.raise_for_status()
            klines = r.json()
            if len(klines) < 210:
                return {"ok": False, "symbol": sym, "error": "K线数量不足"}

            closed = klines[:-1]  # 最后一根尚未收盘，不参与信号计算
            closes = [float(k[4]) for k in closed]
            if any(not math.isfinite(v) for v in closes):
                raise ValueError("K线价格无效")
            live_price = float(klines[-1][4])
            if not math.isfinite(live_price):
                raise ValueError("最新价格无效")
            closed_price = closes[-1]
            ev = evaluate_closed_15m(closes)
            closed_ema = ev["ema200"]
            closed_open_time = int(closed[-1][0])
            closed_close_time = int(closed[-1][6]) if len(closed[-1]) > 6 else closed_open_time + 15 * 60 * 1000 - 1

            diff_pct = (live_price - closed_ema) / closed_ema * 100.0
            status_text = {"bull_align": "多头 20>60>200", "above_ema200": "200线上", "break_down": "跌破200线"}[ev["status"]]

            return {
                "ok": True,
                "symbol": sym,
                "interval": "15m",
                "live_price": market_value(live_price),
                "last_closed_15m": market_value(closed_price),
                "ema20": market_value(ev["ema20"]),
                "ema60": market_value(ev["ema60"]),
                "ema200": market_value(closed_ema),
                "previous_closed_15m": {k: market_value(v) for k, v in ev["previous"].items()},
                "diff_pct": round(diff_pct, 2),
                "dist_ema20_pct": round((closed_price - ev["ema20"]) / ev["ema20"] * 100.0, 4),
                "status": ev["status"],
                "status_text": status_text,
                "above_ema200": closed_price >= closed_ema,
                "bull_align": ev["bull_align"],
                "break_down": ev["break_down"],
                "closed_candle_ts": closed_open_time,
                "closed_candle_close_ts": closed_close_time,
            }
        except Exception as e:
            last_err = redact(e)
    return {"ok": False, "symbol": sym, "error": f"行情拉取失败: {last_err}"}


trend_cache = {}
trend_locks = {}
trend_lock = threading.Lock()
TREND_TTL = 300


def fetch_1h_trend(sym: str, force: bool = False) -> dict:
    """获取 1H EMA200 趋势，每个币种缓存 5 分钟。"""
    with trend_lock:
        lock = trend_locks.setdefault(sym, threading.Lock())
    with lock:
        cached = trend_cache.get(sym)
        if cached and not force and time.monotonic() - cached["time"] < cached["ttl"]:
            return dict(cached["data"])

        error = ""
        data = None
        for url in BINANCE_ENDPOINTS:
            try:
                r = requests.get(url, params={"symbol": sym, "interval": "1h", "limit": 1000}, timeout=8)
                r.raise_for_status()
                klines = r.json()
                if len(klines) < 210:
                    raise ValueError("1H K线数量不足")
                # 与 15 分钟信号一致，使用最新已收盘的 K 线。
                closes = [float(k[4]) for k in klines[:-1]]
                if any(not math.isfinite(v) for v in closes):
                    raise ValueError("1H K线价格无效")
                close = closes[-1]
                ema = calc_ema(closes, 200)[-1]
                if not ema:
                    raise ValueError("1H EMA200 无效")
                aligned = close > ema
                data = {
                    "trend_1h_ok": True,
                    "trend_1h": "1H顺势" if aligned else "1H逆势",
                    "above_ema200_1h": aligned,
                    "close_1h": market_value(close),
                    "ema200_1h": market_value(ema),
                    "dist_1h_pct": round((close - ema) / ema * 100.0, 4),
                }
                break
            except Exception as e:
                error = redact(e)
        if data is None:
            data = {"trend_1h_ok": False, "trend_1h": "1H未知", "trend_1h_error": error}
        trend_cache[sym] = {"time": time.monotonic(), "ttl": TREND_TTL if data["trend_1h_ok"] else 30, "data": data}
        return dict(data)


def fetch_market(symbol: str, force_1h: bool = False) -> dict:
    sym = symbol.upper().strip()
    if not sym.endswith("USDT"):
        sym += "USDT"
    trend = {}

    def load_trend():
        trend.update(fetch_1h_trend(sym, force=force_1h))

    worker = threading.Thread(target=load_trend, name="ema-1h", daemon=True)
    worker.start()
    res = fetch_15m_ema(sym)
    if res.get("ok"):
        worker.join()
        res.update(trend or {"trend_1h_ok": False, "trend_1h": "1H未知"})
    return res


def check_crypto_ema(symbol: str = "") -> dict:
    """查询加密货币 15 分钟行情：最新价，以及最新已收盘 15 分钟 K 线和前一根已收盘 K 线的 EMA20、EMA60、EMA200 与报警信号。symbol 如 BTCUSDT / SOL；留空则查询全部监控币种。"""
    if symbol and symbol.strip():
        rows = [fetch_market(normalize_symbol(symbol))]
    else:
        rows = check_all_symbols()
    with cfg_lock:
        cooldown = int(cfg.get("cooldown_minutes", 60))
        poll = int(cfg.get("poll_seconds", 30))
    with cfg_lock:
        flags = {k: bool(cfg.get(k, True)) for k in ("alert_bull_enabled", "alert_bear_enabled")}
    return {
        "ok": True,
        "interval": "15m",
        "rows": rows,
        "poll_seconds": poll,
        "cooldown_minutes": cooldown,
        **flags,
        "rules": ALERT_RULES + f"同一币种的同一规则每根已收盘 K 线最多报警一次，且报警后冷却 {cooldown} 分钟。",
    }


def check_all_symbols() -> list:
    """检查当前所有监控币种的 15 分钟价格与 EMA20、EMA60、EMA200 状态"""
    with cfg_lock:
        syms = list(cfg["watch_symbols"])
    return [fetch_market(s) for s in syms]


def manage_watchlist(action: str, symbol: str) -> dict:
    """增删 15m EMA20/60/200 盯盘币种并持久化保存。action: add 或 remove，symbol 如 BTCUSDT / SOL"""
    try:
        sym = normalize_symbol(symbol)
        if action not in ("add", "remove"):
            raise ValueError("action 只能是 add 或 remove")
        with cfg_lock:
            wl = list(cfg["watch_symbols"])
            changed = False
            if action == "add" and sym not in wl:
                wl = normalize_watchlist(wl + [sym])
                changed = True
            elif action == "remove" and sym in wl:
                wl.remove(sym)
                changed = True
            if changed:
                commit_cfg({"watch_symbols": wl})
        if changed:
            wake_watchlist()
            log_event(f"{'添加' if action == 'add' else '删除'}监控币种 {sym}")
        return {"ok": True, "watchlist": wl}
    except (ValueError, OSError) as e:
        return {"ok": False, "error": redact(e)}


def set_alert_enabled(rule: str, enabled: bool) -> dict:
    """独立开启或关闭报警。rule: bull（多头报警）或 bear（跌破报警）；enabled: true 开启，false 关闭。"""
    keys = {"bull": "alert_bull_enabled", "bear": "alert_bear_enabled"}
    if rule not in keys:
        return {"ok": False, "error": "rule 只能是 bull 或 bear"}
    if not isinstance(enabled, bool):
        return {"ok": False, "error": "enabled 必须是布尔值"}
    key = keys[rule]
    commit_cfg({key: enabled})
    log_event(("多头报警" if rule == "bull" else "跌破报警") + ("已开启" if enabled else "已关闭"))
    return {"ok": True, key: enabled}


def set_quiet_hours(enabled: bool) -> dict:
    """开启或关闭夜间静音（23:00-07:00 不响蜂鸣器与语音，只弹 Mac 通知）"""
    commit_cfg({"quiet_hours_enabled": bool(enabled)})
    log_event("夜间静音已开启" if enabled else "夜间静音已关闭")
    return {"ok": True, "quiet_hours_enabled": bool(enabled)}


watchlist_changed = threading.Event()
poll_changed = threading.Event()


def wake_watchlist():
    with cfg_lock:
        current = set(cfg["watch_symbols"])
        with cache_lock:
            for sym in list(ema_cache):
                if sym not in current:
                    del ema_cache[sym]
    watchlist_changed.set()
    monitor_wake.set()


def cached_ema():
    with cfg_lock:
        syms = list(cfg["watch_symbols"])
        with cache_lock:
            return [
                copy.deepcopy(ema_cache[s]) if s in ema_cache
                else {"ok": False, "symbol": s, "pending": True, "error": "正在获取行情"}
                for s in syms
            ]


def save_alert_state():
    """保存报警去重和冷却状态；冷却时间以 Unix 时间存储，便于重启后恢复。"""
    with alert_lock:
        mono = time.monotonic()
        wall = time.time()
        data = {
            "last_alert_candle": {
                f"{sym}|{rule}": ts for (sym, rule), ts in last_alert_candle.items()
            },
            "last_alert_time": {
                f"{sym}|{rule}": wall - (mono - ts) for (sym, rule), ts in last_alert_time.items()
            },
        }
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(prefix=".alert_state.", suffix=".tmp", dir=os.path.dirname(ALERT_STATE_FILE))
            with os.fdopen(fd, "wb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, ALERT_STATE_FILE)
            tmp = None
            return True
        except Exception as e:
            error = redact(e)
        finally:
            if tmp and os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        log_event(f"保存报警状态失败：{error}", "error")
        return False


def load_alert_state():
    with alert_lock:
        try:
            with open(ALERT_STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            saved_candles = data["last_alert_candle"]
            saved_times = data["last_alert_time"]
            if not isinstance(saved_candles, dict) or not isinstance(saved_times, dict):
                raise ValueError("报警状态格式不正确")

            def parse_key(value):
                sym, sep, rule = value.rpartition("|")
                if not sep or not sym or not rule:
                    raise ValueError("报警状态键格式不正确")
                return sym, rule

            mono = time.monotonic()
            wall = time.time()
            candles = {}
            times = {}
            stale = set()
            for name, value in saved_times.items():
                key = parse_key(name)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise ValueError("报警时间格式不正确")
                age = wall - value
                if age > ALERT_STATE_MAX_AGE:
                    stale.add(key)
                else:
                    times[key] = mono - max(0.0, age)

            for name, value in saved_candles.items():
                key = parse_key(name)
                if isinstance(value, bool) or not isinstance(value, int):
                    raise ValueError("报警 K 线时间格式不正确")
                if key in stale:
                    continue
                # 被关闭的报警只记录 K 线，也按 7 天清理。
                if key not in times and wall - value / 1000.0 > ALERT_STATE_MAX_AGE:
                    continue
                candles[key] = value

            last_alert_candle.clear()
            last_alert_candle.update(candles)
            last_alert_time.clear()
            last_alert_time.update(times)
            return True
        except FileNotFoundError:
            return False
        except Exception:
            return False


def ensure_log_append():
    """确保后台进程继承的日志描述符在裁剪后仍从文件末尾写入。"""
    try:
        target = os.stat(LOG_FILE)
    except OSError:
        return
    seen = set()
    for stream in (sys.stdout, sys.stderr):
        try:
            fd = stream.fileno()
            if fd in seen:
                continue
            seen.add(fd)
            current = os.fstat(fd)
            if (current.st_dev, current.st_ino) == (target.st_dev, target.st_ino):
                flags = fcntl.fcntl(fd, fcntl.F_GETFL)
                if not flags & os.O_APPEND:
                    fcntl.fcntl(fd, fcntl.F_SETFL, flags | os.O_APPEND)
        except (AttributeError, OSError, ValueError):
            pass


def trim_log_if_needed():
    with log_lock:
        try:
            if os.path.getsize(LOG_FILE) <= LOG_MAX_BYTES:
                return False
            ensure_log_append()
            for stream in (sys.stdout, sys.stderr):
                try:
                    stream.flush()
                except (AttributeError, OSError, ValueError):
                    pass
            with open(LOG_FILE, "r+b") as f:
                size = os.fstat(f.fileno()).st_size
                if size <= LOG_MAX_BYTES:
                    return False
                f.seek(-LOG_KEEP_BYTES - 1, os.SEEK_END)
                previous = f.read(1)
                if previous != b"\n":
                    f.readline()  # 丢弃被截断的半行，保留完整日志行
                tail = f.read()
                f.seek(0)
                f.write(tail)
                f.truncate()
                f.flush()
            return True
        except FileNotFoundError:
            return False
        except OSError as e:
            error = redact(e)
        print(f"裁剪日志失败：{error}", file=sys.stderr, flush=True)
        return False


def oled_alert_message(sym, close, bull):
    short = sym[:-4] if sym.endswith("USDT") else sym
    price = alert_price(close)
    suffix = " 20>60>200" if bull else " < EMA200"
    short = short[:max(1, 16 - len(suffix))]
    if len(price) > 16:
        price = f"{close:.8g}"[:16]
    return (short + suffix + "|" + price)[:32]


# ====== iPhone Bark 推送 ======
bark_slots = threading.BoundedSemaphore(8)


def scrub_bark_error(error, url):
    text = str(error)
    if url:
        key = urlsplit(url).path.strip("/")
        for secret in sorted({url, key, unquote(key)}, key=len, reverse=True):
            if secret:
                text = text.replace(secret, "[已隐藏]")
    return redact(text)[:500]


def send_bark(title, body, mode="bull", is_quiet=False, is_test=False, *, _url=None):
    url = ""
    try:
        with cfg_lock:
            url = _url if _url is not None else cfg.get("bark_url", "")
            enabled = cfg.get("bark_enabled", False)
            quiet_mode = cfg.get("bark_quiet_mode", "passive")
        if not is_test and (not enabled or not url):
            return False, "Bark 手机推送未开启或未配置"
        if not url:
            return False, "尚未配置 Bark 推送链接或 Key"
        if not is_test and is_quiet and quiet_mode == "mute":
            return False, "夜间静音期间不发送 Bark 推送"

        url = normalize_bark_url(url)
        payload = {
            "title": str(title),
            "body": str(body),
            "group": "AI量化管家",
            "isArchive": 1,
        }
        if not is_test and is_quiet:
            payload["level"] = "passive"
        elif mode == "bear":
            payload.update(level="timeSensitive", sound="alarm")
        else:
            payload.update(level="active", sound="bell")

        r = requests.post(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            timeout=6,
            allow_redirects=False,
        )
        try:
            if r.status_code != 200:
                return False, f"Bark 推送失败：HTTP {r.status_code}"
            try:
                data = r.json()
            except ValueError:
                return False, "Bark 推送失败：服务器返回的内容不是有效 JSON"
            if not isinstance(data, dict):
                return False, "Bark 推送失败：服务器返回的数据格式不正确"
            if "code" in data and data["code"] != 200:
                detail = data.get("message") or data.get("msg") or ""
                code = scrub_bark_error(data["code"], url)
                return False, scrub_bark_error(f"Bark 推送失败：代码 {code}" + (f"，{detail}" if detail else ""), url)
            return True, ""
        finally:
            r.close()
    except requests.Timeout:
        return False, "Bark 推送超时，请检查网络或 Bark 服务器"
    except requests.ConnectionError:
        return False, "无法连接 Bark 服务器，请检查网络或推送链接"
    except Exception as e:
        return False, scrub_bark_error(f"Bark 推送失败：{e}", url)


def dispatch_bark(title, body, mode="bull", is_quiet=False):
    """后台发送，避免 Bark 网络异常阻塞其他报警或盯盘。"""
    acquired = False
    try:
        with cfg_lock:
            if not cfg.get("bark_enabled") or not cfg.get("bark_url"):
                return
        acquired = bark_slots.acquire(blocking=False)
        if not acquired:
            log_event("Bark 推送失败：待发送的推送过多，已跳过本次推送", "warning")
            return

        def worker():
            try:
                ok, error = send_bark(title, body, mode=mode, is_quiet=is_quiet)
                if not ok and error not in (
                    "Bark 手机推送未开启或未配置",
                    "夜间静音期间不发送 Bark 推送",
                ):
                    log_event(redact(error), "warning")
            except Exception as e:
                log_event("Bark 推送失败：" + redact(e), "warning")
            finally:
                bark_slots.release()

        threading.Thread(target=worker, name="bark-push", daemon=True).start()
    except Exception as e:
        if acquired:
            bark_slots.release()
        log_event("Bark 推送失败：" + redact(e), "warning")


def bark_test(url=None):
    try:
        override = None
        if url is not None:
            if not isinstance(url, str):
                raise ValueError("Bark 推送链接或 Key 必须是文本")
            if url.strip():
                override = normalize_bark_url(url)
        ok, error = send_bark(
            "AI 桌面量化管家 · 测试推送",
            "Bark 手机离桌推送已连通！15m 多头成型与跌破 EMA200 将同步推送到你的 iPhone。",
            mode="bull",
            is_test=True,
            _url=override,
        )
    except ValueError as e:
        ok, error = False, redact(e)
    except Exception as e:
        ok, error = False, "Bark 测试推送失败：" + redact(type(e).__name__)
    message = "Bark 测试推送已发送，请查看 iPhone。" if ok else error
    log_event(message, "info" if ok else "warning")
    result = {"ok": ok, "message": message}
    if not ok:
        result["error"] = error
    return result


def set_bark_enabled(enabled: bool) -> dict:
    """开启或关闭 iPhone Bark 手机推送。enabled=true 开启，enabled=false 关闭。Bark 链接只能由用户在网页设置中填写。"""
    if not isinstance(enabled, bool):
        return {"ok": False, "error": "enabled 必须是 true 或 false"}
    with cfg_lock:
        if enabled and not cfg.get("bark_url"):
            return {"ok": False, "error": "尚未配置 Bark 推送链接，请先在网页设置中填写"}
        commit_cfg({"bark_enabled": enabled})
    log_event("手机推送已开启" if enabled else "手机推送已关闭")
    return {"ok": True, "bark_enabled": enabled}


def send_bark_test() -> dict:
    """向用户已配置的 iPhone Bark 发送一条测试推送。仅在用户要求测试手机推送时调用。"""
    result = bark_test()
    return {"ok": result["ok"], "message": result["message"]}


def process_breakout(sym, res):
    ts = res["closed_candle_ts"]
    close = res["last_closed_15m"]
    trend = res.get("trend_1h", "1H未知")
    dist = res.get("dist_ema20_pct")
    if dist is None:
        dist = (close - res["ema20"]) / res["ema20"] * 100.0
    distance = f"距EMA20回踩空间 {dist:.2f}%" if dist >= 0 else f"低于EMA20 {abs(dist):.2f}%"
    rules = [
        ("bull_align", "alert_bull_enabled", "bull", "15m EMA 多头成型报警",
         f"{sym} 15m 多头成型(20>60>200)！收盘 {alert_price(close)}，{trend}，{distance}"),
        ("break_down", "alert_bear_enabled", "bear", "15m 跌破 EMA200 报警",
         f"{sym} 15m 跌破 EMA200！收盘 {alert_price(close)}，{trend}，注意风控"),
    ]
    for rule, flag, mode, title, msg in rules:
        if not res.get(rule):
            continue
        key = (sym, rule)
        with alert_lock:
            previous_ts = last_alert_candle.get(key)
            if previous_ts is not None and ts <= previous_ts:
                continue
            # 关闭报警或处于冷却期时，也记住这根 K 线，避免稍后补发旧信号。
            last_alert_candle[key] = ts
            now = time.monotonic()
            previous_time = last_alert_time.get(key)
            with cfg_lock:
                enabled = cfg.get(flag, True)
                cooldown = int(cfg.get("cooldown_minutes", 60)) * 60
            trigger = bool(enabled) and (previous_time is None or now - previous_time >= cooldown)
            if trigger:
                last_alert_time[key] = now
            save_alert_state()
        if not trigger:
            continue

        quiet = is_quiet_now()
        log_event(msg + ("（夜间静音，仅通知）" if quiet else ""), "alert")
        if not cfg.get(flag, True):
            continue
        try:
            if mode == "bull":
                bark_title = f"{sym} 15m 多头成型 (20>60>200)"
                bark_body = (
                    f"收盘 {alert_price(close)} | EMA20 {alert_price(res['ema20'])} | "
                    f"EMA60 {alert_price(res['ema60'])} | EMA200 {alert_price(res['ema200'])} | "
                    f"{trend}，距EMA20 {dist:+.2f}%"
                )
            else:
                bark_title = f"{sym} 15m 跌破 EMA200"
                bark_body = f"收盘 {alert_price(close)} | EMA200 {alert_price(res['ema200'])} | {trend}，注意风控"
            dispatch_bark(bark_title, bark_body, mode=mode, is_quiet=quiet)
        except Exception as e:
            log_event("Bark 推送失败：" + redact(e), "warning")
        mac_notify(title, msg)
        if not is_quiet_now() and cfg.get(flag, True):
            result = control_buzzer_alarm(True, mode=mode, msg=oled_alert_message(sym, close, mode == "bull"))
            if not result.get("ok", True):
                log_event(f"报警未能触发 01 号蜂鸣器：{result.get('error', '未知错误')}", "warning")
            speak_mac(msg)


def refresh_ema(only_missing=False, force_1h=False):
    global ema_updated_at
    with ema_lock:
        with cfg_lock:
            syms = list(cfg["watch_symbols"])
        if only_missing:
            with cache_lock:
                syms = [s for s in syms if s not in ema_cache]
        if syms:
            with ThreadPoolExecutor(max_workers=min(6, len(syms)), thread_name_prefix="ema") as pool:
                rows = list(pool.map(lambda sym: fetch_market(sym, force_1h=force_1h), syms))
            for sym, res in zip(syms, rows):
                with cfg_lock:
                    active = sym in cfg["watch_symbols"]
                    if not active:
                        continue
                    with cache_lock:
                        previous = ema_cache.get(sym)
                        stored = dict(res)
                        stored["updated_at"] = now_iso()
                        ema_cache[sym] = stored
                if not res.get("ok"):
                    if previous is None or previous.get("ok") or previous.get("error") != res.get("error"):
                        log_event(f"{sym}：{res.get('error', '行情获取失败')}", "warning")
                else:
                    if previous is not None and not previous.get("ok"):
                        log_event(f"{sym} 行情已恢复")
                    process_breakout(sym, res)
        if not only_missing or syms:
            with cache_lock:
                if not only_missing:
                    ema_updated_at = now_iso()
                elif ema_updated_at is None:
                    ema_updated_at = now_iso()
        return cached_ema()


def ema_monitor_loop():
    next_full = 0.0
    last_full_start = 0.0
    last_log_trim = time.monotonic()
    while not stop_event.is_set():
        try:
            if time.monotonic() - last_log_trim >= 3600:
                last_log_trim = time.monotonic()
                trim_log_if_needed()
            monitor_wake.clear()
            changed = watchlist_changed.is_set()
            watchlist_changed.clear()
            if poll_changed.is_set():
                poll_changed.clear()
                with cfg_lock:
                    poll = int(cfg.get("poll_seconds", 30))
                next_full = last_full_start + poll
            now = time.monotonic()
            if now >= next_full:
                last_full_start = now
                refresh_ema()
                with cfg_lock:
                    poll = int(cfg.get("poll_seconds", 30))
                next_full = now + poll
                # 若一轮耗时超过周期，留出短暂间隔，避免连续空转。
                if next_full <= time.monotonic():
                    next_full = time.monotonic() + 1
            elif changed:
                refresh_ema(only_missing=True)
            # 配置新增币种可能发生在刷新期间。
            if watchlist_changed.is_set():
                monitor_wake.set()
            monitor_wake.wait(max(0.1, next_full - time.monotonic()))
        except Exception as e:
            log_event(f"后台盯盘出现错误，稍后自动重试：{redact(e)}", "error")
            stop_event.wait(5)


# ====== Gemini AI ======
ALERT_RULES = (
    "bull_align：最新已收盘15m K线 EMA20 > EMA60 > EMA200，且前一根已收盘15m K线不满足；"
    "break_down：最新已收盘15m K线收盘价 < EMA200，且前一根已收盘15m K线收盘价 >= EMA200。"
)
TOOLS = [
    get_desk_status,
    control_pomodoro,
    control_buzzer_alarm,
    beep_once,
    check_crypto_ema,
    manage_watchlist,
    set_quiet_hours,
    set_alert_enabled,
    set_bark_enabled,
    send_bark_test,
    set_voice_name,
    test_voice,
]
SYSTEM_INSTRUCTION = (
    "你是用户的 Mac 桌面 AI 硬件管家，直接控制用户桌上的 01 号 NodeMCU（温湿度、番茄钟、D7蜂鸣器报警）"
    "并监控加密货币 15 分钟 EMA20、EMA60、EMA200。查询行情时调用 check_crypto_ema，"
    "报告现价、最新已收盘 15 分钟收盘价及 EMA20、EMA60、EMA200。指标和报警只依据已收盘 K 线。"
    "报警规则一（bull_align）：最新已收盘 15 分钟 K 线满足 EMA20 > EMA60 > EMA200，且前一根已收盘 K 线不满足该条件。"
    "报警规则二（break_down）：最新已收盘 15 分钟 K 线收盘价低于当根 EMA200，且前一根已收盘 K 线收盘价大于或等于当根 EMA200。"
    "同一币种的同一规则按已收盘 K 线去重，并遵守当前冷却时间（默认 60 分钟，具体以 check_crypto_ema 返回值为准）。"
    "持续保持多头排列或持续处于 EMA200 下方不会重复报警。未收盘的实时 K 线不触发报警。"
    "1H 顺势表示最新已收盘的 1 小时 K 线收盘价高于 1 小时 EMA200，否则为 1H 逆势；该标记仅为背景信息，不改变 15 分钟报警规则。"
    "dist_ema20_pct 是 15 分钟收盘价相对 EMA20 的距离百分比。用户要求开关多头或跌破报警时，调用 set_alert_enabled。多头用 bull 提示音，跌破用 bear 警告音。"
    "当前多头报警和跌破报警开关可通过 check_crypto_ema 查看。"
    "用户要求开启或关闭 iPhone Bark 手机推送时调用 set_bark_enabled；用户要求测试手机推送时调用 send_bark_test。"
    "不要要求用户在聊天中提供 Bark Key，引导用户在网页设置中填写。"
    "用户要求切换语音音色时调用 set_voice_name（晓晓、云希、云健、晓伊或系统离线语音）；用户要求试听或测试语音时调用 test_voice。"
    "回复简洁自然、用中文，必须调用工具拿到实时数据后再回答，绝不编造数字。"
)


def init_ai():
    global ai_client, chat, ai_ready, ai_error
    with ai_lock:
        ai_client = None
        chat = None
        ai_ready = False
        ai_error = ""
        key = effective_api_key()
        if not key:
            ai_error = "尚未配置 Gemini API Key，请在设置中保存。"
            return
        try:
            from google import genai
            from google.genai import types

            options = {"api_key": key}
            try:
                options["http_options"] = types.HttpOptions(timeout=60000)
            except (AttributeError, TypeError):
                pass
            client = genai.Client(**options)
            with cfg_lock:
                model = cfg.get("gemini_model", "gemini-3.5-flash-lite")
            new_chat = client.chats.create(
                model=model,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_INSTRUCTION,
                    tools=TOOLS,
                ),
            )
            ai_client = client
            chat = new_chat
            ai_ready = True
        except Exception as e:
            ai_error = "Gemini 初始化失败：" + redact(e)
            log_event(ai_error, "error")


def get_state():
    node = dashboard_node_status()
    with cfg_lock:
        public_cfg = {name: copy.deepcopy(cfg[name]) for name in DEFAULT_CFG if name != "bark_url"}
        public_cfg["has_bark_url"] = bool(cfg.get("bark_url"))
        public_cfg["edge_tts_available"] = edge_tts_available()
        public_cfg["bark_url_masked"] = mask_bark_url(cfg.get("bark_url", ""))
    has_key = bool(effective_api_key())
    public_cfg["has_api_key"] = has_key
    with events_lock:
        recent = list(events)
    rows = cached_ema()
    with ai_lock:
        ai = {
            "ready": bool(ai_ready),
            "has_api_key": has_key,
            "model": public_cfg["gemini_model"],
            "error": redact(ai_error),
        }
    with cache_lock:
        updated = ema_updated_at
    return {
        "ok": True,
        "config": public_cfg,
        "has_api_key": has_key,
        "edge_tts_available": public_cfg["edge_tts_available"],
        "node1": node,
        "ema": rows,
        "ema_updated_at": updated,
        "alerts": recent,
        "ai": ai,
        "ai_ready": ai["ready"],
        "quiet_now": is_quiet_now(),
        "monitor_running": bool(monitor_thread and monitor_thread.is_alive()),
    }


def update_config(data):
    global runtime_key_override
    allowed = {
        "node1_ip", "watch_symbols", "alarm_seconds", "quiet_hours_enabled",  "cooldown_minutes", "poll_seconds", "alert_bull_enabled", "alert_bear_enabled",
        "voice_enabled", "voice_name", "gemini_model", "gemini_api_key",
        "bark_enabled", "bark_url", "bark_quiet_mode", "clear_bark_url",
    }
    unknown = set(data) - allowed - {"watch_action", "symbol"}
    if unknown:
        raise ValueError("不支持的配置项：" + ", ".join(sorted(unknown)))

    action = data.get("watch_action")
    if action is not None:
        if len(data) != 2 or "symbol" not in data:
            raise ValueError("币种操作参数不正确")
        result = manage_watchlist(action, data["symbol"])
        if not result["ok"]:
            raise ValueError(result["error"])
        return get_state()
    if "symbol" in data:
        raise ValueError("缺少币种操作类型")

    changes = {}
    if "node1_ip" in data:
        changes["node1_ip"] = validate_ip(data["node1_ip"])
    if "watch_symbols" in data:
        changes["watch_symbols"] = normalize_watchlist(data["watch_symbols"])
    if "alarm_seconds" in data:
        changes["alarm_seconds"] = int_range(data["alarm_seconds"], "默认报警秒数", 1, 60)
    if "cooldown_minutes" in data:
        changes["cooldown_minutes"] = int_range(data["cooldown_minutes"], "冷却时间", 0, 10080)
    if "poll_seconds" in data:
        changes["poll_seconds"] = int_range(data["poll_seconds"], "刷新间隔", 5, 3600)
    for name in ("quiet_hours_enabled", "voice_enabled", "alert_bull_enabled", "alert_bear_enabled", "bark_enabled"):
        if name in data:
            if not isinstance(data[name], bool):
                raise ValueError(f"{name} 必须是布尔值")
            changes[name] = data[name]
    if "gemini_model" in data:
        changes["gemini_model"] = validate_model(data["gemini_model"])
    if "voice_name" in data:
        changes["voice_name"] = validate_voice_name(data["voice_name"])
    key = validate_key(data.get("gemini_api_key"))
    if key:
        changes["gemini_api_key"] = key
    clear_bark = data.get("clear_bark_url", False)
    if not isinstance(clear_bark, bool):
        raise ValueError("clear_bark_url 必须是布尔值")
    if clear_bark:
        if data.get("bark_url"):
            raise ValueError("不能同时清空和设置 Bark 推送链接")
        if data.get("bark_enabled") is True:
            raise ValueError("清空 Bark 推送链接时不能同时开启手机推送")
        changes.update(bark_url="", bark_enabled=False)
    elif "bark_url" in data and data["bark_url"] is not None:
        normalized_bark = normalize_bark_url(data["bark_url"])
        changes["bark_url"] = normalized_bark
        if not normalized_bark:
            if data.get("bark_enabled") is True:
                raise ValueError("清空 Bark 推送链接时不能同时开启手机推送")
            changes["bark_enabled"] = False
    if "bark_quiet_mode" in data:
        changes["bark_quiet_mode"] = validate_bark_quiet_mode(data["bark_quiet_mode"])

    with ai_lock:
        with cfg_lock:
            old = copy.deepcopy(cfg)
            if changes.get("bark_enabled") is True and not changes.get("bark_url", cfg.get("bark_url", "")):
                raise ValueError("请先填写并保存 Bark 推送链接或 Key，再开启手机推送")
            commit_cfg(changes)
        if key:
            runtime_key_override = key
        model_changed = old.get("gemini_model") != cfg.get("gemini_model")
        if key or model_changed:
            # 保留原有硬件会话无需阻塞；进行中的请求使用自己的 chat 引用。
            init_ai()
    if old.get("node1_ip") != cfg.get("node1_ip"):
        invalidate_node_cache()
    if old.get("watch_symbols") != cfg.get("watch_symbols"):
        wake_watchlist()
    if old.get("poll_seconds") != cfg.get("poll_seconds"):
        # 间隔在下一次监控循环中更新；先记录变更时间点。
        poll_changed.set()
        monitor_wake.set()
    labels = {
        "node1_ip": "01 号 IP",
        "cooldown_minutes": "冷却时间",
        "poll_seconds": "刷新间隔",
        "watch_symbols": "监控币种",
        "alarm_seconds": "默认报警秒数",
        "quiet_hours_enabled": "夜间静音",
        "voice_enabled": "语音播报",
        "voice_name": "语音音色",
        "alert_bull_enabled": "多头报警",
        "alert_bear_enabled": "跌破报警",
        "bark_enabled": "手机推送",
        "bark_url": "Bark 推送链接",
        "bark_quiet_mode": "夜间 Bark 推送",
        "gemini_model": "Gemini 模型",
        "gemini_api_key": "Gemini API Key",
    }
    changed = [labels[k] for k in changes if old.get(k) != changes[k]]
    if key and "Gemini API Key" not in changed:
        changed.append("Gemini API Key")
    if changed:
        log_event("已更新设置：" + "、".join(changed))
    return get_state()


def local_command(text):
    """保留原版斜杠快捷指令，没有 AI 时也能控制硬件。"""
    if text.startswith("/ip "):
        state = update_config({"node1_ip": text.split(" ", 1)[1].strip()})
        return "已保存 01 号 IP 为 " + state["config"]["node1_ip"]

    def show(result):
        if not isinstance(result, dict):
            return str(result)
        if not result.get("ok", True):
            return "操作失败：" + str(result.get("error", "未知错误"))
        return json.dumps(result, ensure_ascii=False)

    if text == "/status":
        d = get_desk_status()
        if not d.get("ok"):
            return "01 号未连接：" + str(d.get("error", ""))
        return (
            f"室内温度 {d['indoor_temp_c']}°C，湿度 {d['indoor_humi_pct']}%。"
            f"番茄钟{'运行中' if d['pomodoro_running'] else '未运行'}，"
            f"剩余 {d['pomodoro_remaining_sec']} 秒。"
        )
    if text == "/ema":
        lines = []
        for item in check_all_symbols():
            if item.get("ok"):
                flag = item["status_text"]
                lines.append(
                    f"{item['symbol']}：现价 {item['live_price']} | 上根15m收盘 {item['last_closed_15m']} | "
                    f"EMA20 {item['ema20']} | EMA60 {item['ema60']} | EMA200 {item['ema200']} | {flag}"
                )
            else:
                lines.append(f"{item['symbol']}：{item.get('error')}")
        return "\n".join(lines) or "当前没有监控币种。"
    if text == "/pomo":
        return show(control_pomodoro("start"))
    if text == "/alarm" or text.startswith("/alarm "):
        parts = text.split()
        sec = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        return show(control_buzzer_alarm(True, sec))
    if text == "/stop":
        return show(control_buzzer_alarm(False))
    return None


def send_chat(message):
    if not isinstance(message, str) or not message.strip():
        raise ValueError("请输入消息")
    message = message.strip()
    if len(message) > 4000:
        raise ValueError("消息太长，请控制在 4000 字以内")
    if not chat_send_lock.acquire(timeout=1):
        return {"ok": False, "error": "上一条消息仍在处理中，请稍候。", "state": get_state()}, 409
    try:
        local = local_command(message) if message.startswith("/") else None
        if local is not None:
            reply = redact(local)
        else:
            with ai_lock:
                current_chat = chat
                ready = ai_ready
                error = ai_error
            if not ready or current_chat is None:
                return {
                    "ok": False,
                    "error": error or "Gemini 尚未就绪，请在设置中保存 API Key。",
                    "state": get_state(),
                }, 503
            try:
                resp = current_chat.send_message(message)
                reply = redact(resp.text or "操作已完成，AI 没有返回文字内容。")
            except Exception as e:
                error = "AI 调用出错：" + redact(e)
                log_event(error, "error")
                return {"ok": False, "error": error, "state": get_state()}, 502
        with events_lock:
            chat_history.append({"role": "user", "text": redact(message)})
            chat_history.append({"role": "assistant", "text": reply})
        return {"ok": True, "reply": reply, "state": get_state()}, 200
    finally:
        chat_send_lock.release()


class Handler(BaseHTTPRequestHandler):
    server_version = "AIButler"
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def log_message(self, fmt, *args):
        # 不记录轮询请求和任何请求正文，避免泄露敏感信息。
        pass

    def send_bytes(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        )
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def send_json(self, status, data):
        # 所有 JSON 响应统一脱敏，清理非有限浮点数。
        def clean(value):
            if isinstance(value, dict):
                return {k: clean(v) for k, v in value.items() if k not in ("gemini_api_key", "api_key", "GEMINI_API_KEY", "bark_url")}
            if isinstance(value, (list, tuple)):
                return [clean(v) for v in value]
            if isinstance(value, str):
                return redact(value)
            if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
                return None
            return value

        body = json.dumps(clean(data), ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_json_body(status, body)

    def send_json_body(self, status, body):
        self.send_bytes(status, body, "application/json; charset=utf-8")

    def allowed_request(self, write=False):
        host = self.headers.get("Host", "").lower()
        allowed_hosts = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        if host not in allowed_hosts:
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin.lower() not in {f"http://{h}" for h in allowed_hosts}:
            return False
        if write and self.headers.get("Sec-Fetch-Site", "").lower() == "cross-site":
            return False
        return True

    def do_GET(self):
        try:
            if not self.allowed_request():
                self.close_connection = True
                self.send_json(403, {"ok": False, "error": "仅允许本机访问"})
                return
            path = urlsplit(self.path).path
            if path in ("/", "/index.html"):
                self.send_bytes(200, HTML.encode("utf-8"), "text/html; charset=utf-8")
            elif path == "/api/state":
                self.send_json(200, get_state())
            elif path == "/api/chat":
                with events_lock:
                    history = list(chat_history)
                self.send_json(200, {"ok": True, "history": history})
            elif path == "/api/health":
                self.send_json(200, {"ok": True, "service": "mac-ai-butler-web"})
            elif path == "/favicon.ico":
                self.send_bytes(204, b"", "image/x-icon")
            else:
                self.send_json(404, {"ok": False, "error": "接口不存在"})
        except Exception as e:
            self.close_connection = True
            self.send_json(500, {"ok": False, "error": redact(e)})

    def do_POST(self):
        try:
            if not self.allowed_request(write=True):
                self.close_connection = True
                self.send_json(403, {"ok": False, "error": "仅允许本机同源访问"})
                return
            path = urlsplit(self.path).path
            if path not in ("/api/chat", "/api/pomo", "/api/alarm", "/api/ema/refresh", "/api/config", "/api/bark/test", "/api/voice/test"):
                self.close_connection = True
                self.send_json(404, {"ok": False, "error": "接口不存在"})
                return
            if self.headers.get("Transfer-Encoding"):
                self.close_connection = True
                raise ValueError("不支持的请求传输方式")
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self.close_connection = True
                raise ValueError("请求长度不正确") from None
            if length < 0 or length > 65536:
                self.close_connection = True
                self.send_json(413, {"ok": False, "error": "请求内容过大"})
                return
            ctype = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if length == 0 and path in ("/api/ema/refresh", "/api/bark/test", "/api/voice/test"):
                data = {}
            else:
                if ctype != "application/json":
                    self.close_connection = True
                    self.send_json(415, {"ok": False, "error": "请使用 application/json"})
                    return
                raw = self.rfile.read(length)
                try:
                    data = json.loads(raw.decode("utf-8")) if raw else {}
                except (UnicodeDecodeError, json.JSONDecodeError):
                    raise ValueError("请求不是有效的 JSON") from None
            if not isinstance(data, dict):
                raise ValueError("请求内容必须是 JSON 对象")

            status = 200
            if path == "/api/chat":
                payload, status = send_chat(data.get("message"))
            elif path == "/api/config":
                payload = {"ok": True, "state": update_config(data)}
            elif path == "/api/bark/test":
                payload = bark_test(data.get("bark_url"))
            elif path == "/api/voice/test":
                try:
                    payload = voice_test(data.get("voice_name"), data.get("text"))
                except RuntimeError as e:
                    status = 503
                    payload = {"ok": False, "error": redact(e), "message": redact(e)}
            elif path == "/api/ema/refresh":
                rows = refresh_ema(force_1h=True)
                payload = {"ok": True, "rows": rows, "ema": rows, "ema_updated_at": ema_updated_at}
            elif path == "/api/pomo":
                action = data.get("action")
                if action not in ("start", "pause", "reset", "rst", "toggle"):
                    raise ValueError("action 只能是 start / pause / reset")
                result = control_pomodoro(action)
                status = 200 if result.get("ok", True) else 502
                payload = {"ok": status == 200, "result": result}
                if status != 200:
                    payload["error"] = result.get("error", "01 号操作失败")
                payload["state"] = get_state()
            elif path == "/api/alarm":
                on = data.get("on")
                if not isinstance(on, bool):
                    raise ValueError("on 必须是 true 或 false")
                sec = 0
                if on and data.get("sec") is not None:
                    sec = int_range(data["sec"], "报警秒数", 1, 60)
                mode = data.get("mode", "bear")
                msg = data.get("msg", "")
                if mode not in ("bull", "bear"):
                    raise ValueError("mode 只能是 bull 或 bear")
                if not isinstance(msg, str):
                    raise ValueError("msg 必须是文本")
                result = control_buzzer_alarm(on, sec, mode=mode, msg=msg)
                status = 200 if result.get("ok", True) else 502
                payload = {"ok": status == 200, "result": result}
                if status != 200:
                    payload["error"] = result.get("error", "01 号操作失败")
                payload["state"] = get_state()
            self.send_json(status, payload)
        except ValueError as e:
            self.send_json(400, {"ok": False, "error": redact(e)})
        except Exception as e:
            self.close_connection = True
            self.send_json(500, {"ok": False, "error": redact(e)})


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    global monitor_thread
    server = LocalServer((HOST, PORT), Handler)
    ensure_log_append()
    trim_log_if_needed()
    load_alert_state()
    if not os.path.exists(CONFIG_FILE):
        with cfg_lock:
            save_cfg(cfg)
    init_ai()
    monitor_thread = threading.Thread(target=ema_monitor_loop, name="ema-monitor", daemon=True)
    monitor_thread.start()
    log_event(f"AI 桌面量化管家已启动：http://{HOST}:{PORT}，每 {cfg['poll_seconds']} 秒检查 15m EMA20/60/200")

    def shutdown(signum, frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, shutdown)
    try:
        server.serve_forever(poll_interval=0.5)
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        stop_event.set()
        monitor_wake.set()
        server.server_close()


HTML = r'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark">
<title>AI 桌面量化管家</title>
<link rel="icon" href="data:,">
<style>
:root{color-scheme:dark;--bg:#0b1018;--panel:#121a26;--panel2:#172231;--line:#253246;--text:#e9eff8;--muted:#91a0b5;--accent:#5eead4;--blue:#7aa7ff;--red:#fb7185;--gold:#fbbf24}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;background:radial-gradient(1100px 500px at 15% -15%,#14313b 0%,transparent 65%),var(--bg);color:var(--text);font:14px/1.5 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei","Segoe UI",sans-serif}
button,input{font:inherit}
button{cursor:pointer;border:1px solid var(--line);background:#1b2738;color:var(--text);border-radius:10px;padding:8px 13px;transition:background .15s,border-color .15s,opacity .15s;white-space:nowrap}
button:hover:not(:disabled){background:#25354b;border-color:#425977}
button:focus-visible,input:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
button:disabled{opacity:.48;cursor:not-allowed}
button.primary{background:linear-gradient(135deg,#5eead4,#38bdf8);border-color:transparent;color:#071923;font-weight:700}
button.primary:hover:not(:disabled){background:linear-gradient(135deg,#8af5e3,#70d0fa)}
button.danger{color:#fda4af;background:#2b1c28;border-color:#553044}
button.danger:hover:not(:disabled){background:#3d2433;border-color:#784052}
input{width:100%;min-width:0;background:#0c1420;border:1px solid #2c3b50;border-radius:10px;color:var(--text);padding:9px 11px}
input::placeholder{color:#738197}
.wrap{max-width:1280px;margin:0 auto;padding:24px 24px 40px}
header{display:flex;align-items:center;justify-content:space-between;gap:18px;margin-bottom:22px}
.brand{display:flex;align-items:center;gap:13px;min-width:0}
.logo{width:44px;height:44px;border-radius:13px;display:grid;place-items:center;background:linear-gradient(135deg,#5eead4,#38bdf8);color:#08202a;flex-shrink:0}
h1{font-size:23px;line-height:1.2;margin:0;letter-spacing:.3px}
.sub{color:var(--muted);font-size:12px;margin-top:5px;display:flex;align-items:center;gap:7px}
.dot{width:8px;height:8px;border-radius:50%;background:#64748b;display:inline-block;flex-shrink:0}
.dot.online{background:#34d399;box-shadow:0 0 9px #34d399aa}
.dot.offline{background:#fb7185}
.header-actions,.actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.toggle{display:inline-flex;gap:8px;align-items:center;font-size:13px}
.switch{width:27px;height:16px;border-radius:20px;background:#435168;position:relative;display:inline-block;transition:.15s}
.switch:after{content:"";position:absolute;width:12px;height:12px;border-radius:50%;background:#fff;top:2px;left:2px;transition:.15s}
.toggle[aria-pressed="true"] .switch{background:#14b8a6}
.toggle[aria-pressed="true"] .switch:after{transform:translateX(11px)}
.panel{background:linear-gradient(180deg,#141e2c,#111925);border:1px solid var(--line);border-radius:17px;padding:20px;box-shadow:0 12px 30px #00000020;min-width:0}
.panel-head{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:17px}
h2{font-size:16px;margin:0;font-weight:650;display:flex;align-items:center;gap:9px}
h2:before{content:"";width:4px;height:16px;border-radius:4px;background:var(--accent)}
.top{display:grid;grid-template-columns:minmax(360px,.72fr) minmax(0,1.65fr);gap:18px}
.control-row>*:first-child,.control-row>*:first-child *{white-space:nowrap}
.control-row>*:first-child{flex:0 0 auto}
.metrics{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:12px}
.metric{background:#0e1622;border:1px solid #202d3e;border-radius:12px;padding:13px 14px}
.label{color:var(--muted);font-size:12px}
.metric-value{font-size:30px;font-weight:650;letter-spacing:-1px;margin-top:3px;font-variant-numeric:tabular-nums}
.unit{font-size:15px;color:var(--muted);font-weight:400;margin-left:3px;letter-spacing:0}
.meta{font-size:12px;color:var(--muted);margin-top:2px}
.control-row{flex-wrap:wrap;display:flex;justify-content:space-between;align-items:center;gap:10px;padding:13px 0;border-top:1px solid var(--line)}
.control-row:last-child{padding-bottom:0}
.timer{font-size:22px;font-weight:650;font-variant-numeric:tabular-nums;line-height:1.2}
.control-row button,.small{padding:6px 10px;font-size:13px}
.seconds{width:62px;padding:6px 5px;text-align:center}
.ema-tools{display:flex;gap:8px;margin-bottom:13px}
.ema-tools input{max-width:240px}
.table-wrap{overflow-x:auto}
table{width:100%;border-collapse:collapse;text-align:left;white-space:nowrap}
th{font-size:12px;color:var(--muted);font-weight:500;padding:10px 8px;border-bottom:1px solid var(--line)}
td{padding:15px 8px;border-bottom:1px solid #202c3c;font-variant-numeric:tabular-nums}
tbody tr:last-child td{border-bottom:0}
.symbol{font-weight:650}
.symbol small{display:block;font-weight:400;color:var(--muted);font-size:11px}
.up{color:#6ee7b7}.down{color:#fda4af}
.badge{display:inline-flex;align-items:center;border-radius:999px;padding:3px 9px;font-size:12px;background:#1d2939;color:var(--muted)}
.badge.up{background:#10382f;color:#6ee7b7}
.badge.down{background:#392333;color:#fda4af}
.badge.warn{background:#3a3020;color:#fcd34d}
.badge.above{background:#12313d;color:#7dd3fc}
.remove{border:0;background:transparent;color:var(--muted);padding:2px 7px;font-size:18px;line-height:1}
.remove:hover:not(:disabled){color:var(--red);background:#2b1c28}
.alert-tools{flex-wrap:wrap;align-items:center}
.pill{border-radius:999px;padding:6px 11px}
.trend-line{display:flex;align-items:center;gap:5px;margin-top:4px}
.badge.trend{font-size:11px;padding:1px 6px}
.trend-line small{font-size:10px;color:var(--muted);font-weight:400}
@media(max-width:760px){.td-placeholder{display:none}tbody td:nth-child(6){grid-column:1/-1}#addForm.alert-tools{display:grid;grid-template-columns:1fr 1fr}#addForm.alert-tools input{width:100%;max-width:none}#addForm.alert-tools>span{display:none}#bullToggle{grid-column:1;justify-content:center}#bearToggle{grid-column:2;justify-content:center}#addForm.alert-tools{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}#addBtn{justify-self:stretch}}
.ema-foot{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;border-top:1px solid var(--line);padding-top:12px;margin-top:5px;color:var(--muted);font-size:12px}
.lower{display:grid;grid-template-columns:minmax(0,1.65fr) minmax(300px,1fr);gap:18px;margin-top:18px}
.chat{display:flex;flex-direction:column}
.messages{height:340px;overflow-y:auto;display:flex;flex-direction:column;gap:12px;padding:3px 3px 14px;scroll-behavior:smooth}
.msg{max-width:85%;padding:11px 14px;border-radius:13px;background:#1b2839;white-space:pre-wrap;overflow-wrap:anywhere;align-self:flex-start;border-top-left-radius:4px}
.msg.user{align-self:flex-end;background:#174b53;border-top-left-radius:13px;border-top-right-radius:4px}
.msg.error{background:#3b202b;color:#fecdd3}
.msg .who{font-size:11px;color:#a7b7cb;margin-bottom:3px}
.quick{display:flex;flex-wrap:wrap;gap:7px;padding:12px 0;border-top:1px solid var(--line)}
.quick button{border-radius:999px;font-size:12px;padding:6px 11px;color:#c6d4e5;background:#172333;white-space:normal;text-align:left}
.chat-form{display:flex;gap:9px}
.chat-form input{padding:11px 13px}
.chat-form button{padding:0 22px}
.side{display:flex;flex-direction:column;gap:18px;min-width:0}
.logs{list-style:none;padding:0;margin:0;max-height:490px;overflow-y:auto}
.logs li{display:grid;grid-template-columns:8px 1fr;gap:10px;padding:11px 0;border-bottom:1px solid #202c3c;overflow-wrap:anywhere}
.logs li:first-child{padding-top:0}
.logs li:last-child{border-bottom:0;padding-bottom:0}
.logs .logdot{width:7px;height:7px;border-radius:50%;background:#5b8def;margin-top:7px}
.logs .alert .logdot{background:#34d399;box-shadow:0 0 7px #34d399}
.logs .warning .logdot{background:#fbbf24}
.logs .error .logdot{background:#fb7185}
.logs time{display:block;color:var(--muted);font-size:11px;margin-top:3px}
.settings{margin-top:18px;grid-column:1/-1}
.settings summary{cursor:pointer;font-weight:650;font-size:16px;list-style-position:inside}
.settings[open] summary{margin-bottom:18px}
.form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:15px}
.form-grid label{display:flex;flex-direction:column;gap:6px;color:#bcc8d8;font-size:13px}
.checks{display:flex;gap:22px;flex-wrap:wrap;margin:17px 0}
.checks label{display:flex;align-items:center;gap:7px;cursor:pointer}
.checks input{width:auto;accent-color:#2dd4bf}
.hint{font-size:12px;color:var(--muted);font-weight:400}
.toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);background:#203047;border:1px solid #425775;padding:11px 18px;border-radius:12px;box-shadow:0 8px 30px #0008;z-index:10;max-width:calc(100% - 32px);overflow-wrap:anywhere}
.toast.error{background:#432331;border-color:#8d4056}
.empty{color:var(--muted);text-align:center;padding:25px!important}
.spinner{display:inline-block;width:12px;height:12px;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;animation:spin .7s linear infinite;vertical-align:-1px;margin-right:6px}
@keyframes spin{to{transform:rotate(360deg)}}
.offline-note{font-size:12px;color:#fbbf24;margin:-2px 0 12px}
@media(min-width:761px){
 th,td{padding-left:5px;padding-right:5px}
 th:first-child,td:first-child{padding-left:2px}
}
@media(min-width:761px) and (max-width:1080px){
 .top{grid-template-columns:1fr}.lower{grid-template-columns:1fr}.control-row{align-items:flex-start;flex-direction:column}
}
@media(max-width:760px){
 .wrap{padding:15px 12px 28px}header{align-items:flex-start;flex-direction:column;gap:14px}
 h1{font-size:21px}.top,.lower{grid-template-columns:minmax(0,1fr);gap:13px}
 .panel{padding:16px;border-radius:14px}.header-actions{width:100%}
 .control-row{flex-wrap:wrap}.form-grid{grid-template-columns:1fr}
 .top{grid-template-columns:minmax(0,1fr)}
 table,tbody{display:block}thead{display:none}
 tbody tr{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px 8px;padding:13px 0;border-bottom:1px solid var(--line);align-items:center;position:relative}
 tbody tr:last-child{border-bottom:0}
 td,th{padding:0;border:0}table{font-size:13px}
 td:nth-child(1){grid-column:1;grid-row:1}
 td:nth-child(2){grid-column:2;grid-row:1}
 td:nth-child(6){grid-column:1/3;grid-row:3;justify-self:start}
 td:nth-child(7){grid-column:3;grid-row:1;text-align:right}
 td:nth-child(3){grid-column:1;grid-row:2}
 td:nth-child(4){grid-column:2;grid-row:2}
 td:nth-child(5){grid-column:3;grid-row:2}
 td:nth-child(2):before,td:nth-child(3):before,td:nth-child(4):before,td:nth-child(5):before{display:block;color:var(--muted);font-size:11px;content:attr(data-label)}
 td.empty{grid-column:1/-1}
 .messages{height:300px}.msg{max-width:94%}.ema-tools input{max-width:none;flex:1}
}
@media(prefers-reduced-motion:reduce){*{transition:none!important;scroll-behavior:auto!important;animation:none!important}}
</style>
</head>
<body>
<div class="wrap">
 <header>
  <div class="brand">
   <div class="logo"><svg width="25" height="25" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 11 12 3l9 8"/><path d="M5 10v10h14V10"/><path d="M8 15h2l2-4 2 6 2-2"/></svg></div>
   <div><h1>AI 桌面量化管家</h1><div class="sub"><span id="connDot" class="dot"></span><span id="connText">正在连接 01 号…</span></div></div>
  </div>
  <div class="header-actions">
   <button id="quietToggle" class="toggle" aria-pressed="false" title="23:00–07:00 只弹 Mac 通知"><span class="switch"></span>夜间静音</button>
   <button id="voiceToggle" class="toggle" aria-pressed="false"><span class="switch"></span>语音播报</button>
   <button id="barkToggle" class="toggle pill" aria-pressed="false" title="iPhone Bark 手机推送"><span class="switch"></span>手机推送</button>
   <button id="settingsBtn">设置</button>
  </div>
 </header>

 <section class="top">
  <article class="panel">
   <div class="panel-head"><h2>01 号桌面状态</h2><span id="nodeIp" class="hint"></span></div>
   <div id="offlineNote" class="offline-note" hidden>01 号暂时离线，请确认开发板已通电且与 Mac 在同一局域网。</div>
   <div class="metrics">
    <div class="metric"><div class="label">室内温度</div><div class="metric-value"><span id="temp">--</span><span class="unit">°C</span></div><div id="outdoor" class="meta">室外 -- °C</div></div>
    <div class="metric"><div class="label">室内湿度</div><div class="metric-value"><span id="humi">--</span><span class="unit">%</span></div><div id="humiNote" class="meta">实时环境监测</div></div>
   </div>
   <div class="control-row">
    <div><div class="label">番茄钟 · <span id="pomoStatus">--</span></div><div id="timer" class="timer">--:--</div></div>
    <div class="actions">
     <button class="primary" data-pomo="start">开始</button>
     <button data-pomo="pause">暂停</button>
     <button data-pomo="reset">重置</button>
    </div>
   </div>
   <div class="control-row">
    <div style="width:100%">
     <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px">
      <div><span class="label">蜂鸣器测试</span> <span id="alarmStatus" class="hint"></span></div>
      <div class="actions"><input id="alarmSec" class="seconds" type="number" min="1" max="60" step="1" value="5" aria-label="蜂鸣器测试秒数"><span class="hint">秒</span></div>
     </div>
     <div class="actions">
      <button id="alarmBull" data-alarm-mode="bull">测试多头音</button>
      <button id="alarmBear" data-alarm-mode="bear">测试跌破音</button>
      <button id="alarmStop" class="danger">一键消音</button>
     </div>
    </div>
   </div>
  </article>

  <article class="panel">
   <div class="panel-head"><div><h2>15m EMA20 / 60 / 200 量化盯盘</h2><div id="emaSubtitle" class="hint" style="margin-top:6px">1000 根 15m K 线 · 多头成型(20&gt;60&gt;200) 或 跌破200线报警 · 每 30 秒检查</div></div><button id="refreshEma" class="small">手动刷新</button></div>
   <form id="addForm" class="ema-tools alert-tools"><input id="symbolInput" placeholder="添加币种，如 SOLUSDT" aria-label="添加监控币种" maxlength="24" autocomplete="off"><button type="submit" id="addBtn">添加币种</button><span style="flex:1"></span><button type="button" id="bullToggle" class="toggle pill" aria-pressed="true"><span class="switch"></span>多头报警</button><button type="button" id="bearToggle" class="toggle pill" aria-pressed="true"><span class="switch"></span>跌破报警</button></form>
   <div class="table-wrap">
    <table>
     <thead><tr><th>币种</th><th>现价</th><th>EMA20</th><th>EMA60</th><th>EMA200</th><th>状态</th><th><span class="hint"></span></th></tr></thead>
     <tbody id="emaBody"><tr><td colspan="7" class="empty">正在获取行情…</td></tr></tbody>
    </table>
   </div>
   <div class="ema-foot"><span id="emaCooldown">仅按已收盘 15m K 线报警 · 冷却 60 分钟</span><span id="emaUpdated">等待更新</span></div>
  </article>
 </section>

 <section class="lower">
  <article class="panel chat">
   <div class="panel-head"><h2>Gemini AI 对话控硬件</h2><span id="aiStatus" class="badge">检查中</span></div>
   <div id="messages" class="messages" aria-live="polite"></div>
   <div id="quick" class="quick"></div>
   <form id="chatForm" class="chat-form">
    <input id="chatInput" placeholder="问点什么，或让 AI 控制桌面硬件…" aria-label="聊天消息" maxlength="4000" autocomplete="off">
    <button id="sendBtn" class="primary" type="submit">发送</button>
   </form>
  </article>

  <div class="side">
   <article class="panel" style="flex:1">
    <div class="panel-head"><h2>最近报警与事件</h2><span class="hint">最近 20 条</span></div>
    <ul id="logs" class="logs"></ul>
   </article>
  </div>
 </section>

 <details id="settings" class="panel settings">
  <summary>设置</summary>
  <form id="settingsForm">
   <div class="form-grid">
    <label>01 号 IP<input id="cfgIp" required placeholder="192.168.1.x" autocomplete="off"></label>
    <label>默认报警秒数（1–60 秒）<input id="cfgAlarm" type="number" min="1" max="60" step="1" required></label>
    <label>Gemini API Key<input id="cfgKey" type="password" autocomplete="new-password" placeholder="输入 API Key"><span id="keyHint" class="hint"></span></label>
    <label>Gemini 模型<input id="cfgModel" required autocomplete="off" spellcheck="false"></label>
    <label>冷却时间（分钟）<input id="cfgCooldown" type="number" min="0" max="10080" step="1" value="60" required><span class="hint">同一币种、同一种报警的最短间隔；0 表示不冷却，但同一根 K 线仍不重复报警。</span></label>
    <label>检查间隔（秒）<input id="cfgPoll" type="number" min="5" max="3600" step="1" value="30" required><span class="hint">默认 30 秒；旧配置保留原来的检查间隔，可在这里修改。</span></label>
    <label style="grid-column:1/-1">监控币种（用逗号分隔）<input id="cfgSymbols" placeholder="BTCUSDT, ETHUSDT" autocomplete="off" spellcheck="false"></label>
    <div style="grid-column:1/-1;display:flex;flex-direction:column;gap:8px;border-top:1px solid var(--line);padding-top:15px">
     <label for="cfgBark" style="color:#bcc8d8;font-size:13px">Bark 推送链接 / Key</label>
     <input id="cfgBark" type="password" autocomplete="new-password" spellcheck="false" placeholder="粘贴 Bark 链接或 Key">
     <div class="actions">
      <button id="barkTest" type="button" class="small">测试手机推送</button>
      <button id="barkClear" type="button" class="small danger" hidden>清空</button>
      <span id="barkHint" class="hint"></span>
     </div>
    </div>
    <label>夜间静音时 Bark<select id="cfgBarkQuiet" style="width:100%;background:#0c1420;border:1px solid #2c3b50;border-radius:10px;color:var(--text);padding:9px 11px;font:inherit"><option value="passive">静默推送（不响铃）</option><option value="mute">完全不推送</option></select></label>
    <label style="flex-direction:row;align-items:center;gap:8px;align-self:end;padding:9px 0"><input id="cfgBarkEnabled" type="checkbox" style="width:auto;accent-color:#2dd4bf">启用 iPhone 手机推送</label>
    <div style="grid-column:1/-1;display:flex;flex-direction:column;gap:8px;border-top:1px solid var(--line);padding-top:15px">
     <label for="cfgVoiceName" style="color:#bcc8d8;font-size:13px">语音音色</label>
     <div style="display:flex;gap:8px;align-items:center">
      <select id="cfgVoiceName" style="flex:1;min-width:0;background:#0c1420;border:1px solid #2c3b50;border-radius:10px;color:var(--text);padding:9px 11px;font:inherit">
       <option value="zh-CN-XiaoxiaoNeural">晓晓 · 温柔女声（默认）</option>
       <option value="zh-CN-YunxiNeural">云希 · 阳光男声</option>
       <option value="zh-CN-YunjianNeural">云健 · 新闻男声</option>
       <option value="zh-CN-XiaoyiNeural">晓伊 · 轻快女声</option>
       <option value="macos-say">macOS 系统离线语音</option>
      </select>
      <button id="voiceTest" type="button">测试语音播报</button>
     </div>
     <span id="voiceHint" class="hint"></span>
    </div>
   </div>
   <div class="checks">
    <label><input id="cfgQuiet" type="checkbox">夜间静音（23:00–07:00）</label>
    <label><input id="cfgVoice" type="checkbox">中文语音播报</label>
   </div>
   <div class="actions"><button id="saveBtn" class="primary" type="submit">保存设置</button><button id="cancelSettings" type="button">取消</button><span class="hint">配置仅保存在这台 Mac 上。</span></div>
  </form>
 </details>
</div>
<div id="toast" class="toast" role="status" hidden></div>
<script>
"use strict";
const $ = id => document.getElementById(id);
let state = null;
let sending = false;
let pollBusy = false;
let toastTimer = null;
let requestVersion = 0;
let settingsWatch = "";
let lastLogs = "";
let timerBase = null;

function toast(message, error=false){
 const el=$("toast"); el.textContent=message; el.className="toast"+(error?" error":""); el.hidden=false;
 clearTimeout(toastTimer); toastTimer=setTimeout(()=>{el.hidden=true;},error?5000:2600);
}
async function api(path, body, timeout=15000){
 const ctrl=new AbortController();
 const timer=setTimeout(()=>ctrl.abort(),timeout);
 try{
  const opts={signal:ctrl.signal,cache:"no-store"};
  if(body!==undefined){opts.method="POST";opts.headers={"Content-Type":"application/json"};opts.body=JSON.stringify(body);}
  const r=await fetch(path,opts);
  let data;
  try{data=await r.json();}catch(e){throw new Error("后台返回了无效数据");}
  if(!r.ok || data.ok===false){
   const err=new Error(data.error||("请求失败 HTTP "+r.status));err.data=data;throw err;
  }
  return data;
 }catch(e){
  if(e.name==="AbortError")throw new Error("请求超时，请稍后重试");
  if(e instanceof TypeError)throw new Error("无法连接本地后台，请确认 AI 管家正在运行");
  throw e;
 }finally{clearTimeout(timer);}
}
function fmt(v, digits=2){
 if(v===null||v===undefined||v===""||!Number.isFinite(Number(v)))return "--";
 return Number(v).toLocaleString("zh-CN",{minimumFractionDigits:digits,maximumFractionDigits:digits});
}
function price(v){
 if(v===null||v===undefined||!Number.isFinite(Number(v)))return "--";
 const n=Number(v);
 if(n!==0&&Math.abs(n)<0.01)return Number(n.toPrecision(5)).toLocaleString("zh-CN",{maximumFractionDigits:10});
 return fmt(n,Math.abs(n)>=1000?2:Math.abs(n)>=1?3:4);
}
function clock(iso){
 if(!iso)return "--";
 const d=new Date(iso);
 return d.toLocaleTimeString("zh-CN",{hour12:false,timeZone:"Asia/Shanghai",hour:"2-digit",minute:"2-digit",second:"2-digit"});
}
function duration(sec){
 if(sec===null||sec===undefined||!Number.isFinite(Number(sec)))return "--:--";
 const s=Math.max(0,Math.ceil(Number(sec)));
 return String(Math.floor(s/60)).padStart(2,"0")+":"+String(s%60).padStart(2,"0");
}
function cell(tr,text,cls=""){
 const td=document.createElement("td");td.textContent=text;if(cls)td.className=cls;tr.appendChild(td);return td;
}
function renderEmaRows(rows){
 const body=$("emaBody");body.replaceChildren();
 if(!rows.length){const tr=document.createElement("tr");const td=cell(tr,"还没有监控币种，添加一个开始盯盘。","empty");td.colSpan=7;body.appendChild(tr);return;}
 for(const row of rows){
  const tr=document.createElement("tr");
  const sym=cell(tr,"","symbol");
  const name=document.createElement("span");name.textContent=row.symbol;sym.appendChild(name);
  if(row.ok){
   const sub=document.createElement("small");sub.textContent="15m 收盘 "+price(row.last_closed_15m);sym.appendChild(sub);
   cell(tr,price(row.live_price));cell(tr,price(row.ema20));cell(tr,price(row.ema60));cell(tr,price(row.ema200));
  }else{
   cell(tr,"--");cell(tr,"--");cell(tr,"--");cell(tr,"--");
  }
  const status=cell(tr,"");const badge=document.createElement("span");
  if(row.ok){
   if(row.status==="bull_align"){badge.className="badge up";badge.textContent="多头 20>60>200";}
   else if(row.status==="break_down"){badge.className="badge down";badge.textContent="跌破200线";}
   else{badge.className="badge above";badge.textContent="200线上";}
  }
  else if(row.pending){badge.className="badge";badge.textContent="加载中";}
  else{badge.className="badge warn";badge.textContent="获取失败";badge.title=row.error||"";}
  status.appendChild(badge);
  if(row.ok){
   const trend=document.createElement("div");trend.className="trend-line";
   const tag=document.createElement("span");
   tag.className="badge trend "+(row.trend_1h_ok?(row.above_ema200_1h?"up":"warn"):"");
   tag.textContent=row.trend_1h_ok?(row.above_ema200_1h?"1H 顺势":"1H 逆势"):"1H 未知";
   if(row.trend_1h_ok)tag.title="1H 收盘 "+price(row.close_1h)+" | 1H EMA200 "+price(row.ema200_1h)+" | "+(row.dist_1h_pct>=0?"+":"")+fmt(row.dist_1h_pct,2)+"%";
   else tag.title=row.trend_1h_error||"1H 数据暂不可用";
   trend.appendChild(tag);
   if(row.dist_ema20_pct!=null){
    const dist=document.createElement("small");
    dist.textContent="距EMA20 "+(row.dist_ema20_pct>=0?"+":"")+fmt(row.dist_ema20_pct,2)+"%";
    trend.appendChild(dist);
   }
   status.appendChild(trend);
  }
  const action=cell(tr,"");const remove=document.createElement("button");
  remove.className="remove";remove.type="button";remove.textContent="×";remove.title="删除 "+row.symbol;remove.setAttribute("aria-label","删除 "+row.symbol);
  remove.onclick=()=>runButton(remove,async()=>{
   const d=await api("/api/config",{watch_action:"remove",symbol:row.symbol});applyState(d.state,true);toast("已删除 "+row.symbol);
  });
  action.appendChild(remove);body.appendChild(tr);
 }
}
function renderEma(rows){renderEmaRows(rows);labelMarketCells();}
function labelMarketCells(){
 document.querySelectorAll("#emaBody tr").forEach(tr=>{
  const labels=["币种","现价","EMA20","EMA60","EMA200","状态",""];
  Array.from(tr.children).forEach((td,i)=>td.setAttribute("data-label",labels[i]||""));
 });
}
function setToggle(id,on){$(id).setAttribute("aria-pressed",String(Boolean(on)));}
function applyState(s,fresh=false){
 if(!s)return;
 if(fresh)requestVersion++;
 state=s;
 const c=s.config,n=s.node1||{};
 $("connDot").className="dot "+(n.ok?"online":"offline");
 $("connText").textContent=(n.ok?"01 号在线":"01 号离线")+" · "+c.node1_ip+(s.quiet_now?" · 当前处于夜间静音":"");
 $("nodeIp").textContent=c.node1_ip;
 $("offlineNote").hidden=Boolean(n.ok);
 $("temp").textContent=n.ok&&n.indoor_temp_c!=null?fmt(n.indoor_temp_c,1):"--";
 $("humi").textContent=n.ok&&n.indoor_humi_pct!=null?fmt(n.indoor_humi_pct,0):"--";
 $("outdoor").textContent="室外 "+(n.ok&&n.outdoor_temp_c!=null?fmt(n.outdoor_temp_c,1):"--")+" °C";
 if(n.ok&&n.indoor_humi_pct!=null){
  const h=Number(n.indoor_humi_pct),low=n.humi_low_threshold!=null?Number(n.humi_low_threshold):40;
  $("humiNote").textContent=h<low?"空气较干燥":h>70?"空气较潮湿":"湿度适宜";
 }else $("humiNote").textContent="实时环境监测";
 if(n.ok){
  const remain=Number(n.pomodoro_remaining_sec);
  $("pomoStatus").textContent=n.pomodoro_running?"专注中":remain===0?"已结束":remain===1500?"待开始":"已暂停";
  $("timer").textContent=duration(n.pomodoro_remaining_sec);
  timerBase={sec:remain,running:Boolean(n.pomodoro_running),at:Date.now()};
 }else{
  $("pomoStatus").textContent="未连接";$("timer").textContent="--:--";timerBase=null;
 }
 $("alarmStatus").textContent=n.ok?(n.alarm_on?"正在响铃":"静默"):"未连接";
 setToggle("quietToggle",c.quiet_hours_enabled);setToggle("voiceToggle",c.voice_enabled);
 if($("settings").open)syncVoiceHint();
 setToggle("barkToggle",c.bark_enabled);
 setToggle("bullToggle",c.alert_bull_enabled!==false);setToggle("bearToggle",c.alert_bear_enabled!==false);
 renderEma(s.ema||[]);
 $("emaUpdated").textContent=s.ema_updated_at?"更新于 "+clock(s.ema_updated_at):"等待更新";
 $("emaSubtitle").textContent="1000 根 15m K 线 · 多头成型(20>60>200) 或 跌破200线报警 · 每 "+c.poll_seconds+" 秒检查";
 $("emaCooldown").textContent="仅按已收盘 15m K 线报警 · 冷却 "+c.cooldown_minutes+" 分钟";
 const ai=$("aiStatus");
 ai.className="badge "+(s.ai_ready?"up":"warn");
 ai.textContent=s.ai_ready?c.gemini_model:(s.has_api_key?"AI 初始化失败":"未配置 API Key");
 ai.title=s.ai&&s.ai.error||"";
 const logs=JSON.stringify(s.alerts||[]);
 if(logs!==lastLogs){
  lastLogs=logs;const ul=$("logs");ul.replaceChildren();
  if(!(s.alerts||[]).length){const li=document.createElement("li");li.textContent="暂无事件";ul.appendChild(li);}
  for(const item of s.alerts||[]){
   const li=document.createElement("li");li.className=["info","alert","warning","error"].includes(item.level)?item.level:"info";
   const dot=document.createElement("span");dot.className="logdot";
   const content=document.createElement("div");content.textContent=item.message;
   const t=document.createElement("time");t.textContent=clock(item.time);t.dateTime=item.time;
   content.appendChild(t);li.append(dot,content);ul.appendChild(li);
  }
 }
}
async function poll(){
 if(pollBusy)return;
 pollBusy=true;const version=requestVersion;
 try{
  const s=await api("/api/state",undefined,6000);
  if(version===requestVersion)applyState(s);
 }catch(e){
  $("connDot").className="dot offline";$("connText").textContent="本地后台未连接，正在重试…";
 }finally{pollBusy=false;}
}
async function runButton(btn,fn){
 if(btn)btn.disabled=true;
 try{await fn();}
 catch(e){if(e.data&&e.data.state)applyState(e.data.state,true);toast(e.message,true);}
 finally{if(btn)btn.disabled=false;}
}
document.querySelectorAll("[data-pomo]").forEach(btn=>{
 btn.onclick=()=>runButton(btn,async()=>{
  const d=await api("/api/pomo",{action:btn.dataset.pomo});applyState(d.state,true);
 });
});
document.querySelectorAll("[data-alarm-mode]").forEach(btn=>{
 btn.onclick=()=>runButton(btn,async()=>{
  const input=$("alarmSec"),sec=Number(input.value);
  if(!input.value||!Number.isInteger(sec)||sec<1||sec>60)throw new Error("请输入 1–60 之间的整数秒数");
  const mode=btn.dataset.alarmMode;
  const rows=(state&&state.ema||[]).filter(r=>r.ok);
  const row=rows[0];
  let msg=mode==="bull"?"TEST BULL|20>60>200":"TEST BEAR|< EMA200";
  if(row){
   const short=row.symbol.endsWith("USDT")?row.symbol.slice(0,-4):row.symbol;
   const suffix=mode==="bull"?" 20>60>200":" < EMA200";
   const close=Number(row.last_closed_15m);
   const priceText=close>=1?close.toFixed(2):String(Number(close.toPrecision(5)));
   msg=short.slice(0,16-suffix.length)+suffix+"|"+priceText.slice(0,16);
  }
  const d=await api("/api/alarm",{on:true,sec,mode,msg});applyState(d.state,true);
  toast((mode==="bull"?"多头提示音":"跌破警告音")+"测试 "+sec+" 秒");
 });
});
$("alarmStop").onclick=()=>runButton($("alarmStop"),async()=>{
 const d=await api("/api/alarm",{on:false});applyState(d.state,true);toast("已消音");
});
for(const [id,key] of [["quietToggle","quiet_hours_enabled"],["voiceToggle","voice_enabled"],["bullToggle","alert_bull_enabled"],["bearToggle","alert_bear_enabled"]]){
 $(id).onclick=()=>{
  if(!state)return;
  runButton($(id),async()=>{
   const d=await api("/api/config",{[key]:!state.config[key]});applyState(d.state,true);
   if($("settings").open&&(key==="quiet_hours_enabled"||key==="voice_enabled"))$(key==="quiet_hours_enabled"?"cfgQuiet":"cfgVoice").checked=state.config[key];
  });
 };
}
$("refreshEma").onclick=()=>runButton($("refreshEma"),async()=>{
 const b=$("refreshEma");b.textContent="刷新中…";
 try{
  const d=await api("/api/ema/refresh",{},120000);
  requestVersion++;renderEma(d.rows);$("emaUpdated").textContent="更新于 "+clock(d.ema_updated_at);
  await poll();
  if(d.rows.some(r=>!r.ok))toast("部分币种行情获取失败，请查看事件记录",true);else toast("行情已刷新");
 }finally{b.textContent="手动刷新";}
});
$("addForm").onsubmit=e=>{
 e.preventDefault();
 const sym=$("symbolInput").value.trim().toUpperCase();
 if(!sym){toast("请输入币种，例如 SOLUSDT",true);return;}
 runButton($("addBtn"),async()=>{
  const d=await api("/api/config",{watch_action:"add",symbol:sym});applyState(d.state,true);
  $("symbolInput").value="";toast("已添加 "+(sym.endsWith("USDT")?sym:sym+"USDT"));
  setTimeout(poll,1000);
 });
};

function addMessage(role,text){
 const el=document.createElement("div");el.className="msg "+role;
 const who=document.createElement("div");who.className="who";who.textContent=role==="user"?"你":role==="error"?"提示":"Gemini";
 const content=document.createElement("div");content.textContent=text;
 el.append(who,content);$("messages").appendChild(el);
 $("messages").scrollTop=$("messages").scrollHeight;
 return el;
}
const quickCommands=["现在屋里几度？","看看 BTC/ETH 的 15 分钟 EMA20、EMA60、EMA200","帮我开个番茄钟","让蜂鸣器响 5 秒"];
for(const q of quickCommands){
 const b=document.createElement("button");b.type="button";b.textContent=q;b.onclick=()=>sendMessage(q);$("quick").appendChild(b);
}
async function sendMessage(value){
 const text=String(value).trim();
 if(!text||sending)return;
 sending=true;addMessage("user",text);$("chatInput").value="";
 const loading=addMessage("assistant","");
 const lc=loading.lastChild;lc.replaceChildren();
 const spin=document.createElement("span");spin.className="spinner";lc.append(spin,document.createTextNode("AI 正在处理…"));
 $("sendBtn").disabled=true;$("sendBtn").textContent="处理中";
 document.querySelectorAll("#quick button").forEach(b=>b.disabled=true);
 try{
  const d=await api("/api/chat",{message:text},180000);
  loading.remove();addMessage("assistant",d.reply);applyState(d.state,true);
 }catch(e){
  loading.remove();addMessage("error",e.message);
  if(e.data&&e.data.state)applyState(e.data.state,true);
 }finally{
  sending=false;$("sendBtn").disabled=false;$("sendBtn").textContent="发送";
  document.querySelectorAll("#quick button").forEach(b=>b.disabled=false);
  $("chatInput").focus();
 }
}
$("chatForm").onsubmit=e=>{e.preventDefault();sendMessage($("chatInput").value);};
$("chatInput").addEventListener("keydown",e=>{
 if(e.key==="Enter"&&(e.isComposing||e.keyCode===229))e.preventDefault();
});

function syncBarkSettings(c){
 $("cfgBark").placeholder=c.has_bark_url?"已保存 ("+c.bark_url_masked+")":"粘贴 Bark 链接或 Key";
 $("barkHint").textContent=c.has_bark_url?"已保存；留空保持不变。测试新链接不会自动保存。":"从 iPhone 上的 Bark App 复制推送链接或 Key。";
 $("barkClear").hidden=!c.has_bark_url;
}
$("barkToggle").onclick=()=>{
 if(!state)return;
 if(!state.config.bark_enabled&&!state.config.has_bark_url){
  $("settings").open=true;
  $("settings").scrollIntoView({behavior:"smooth",block:"start"});
  setTimeout(()=>$("cfgBark").focus(),350);
  toast("请先填写 Bark 推送链接或 Key");
  return;
 }
 runButton($("barkToggle"),async()=>{
  const d=await api("/api/config",{bark_enabled:!state.config.bark_enabled});
  applyState(d.state,true);
  if($("settings").open){
   $("cfgBarkEnabled").checked=Boolean(state.config.bark_enabled);
   $("cfgBarkEnabled").dataset.initial=String($("cfgBarkEnabled").checked);
  }
 });
};
$("cfgBark").addEventListener("input",()=>{
 if(state&&!state.config.has_bark_url&&$("cfgBark").value.trim()&&$("cfgBarkEnabled").dataset.initial==="false"){
  $("cfgBarkEnabled").checked=true;
 }
});
$("barkTest").onclick=()=>runButton($("barkTest"),async()=>{
 const value=$("cfgBark").value.trim();
 const d=await api("/api/bark/test",value?{bark_url:value}:{},12000);
 toast(d.message||"测试推送已发送");
});
$("barkClear").onclick=()=>{
 if(!window.confirm("确定清空已保存的 Bark 推送链接并关闭手机推送吗？"))return;
 runButton($("barkClear"),async()=>{
  const d=await api("/api/config",{clear_bark_url:true});
  applyState(d.state,true);
  $("cfgBark").value="";syncBarkSettings(d.state.config);
  $("cfgBarkEnabled").checked=false;$("cfgBarkEnabled").dataset.initial="false";
  toast("已清空 Bark 推送链接");
 });
};

function syncVoiceHint(){
 const hint=$("voiceHint");
 if(!state)return;
 if($("cfgVoiceName").value==="macos-say")hint.textContent="使用 macOS 系统离线语音，不需要联网。";
 else if(!(state.edge_tts_available||state.config.edge_tts_available))hint.textContent="当前未安装 edge-tts，将自动使用系统离线语音。可运行 python3 -m pip install edge-tts 安装免费的自然语音。";
 else hint.textContent="在线自然语音；网络异常时自动切换为系统离线语音。可先试听当前选择的音色，再保存。";
}
$("cfgVoiceName").addEventListener("change",syncVoiceHint);
$("voiceTest").onclick=()=>runButton($("voiceTest"),async()=>{
 const d=await api("/api/voice/test",{voice_name:$("cfgVoiceName").value});
 toast(d.message||"测试语音已加入播报队列");
});

function fillSettings(){
 if(!state)return;
 const c=state.config;
 $("cfgIp").value=c.node1_ip;$("cfgAlarm").value=c.alarm_seconds;$("cfgKey").value="";
 $("cfgCooldown").value=c.cooldown_minutes;$("cfgPoll").value=c.poll_seconds;
 $("cfgPoll").dataset.initial=String(c.poll_seconds);
 $("cfgCooldown").dataset.initial=String(c.cooldown_minutes);
 $("cfgModel").value=c.gemini_model;$("cfgSymbols").value=c.watch_symbols.join(", ");
 settingsWatch=JSON.stringify(c.watch_symbols);
 $("cfgQuiet").checked=c.quiet_hours_enabled;$("cfgVoice").checked=c.voice_enabled;
 $("cfgVoiceName").value=c.voice_name||"zh-CN-XiaoxiaoNeural";
 $("cfgVoiceName").dataset.initial=$("cfgVoiceName").value;
 syncVoiceHint();
 $("cfgBark").value="";syncBarkSettings(c);
 $("cfgBarkQuiet").value=c.bark_quiet_mode||"passive";
 $("cfgBarkQuiet").dataset.initial=$("cfgBarkQuiet").value;
 $("cfgBarkEnabled").checked=Boolean(c.bark_enabled);
 $("cfgBarkEnabled").dataset.initial=String($("cfgBarkEnabled").checked);
 $("keyHint").textContent=state.has_api_key?"已保存密钥；留空则保持不变。":"尚未配置密钥，可在这里保存。";
 $("cfgKey").placeholder=state.has_api_key?"留空保持现有密钥":"输入 Gemini API Key";
}
$("settings").addEventListener("toggle",()=>{
 if($("settings").open)fillSettings();else {$("cfgKey").value="";$("cfgBark").value="";}
});
$("settingsBtn").onclick=()=>{
 const d=$("settings");d.open=!d.open;
 if(d.open)d.scrollIntoView({behavior:"smooth",block:"start"});
};
$("cancelSettings").onclick=()=>{$("settings").open=false;};
$("settingsForm").onsubmit=e=>{
 e.preventDefault();
 runButton($("saveBtn"),async()=>{
  const body={
   node1_ip:$("cfgIp").value.trim(),
   alarm_seconds:Number($("cfgAlarm").value),
   ...($("cfgCooldown").value!==$("cfgCooldown").dataset.initial?{cooldown_minutes:Number($("cfgCooldown").value)}:{}),
   ...($("cfgPoll").value!==$("cfgPoll").dataset.initial?{poll_seconds:Number($("cfgPoll").value)}:{}),
   gemini_model:$("cfgModel").value.trim(),
   quiet_hours_enabled:$("cfgQuiet").checked,
   voice_enabled:$("cfgVoice").checked
  };
  const symbols=$("cfgSymbols").value.split(/[,，\s]+/).map(s=>s.trim()).filter(Boolean);
  // 未修改监控列表时，不覆盖聊天或卡片刚做的修改。
  if(symbols.join(",")!==JSON.parse(settingsWatch||"[]").join(","))body.watch_symbols=symbols;
  const key=$("cfgKey").value.trim();if(key)body.gemini_api_key=key;
  if($("cfgVoiceName").value!==$("cfgVoiceName").dataset.initial)body.voice_name=$("cfgVoiceName").value;
  const bark=$("cfgBark").value.trim();if(bark)body.bark_url=bark;
  if($("cfgBarkQuiet").value!==$("cfgBarkQuiet").dataset.initial)body.bark_quiet_mode=$("cfgBarkQuiet").value;
  if(String($("cfgBarkEnabled").checked)!==$("cfgBarkEnabled").dataset.initial)body.bark_enabled=$("cfgBarkEnabled").checked;
  const d=await api("/api/config",body);applyState(d.state,true);
  $("cfgKey").value="";$("cfgBark").value="";$("settings").open=false;
  if(d.state.has_api_key&&!d.state.ai_ready)toast("设置已保存，但 AI 初始化失败："+d.state.ai.error,true);
  else toast("设置已保存");
 });
};

setInterval(()=>{
 if(timerBase&&timerBase.running){
  const elapsed=Math.floor((Date.now()-timerBase.at)/1000);
  $("timer").textContent=duration(timerBase.sec-elapsed);
 }
},1000);
addMessage("assistant","你好，我是你的 AI 桌面管家。可以问我室内温湿度、查看 15 分钟均线，或直接控制番茄钟和蜂鸣器。");
api("/api/chat").then(d=>{
 if(!sending&&d.history&&d.history.length){
  $("messages").replaceChildren();
  for(const m of d.history)addMessage(m.role==="user"?"user":"assistant",m.text);
 }
}).catch(()=>{});
poll();
setInterval(poll,4000);
</script>
</body>
</html>'''


if __name__ == "__main__":
    main()
