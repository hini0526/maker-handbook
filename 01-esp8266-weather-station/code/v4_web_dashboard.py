import os, gc, time, socket, ujson, network, ntptime, dht, ssd1306
from machine import Pin, SoftI2C
gc.collect()

# ===== 只需要改这 4 行 =====
WIFI_SSID = "你的2.4G_WiFi名"
WIFI_PASS = "你的WiFi密码"
LAT = 39.9042    # 纬度（默认北京）
LON = 116.4074   # 经度（默认北京）

CFG_F = "config.json"
HIS_F = "history.csv"
MAX_H = 48
LOG_MS = 600000
W_MS = 600000
NTP_MS = 21600000

i2c = SoftI2C(scl=Pin(5), sda=Pin(4), freq=400000)
oled = ssd1306.SSD1306_I2C(128, 64, i2c, addr=i2c.scan()[0])
sensor = dht.DHT11(Pin(14))
btn = Pin(0, Pin.IN, Pin.PULL_UP)
led = Pin(2, Pin.OUT)
led.value(1)
sta = network.WLAN(network.STA_IF)
sta.active(True)

def load_cfg():
    c = {"humi_low": 35, "oled_on": True, "led_on": True}
    try:
        with open(CFG_F) as f:
            c.update(ujson.load(f))
    except Exception:
        pass
    return c

def save_cfg(c):
    with open(CFG_F, "w") as f:
        ujson.dump(c, f)

def load_his():
    res = []
    try:
        with open(HIS_F) as f:
            for l in f:
                p = l.strip().split(",")
                if len(p) == 3:
                    res.append([p[0], int(p[1]), int(p[2])])
    except Exception:
        pass
    return res[-MAX_H:]

def save_his(items):
    with open(HIS_F, "w") as f:
        for r in items[-MAX_H:]:
            f.write("{},{},{}\n".format(r[0], r[1], r[2]))

def oled_pwr(on):
    if on:
        if hasattr(oled, "poweron"):
            oled.poweron()
    else:
        oled.fill(0)
        oled.show()
        if hasattr(oled, "poweroff"):
            oled.poweroff()

def msg(a, b=""):
    if not cfg["oled_on"]:
        return
    oled.fill(0)
    oled.text(a[:16], 0, 20, 1)
    if b:
        oled.text(b[:16], 0, 38, 1)
    oled.show()

def tstr(ok):
    if not ok:
        return "--:--"
    lt = time.localtime(time.time() + 28800)
    return "{:02d}:{:02d}".format(lt[3], lt[4])

def conn_wifi(sec=15):
    if sta.isconnected():
        print("Web Panel: http://" + sta.ifconfig()[0])
        return True
    msg("Connecting WiFi", WIFI_SSID)
    sta.connect(WIFI_SSID, WIFI_PASS)
    t0 = time.ticks_ms()
    while not sta.isconnected():
        if time.ticks_diff(time.ticks_ms(), t0) > sec * 1000:
            return False
        time.sleep_ms(300)
    ip = sta.ifconfig()[0]
    print("Web Panel: http://" + ip)
    msg("Web Panel IP:", ip)
    time.sleep(3)
    return True

def sync_ntp():
    if not sta.isconnected():
        return False
    for h in ("ntp.aliyun.com", "pool.ntp.org"):
        try:
            ntptime.host = h
            ntptime.settime()
            return True
        except Exception:
            pass
    return False

def get_weather():
    if not sta.isconnected():
        return None, None
    s = None
    try:
        gc.collect()
        host = "api.open-meteo.com"
        p = "/v1/forecast?latitude={}&longitude={}&current=temperature_2m,relative_humidity_2m&timezone=Asia%2FShanghai".format(LAT, LON)
        s = socket.socket()
        s.settimeout(6)
        s.connect(socket.getaddrinfo(host, 80)[0][-1])
        s.send(("GET {} HTTP/1.0\r\nHost: {}\r\nConnection: close\r\n\r\n".format(p, host)).encode())
        buf = b""
        while True:
            d = s.recv(256)
            if not d:
                break
            buf += d
        i = buf.find(b"\r\n\r\n")
        if i == -1:
            return None, None
        cur = ujson.loads(buf[i + 4:]).get("current", {})
        return cur.get("temperature_2m"), cur.get("relative_humidity_2m")
    except Exception:
        return None, None
    finally:
        if s:
            s.close()
        gc.collect()

def render():
    if not cfg["oled_on"]:
        return
    oled.fill(0)
    w = "W" if sta.isconnected() else "X"
    if ntp_ok:
        lt = time.localtime(time.time() + 28800)
        top = "{:02d}:{:02d} {:02d}/{:02d} {}".format(lt[3], lt[4], lt[1], lt[2], w)
    else:
        top = "--:-- --/-- " + w
    oled.text(top, 8, 4, 1)
    oled.hline(0, 16, 128, 1)
    oled.text("IN : {:>2}C  {:>2}%".format(in_t, in_h) if in_t is not None else "IN : --C  --%", 6, 21, 1)
    oled.text("OUT:{:>3}C  {:>2}%".format(int(round(out_t)), int(round(out_h))) if out_t is not None else "OUT: --C  --%", 6, 35, 1)
    oled.hline(0, 48, 128, 1)
    tip = "DRY! <{}%".format(cfg["humi_low"]) if (in_h is not None and in_h < cfg["humi_low"]) else (sta.ifconfig()[0] if sta.isconnected() else "Offline")
    oled.text(tip[:16], 4, 53, 1)
    oled.show()

