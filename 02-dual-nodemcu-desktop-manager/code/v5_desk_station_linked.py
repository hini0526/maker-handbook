import os, gc, time, socket, ujson, network, dht, ssd1306, machine
from machine import Pin, SoftI2C
machine.freq(160000000)  # 解锁 ESP8266 160MHz 满血主频
gc.collect()
import net
gc.collect()
import ui
gc.collect()

# ===== 默认 Wi-Fi（留空则自动开热点 ESP-Desk-Setup 配网）=====
DEF_SSID = "你的2.4G_WiFi名"
DEF_PASS = "你的WiFi密码"
LAT, LON = 39.9042, 116.4074

# ===== Node2 联动配置 =====
NODE2_IP = "192.168.x.x"  # 填 02 号板子实际局域网 IP
FAN_MID_T = 26   # >=26°C 开 50%（想测试可直接改低，比如 20）
FAN_HIGH_T = 28  # >=28°C 开满速
last_fan = -1
last_dry_beep = -3600000

def call_node2(qs):
    if (not sta.isconnected()) or (not NODE2_IP) or NODE2_IP == "192.168.x.x":
        return
    s = None
    try:
        s = socket.socket()
        s.settimeout(0.5)
        s.connect((NODE2_IP, 80))
        s.sendall(("GET /api/set?{} HTTP/1.0\r\nHost: {}\r\n\r\n".format(qs, NODE2_IP)).encode())
        s.recv(64)
    except Exception:
        pass
    finally:
        if s:
            s.close()
        gc.collect()

i2c = SoftI2C(scl=Pin(5), sda=Pin(4), freq=400000)
oled = ssd1306.SSD1306_I2C(128, 64, i2c, addr=i2c.scan()[0])
sensor = dht.DHT11(Pin(14))
btn = Pin(0, Pin.IN, Pin.PULL_UP)
led = Pin(2, Pin.OUT)
led.value(1)
sta = network.WLAN(network.STA_IF)
sta.active(True)

def load_cfg():
    c = {"humi_low": 35, "oled_on": True, "led_on": True, "night": True, "page": 0, "hook": ""}
    try:
        with open("config.json") as f:
            c.update(ujson.load(f))
    except Exception:
        pass
    return c

def save_cfg():
    with open("config.json", "w") as f:
        ujson.dump(cfg, f)

def load_his():
    res = []
    try:
        with open("history.csv") as f:
            for l in f:
                p = l.strip().split(",")
                if len(p) == 3:
                    res.append([p[0], int(p[1]), int(p[2])])
    except Exception:
        pass
    return res[-48:]

def save_his():
    with open("history.csv", "w") as f:
        for r in his[-48:]:
            f.write("{},{},{}\n".format(r[0], r[1], r[2]))

def lt_now():
    return time.localtime(time.time() + 28800) if ntp_ok else None

def tstr():
    lt = lt_now()
    return "{:02d}:{:02d}".format(lt[3], lt[4]) if lt else "--:--"

def is_night_off():
    if not cfg["night"] or not ntp_ok:
        return False
    h = lt_now()[3]
    return h >= 23 or h < 7

def draw():
    global dirty
    dirty = False
    if cur_pwr:
        st["tstr"] = tstr()
        ui.render(oled, st, cfg, sta.ifconfig()[0] if sta.isconnected() else "Offline")

def send_json(c, d):
    b = d if isinstance(d, bytes) else d.encode()
    c.sendall(("HTTP/1.0 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n".format(len(b))).encode())
    c.sendall(b)

def send_html(c):
    try:
        sz = os.stat("index.html")[6]
        f = open("index.html", "rb")
    except OSError:
        send_json(c, '{"err":"no index.html"}')
        return
    try:
        c.sendall(("HTTP/1.0 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n".format(sz)).encode())
        while True:
            b = f.read(256)
            if not b:
                break
            c.sendall(b)
    finally:
        f.close()

def handle_http():
    global pomo_r, night_wake, cur_pwr, dirty
    try:
        c, _ = srv.accept()
    except OSError:
        return False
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
            return True
        path = raw.decode("utf-8", "ignore").split(" ")[1]
        if path.startswith("/api/status"):
            send_json(c, ujson.dumps({
                "in_t": st["in_t"], "in_h": st["in_h"], "out_t": st["out_t"], "out_h": st["out_h"],
                "btc_p": st["btc_p"], "btc_c": st["btc_c"], "eth_p": st["eth_p"], "eth_c": st["eth_c"],
                "pomo_s": st["pomo_s"], "pomo_r": pomo_r, "page": cfg["page"],
                "humi_low": cfg["humi_low"], "oled_on": cfg["oled_on"], "led_on": cfg["led_on"],
                "night": cfg["night"], "hook": cfg["hook"], "time": tstr(), "ram": gc.mem_free(),
                "up": time.ticks_diff(time.ticks_ms(), boot_ms) // 1000, "history": his
            }))
        elif path.startswith("/api/set?"):
            for kv in path.split("?", 1)[1].split("&"):
                if "=" not in kv:
                    continue
                k, v = kv.split("=", 1)
                if k == "humi_low":
                    cfg["humi_low"] = max(10, min(80, int(v)))
                elif k == "page":
                    cfg["page"] = int(v) % 4
                elif k == "oled":
                    cfg["oled_on"] = (v == "1")
                    night_wake = cur_pwr = cfg["oled_on"]
                    ui.oled_pwr(oled, cur_pwr)
                elif k == "led":
                    cfg["led_on"] = (v == "1")
                    if not cfg["led_on"]:
                        led.value(1)
                elif k == "night":
                    cfg["night"] = (v == "1")
                    night_wake = False
                elif k == "hook":
                    cfg["hook"] = net.unq(v).strip()
            save_cfg()
            dirty = True
            send_json(c, '{"ok":true}')
        elif path.startswith("/api/pomo?"):
            if "rst" in path:
                pomo_r, st["pomo_s"] = False, 1500
            else:
                pomo_r = not pomo_r
            dirty = True
            send_json(c, '{"ok":true}')
        elif path.startswith("/api/push_test"):
            tag = "Test_{}C_{}pct".format(st["in_t"], st["in_h"]) if st["in_t"] is not None else "Test_OK"
            net.fire_hook(cfg["hook"], tag)
            send_json(c, '{"ok":true}')
        elif path.startswith("/api/clear"):
            his[:] = []
            save_his()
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
    return True

