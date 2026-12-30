import gc
import time
import socket
import network
from machine import Pin, PWM, freq

freq(160000000)

# ====== 配置区（填你自己的 Wi-Fi）======
WIFI_SSID = "YOUR_WIFI_SSID"
WIFI_PASS = "YOUR_WIFI_PASSWORD"
BUZZER_ACTIVE_LOW = True  # 如果蜂鸣器一上电就长鸣，改成 False
# 360° 舵机为可选件。最终桌面版已拆除舵机，D5 可悬空；下面代码仍保留舵机接口，方便以后加回。

# ====== 硬件初始化 ======
ain1 = Pin(4, Pin.OUT, value=0)   # D2
ain2 = Pin(16, Pin.OUT, value=0)  # D0
pwma = PWM(Pin(5), freq=50, duty=0)     # D1 (与舵机共用50Hz)
servo = PWM(Pin(14), freq=50, duty=0)   # D5 可选 360°舵机，默认停止；不接舵机时保持 duty(0)

ir_sensor = Pin(12, Pin.IN, Pin.PULL_UP)  # D6 反射红外 DO
buzzer = Pin(13, Pin.OUT, value=1 if BUZZER_ACTIVE_LOW else 0)  # D7

state = {"fan": 0, "servo": 90}
last_ir_ms = 0


def beep(ms=80):
    buzzer.value(0 if BUZZER_ACTIVE_LOW else 1)
    time.sleep_ms(ms)
    buzzer.value(1 if BUZZER_ACTIVE_LOW else 0)


def set_fan(pct):
    pct = max(0, min(100, int(pct)))
    state["fan"] = pct
    if pct == 0:
        ain1.value(0)
        ain2.value(0)
        pwma.duty(0)
    else:
        ain1.value(1)
        ain2.value(0)
        pwma.duty(int(pct * 10.23))


def set_servo(angle):
    angle = max(0, min(180, int(angle)))
    state["servo"] = angle
    if 85 <= angle <= 95:
        servo.duty(0)  # 360°舵机中位直接停转，不漂移
    else:
        duty = int(26 + (angle / 180.0) * 102)  # 0.5ms~2.5ms @ 50Hz
        servo.duty(duty)


def connect_wifi():
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        print("Connecting Wi-Fi...")
        wlan.connect(WIFI_SSID, WIFI_PASS)
        for _ in range(30):
            if wlan.isconnected():
                break
            time.sleep(0.5)
    ip = wlan.ifconfig()[0]
    print("Node2 IP:", ip)
    return ip


HTML = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Node2 物理执行站</title>
<style>
body{font-family:sans-serif;background:#111;color:#eee;padding:18px;max-width:420px;margin:auto}
.card{background:#1e1e1e;padding:16px;border-radius:12px;margin-bottom:14px}
input[type=range]{width:100%}
button{padding:8px 14px;margin:4px;border:0;border-radius:8px;background:#2b7cff;color:#fff;font-size:14px}
</style></head><body>
<h2>Node2 物理执行站</h2>
<div class="card">
  <div>风扇转速: <b id="fv">0</b>%</div>
  <input id="f" type="range" min="0" max="100" value="0" onchange="go()">
  <div><button onclick="sf(0)">停</button><button onclick="sf(50)">50%</button><button onclick="sf(100)">满速</button></div>
</div>
<div class="card">
  <div>360° 舵机: <b id="sv">90</b>°</div>
  <input id="s" type="range" min="0" max="180" value="90" onchange="go()">
  <div><button onclick="ss(0)">正转</button><button onclick="ss(90)">急停</button><button onclick="ss(180)">反转</button></div>
</div>
<div class="card"><button onclick="fetch('/api/set?beep=1')">蜂鸣器滴一声</button></div>
<script>
const f=document.getElementById('f'),s=document.getElementById('s');
function ui(d){f.value=d.fan;s.value=d.servo;fv.innerText=d.fan;sv.innerText=d.servo;}
function sf(v){f.value=v;go();}
function ss(v){s.value=v;go();}
function go(){fetch(`/api/set?fan=${f.value}&servo=${s.value}`).then(r=>r.json()).then(ui);}
fetch('/api/status').then(r=>r.json()).then(ui);
</script></body></html>"""


def send_resp(conn, body, ctype="text/html"):
    data = body.encode() if isinstance(body, str) else body
    hdr = (
        "HTTP/1.1 200 OK\r\n"
        "Content-Type: %s; charset=utf-8\r\n"
        "Content-Length: %d\r\n"
        "Connection: close\r\n\r\n" % (ctype, len(data))
    )
    conn.sendall(hdr.encode() + data)


def parse_qs(path):
    res = {}
    if "?" not in path:
        return res
    for kv in path.split("?", 1)[1].split("&"):
        if "=" in kv:
            k, v = kv.split("=", 1)
            res[k] = v
    return res


def handle_client(conn):
    try:
        conn.settimeout(1.0)
        req = b""
        while b"\r\n\r\n" not in req and len(req) < 1024:
            chunk = conn.recv(256)
            if not chunk:
                break
            req += chunk
        if not req:
            return
        line = req.split(b"\r\n", 1)[0].decode("utf-8", "ignore")
        parts = line.split(" ")
        path = parts[1] if len(parts) > 1 else "/"

        if path.startswith("/api/set"):
            qs = parse_qs(path)
            if "fan" in qs:
                set_fan(qs["fan"])
            if "servo" in qs:
                set_servo(qs["servo"])
            if qs.get("beep") == "1":
                beep(80)
            send_resp(conn, '{"fan":%d,"servo":%d}' % (state["fan"], state["servo"]), "application/json")
        elif path.startswith("/api/status"):
            send_resp(conn, '{"fan":%d,"servo":%d}' % (state["fan"], state["servo"]), "application/json")
        else:
            send_resp(conn, HTML, "text/html")
    except Exception as e:
        print("HTTP err:", e)
    finally:
        conn.close()
        gc.collect()


def check_ir_gesture():
    global last_ir_ms
    if ir_sensor.value() == 0:
        now = time.ticks_ms()
        if time.ticks_diff(now, last_ir_ms) > 600:
            last_ir_ms = now
            cur = state["fan"]
            nxt = 50 if cur == 0 else (100 if cur == 50 else 0)
            set_fan(nxt)
            beep(60)
            print("Gesture -> Fan:", nxt)


def main():
    set_servo(90)
    set_fan(0)
    beep(60)
    ip = connect_wifi()
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", 80))
    srv.listen(3)
    srv.settimeout(0.05)
    print("Ready: http://%s/" % ip)

    while True:
        check_ir_gesture()
        try:
            conn, _ = srv.accept()
            handle_client(conn)
        except OSError:
            pass


main()