def send_json(c, data):
    b = data if isinstance(data, bytes) else data.encode()
    hdr = "HTTP/1.0 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n".format(len(b))
    c.sendall(hdr.encode())
    c.sendall(b)

def send_html(c):
    try:
        sz = os.stat("index.html")[6]
        f = open("index.html", "rb")
    except OSError:
        send_json(c, '{"err":"no index.html"}')
        return
    try:
        hdr = "HTTP/1.0 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n".format(sz)
        c.sendall(hdr.encode())
        while True:
            b = f.read(256)
            if not b:
                break
            c.sendall(b)
    finally:
        f.close()

def handle_http():
    try:
        c, _ = srv.accept()
    except OSError:
        return
    try:
        c.settimeout(0.5)
        raw = b""
        while b"\r\n\r\n" not in raw and len(raw) < 1024:
            try:
                d = c.recv(256)
                if not d:
                    break
                raw += d
            except OSError:
                break
        if not raw:
            return
        req = raw.decode("utf-8", "ignore")
        path = req.split(" ")[1] if " " in req else "/"
        if path.startswith("/api/status"):
            send_json(c, ujson.dumps({
                "in_t": in_t, "in_h": in_h, "out_t": out_t, "out_h": out_h,
                "humi_low": cfg["humi_low"], "oled_on": cfg["oled_on"],
                "led_on": cfg["led_on"], "time": tstr(ntp_ok), "history": his
            }))
        elif path.startswith("/api/set?"):
            for pair in path.split("?", 1)[1].split("&"):
                if "=" not in pair:
                    continue
                k, v = pair.split("=", 1)
                if k == "humi_low":
                    cfg["humi_low"] = max(10, min(80, int(v)))
                elif k == "oled":
                    cfg["oled_on"] = (v == "1")
                    oled_pwr(cfg["oled_on"])
                    if cfg["oled_on"]:
                        render()
                elif k == "led":
                    cfg["led_on"] = (v == "1")
                    if not cfg["led_on"]:
                        led.value(1)
            save_cfg(cfg)
            send_json(c, '{"ok":true}')
        elif path.startswith("/api/clear"):
            his[:] = []
            save_his(his)
            send_json(c, '{"ok":true}')
        elif path.startswith("/favicon"):
            c.sendall(b"HTTP/1.0 204 No Content\r\nConnection: close\r\n\r\n")
        else:
            send_html(c)
    except Exception as e:
        print("HTTP:", e)
    finally:
        c.close()
        gc.collect()

cfg = load_cfg()
his = load_his()
oled_pwr(cfg["oled_on"])
conn_wifi()
ntp_ok = sync_ntp()
out_t, out_h = get_weather()

srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("0.0.0.0", 80))
srv.listen(5)
srv.settimeout(0)

in_t = in_h = None
last_d = -2000
last_l = -LOG_MS
last_w = last_n = time.ticks_ms()
last_u = 0
blk = False
bp = 1
gc.collect()

while True:
    now = time.ticks_ms()
    handle_http()

    cb = btn.value()
    if bp == 1 and cb == 0:
        time.sleep_ms(30)
        if btn.value() == 0:
            cfg["oled_on"] = not cfg["oled_on"]
            oled_pwr(cfg["oled_on"])
            save_cfg(cfg)
            if cfg["oled_on"]:
                render()
    bp = cb

    if time.ticks_diff(now, last_d) >= 2000:
        last_d = now
        try:
            sensor.measure()
            in_t = sensor.temperature()
            in_h = sensor.humidity()
            if (not his) or time.ticks_diff(now, last_l) >= LOG_MS:
                last_l = now
                his.append([tstr(ntp_ok), in_t, in_h])
                if len(his) > MAX_H:
                    his.pop(0)
                save_his(his)
        except OSError:
            pass

    if time.ticks_diff(now, last_w) >= W_MS:
        last_w = now
        if not sta.isconnected():
            conn_wifi(10)
        t, h = get_weather()
        if t is not None:
            out_t, out_h = t, h

    if time.ticks_diff(now, last_n) >= NTP_MS:
        last_n = now
        if sync_ntp():
            ntp_ok = True

    if time.ticks_diff(now, last_u) >= 1000:
        last_u = now
        if cfg["led_on"] and in_h is not None and in_h < cfg["humi_low"]:
            blk = not blk
            led.value(0 if blk else 1)
        else:
            blk = False
            led.value(1)
        render()

    time.sleep_ms(30)