boot_ms = time.ticks_ms()
print("CPU:", machine.freq() // 1000000, "MHz")
cfg = load_cfg()
his = load_his()
net.connect_or_setup(sta, oled, DEF_SSID, DEF_PASS)
ntp_ok = net.sync_ntp()
ot, oh = net.get_weather(LAT, LON)
bp, bc, ep, ec = net.get_crypto()
st = {"in_t": None, "in_h": None, "out_t": ot, "out_h": oh, "btc_p": bp, "btc_c": bc, "eth_p": ep, "eth_c": ec, "pomo_s": 1500, "tstr": "--:--", "sec": 0}

srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("0.0.0.0", 80))
srv.listen(5)
srv.settimeout(0)

pomo_r, pomo_alarm = False, 0
night_wake, cur_pwr, dirty = False, cfg["oled_on"], True
ui.oled_pwr(oled, cur_pwr)
last_d, last_l = -2000, -600000
last_w = last_c = last_n = last_rc = boot_ms
last_push, last_u = -3600000, 0
last_tm = ""
blk, btn_ms = False, 0
gc.collect()

while True:
    now = time.ticks_ms()
    for _ in range(3):
        if not handle_http():
            break

    if btn.value() == 0:
        if btn_ms == 0:
            btn_ms = now
    elif btn_ms:
        dur = time.ticks_diff(now, btn_ms)
        btn_ms = 0
        if dur >= 1200:
            if cfg["page"] == 2:
                pomo_r = not pomo_r
            else:
                cfg["oled_on"] = not cfg["oled_on"]
                night_wake = cur_pwr = cfg["oled_on"]
                ui.oled_pwr(oled, cur_pwr)
                save_cfg()
        elif dur >= 40:
            cfg["page"] = (cfg["page"] + 1) % 4
            save_cfg()
        dirty = True

    if time.ticks_diff(now, last_d) >= 2000:
        last_d = now
        try:
            sensor.measure()
            nt, nh = sensor.temperature(), sensor.humidity()
            if nt != st["in_t"] or nh != st["in_h"]:
                st["in_t"], st["in_h"] = nt, nh
                dirty = True
            if (not his) or time.ticks_diff(now, last_l) >= 600000:
                last_l = now
                his.append([tstr(), nt, nh])
                if len(his) > 48:
                    his.pop(0)
                save_his()
            if cfg["hook"] and nh < cfg["humi_low"] and time.ticks_diff(now, last_push) >= 3600000:
                last_push = now
                net.fire_hook(cfg["hook"], "Temp_{}C_Humi_{}pct".format(nt, nh))
            target = 100 if nt >= FAN_HIGH_T else (50 if nt >= FAN_MID_T else (0 if nt <= FAN_MID_T - 1 else last_fan))
            if target != last_fan and target != -1:
                last_fan = target
                call_node2("fan={}{}".format(target, "&beep=1" if target == 100 else ""))
            if nh < cfg["humi_low"] and time.ticks_diff(now, last_dry_beep) >= 3600000:
                last_dry_beep = now
                call_node2("beep=1")
        except OSError:
            pass

    if time.ticks_diff(now, last_rc) >= 30000:
        last_rc = now
        net.ensure_wifi(sta, DEF_SSID, DEF_PASS)

    if sta.isconnected() and time.ticks_diff(now, last_c) >= 120000:
        last_c = now
        bp, bc, ep, ec = net.get_crypto()
        if bp:
            st["btc_p"], st["btc_c"], st["eth_p"], st["eth_c"] = bp, bc, ep, ec
            dirty = True

    if sta.isconnected() and time.ticks_diff(now, last_w) >= 600000:
        last_w = now
        ot, oh = net.get_weather(LAT, LON)
        if ot is not None:
            st["out_t"], st["out_h"] = ot, oh
            dirty = True

    if sta.isconnected() and time.ticks_diff(now, last_n) >= 21600000:
        last_n = now
        if net.sync_ntp():
            ntp_ok = True

    if time.ticks_diff(now, last_u) >= 1000:
        last_u = now
        st["sec"] += 1
        want = cfg["oled_on"] and (not is_night_off() or night_wake)
        if want != cur_pwr:
            cur_pwr = want
            ui.oled_pwr(oled, cur_pwr)
            dirty = True
        if pomo_r and st["pomo_s"] > 0:
            st["pomo_s"] -= 1
            dirty = True
            if st["pomo_s"] == 0:
                pomo_r, pomo_alarm = False, 10
                call_node2("beep=1")
        if pomo_alarm > 0:
            pomo_alarm -= 1
            led.value(pomo_alarm % 2)
        elif cur_pwr and cfg["led_on"] and st["in_h"] is not None and st["in_h"] < cfg["humi_low"]:
            blk = not blk
            led.value(0 if blk else 1)
        else:
            led.value(1)
        tm = tstr()
        if tm != last_tm:
            last_tm = tm
            dirty = True
        if cfg["page"] == 0 and (st["sec"] % 2 == 0):
            dirty = True
        if dirty:
            draw()

    time.sleep_ms(20)
