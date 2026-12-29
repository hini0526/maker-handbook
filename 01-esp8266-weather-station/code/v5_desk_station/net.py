import gc, time, socket, ujson, ntptime

def unq(s):
    s = s.replace("+", " ")
    out = bytearray()
    i = 0
    while i < len(s):
        if s[i] == "%" and i + 2 < len(s):
            try:
                out.append(int(s[i+1:i+3], 16))
                i += 3
                continue
            except Exception:
                pass
        out.extend(s[i].encode())
        i += 1
    return out.decode("utf-8", "ignore")

def http_get(host, path, timeout=3):
    s = None
    try:
        gc.collect()
        s = socket.socket()
        s.settimeout(timeout)
        s.connect(socket.getaddrinfo(host, 80)[0][-1])
        s.send(("GET {} HTTP/1.0\r\nHost: {}\r\nConnection: close\r\n\r\n".format(path, host)).encode())
        buf = b""
        while len(buf) < 4096:
            d = s.recv(256)
            if not d:
                break
            buf += d
        i = buf.find(b"\r\n\r\n")
        return buf[i + 4:] if i != -1 else None
    except Exception:
        return None
    finally:
        if s:
            s.close()
        gc.collect()

def get_wifi_cred(def_ssid, def_pass):
    try:
        with open("wifi.json") as f:
            w = ujson.load(f)
            if w.get("ssid"):
                return w["ssid"], w.get("pass", "")
    except Exception:
        pass
    return def_ssid, def_pass

def connect_or_setup(sta, oled, def_ssid, def_pass):
    if sta.isconnected():
        print("Web Panel: http://" + sta.ifconfig()[0])
        return
    ssid, pwd = get_wifi_cred(def_ssid, def_pass)
    if ssid and not ssid.startswith("你的"):
        oled.fill(0)
        oled.text("Connecting WiFi", 0, 20, 1)
        oled.text(ssid[:16], 0, 38, 1)
        oled.show()
        sta.connect(ssid, pwd)
        t0 = time.ticks_ms()
        while not sta.isconnected():
            if time.ticks_diff(time.ticks_ms(), t0) > 15000:
                break
            time.sleep_ms(300)
    if sta.isconnected():
        ip = sta.ifconfig()[0]
        print("Web Panel: http://" + ip)
        oled.fill(0)
        oled.text("Desk Station IP:", 0, 18, 1)
        oled.text(ip, 0, 38, 1)
        oled.show()
        time.sleep(3)
    else:
        import setup
        setup.start_portal(oled)

def ensure_wifi(sta, def_ssid, def_pass):
    if sta.isconnected():
        return True
    ssid, pwd = get_wifi_cred(def_ssid, def_pass)
    if ssid and not ssid.startswith("你的"):
        try:
            sta.connect(ssid, pwd)
        except Exception:
            pass
    return False

def sync_ntp():
    for h in ("ntp.aliyun.com", "pool.ntp.org"):
        try:
            ntptime.host = h
            ntptime.settime()
            return True
        except Exception:
            pass
    return False

def get_weather(lat, lon):
    b = http_get("api.open-meteo.com", "/v1/forecast?latitude={}&longitude={}&current=temperature_2m,relative_humidity_2m&timezone=Asia%2FShanghai".format(lat, lon), 4)
    if not b:
        return None, None
    try:
        c = ujson.loads(b).get("current", {})
        return c.get("temperature_2m"), c.get("relative_humidity_2m")
    except Exception:
        return None, None

def get_crypto():
    b = http_get("data-api.binance.vision", '/api/v3/ticker/24hr?symbols=%5B%22BTCUSDT%22,%22ETHUSDT%22%5D', 3)
    if b:
        try:
            r = {}
            for x in ujson.loads(b):
                r[x["symbol"]] = (int(float(x["lastPrice"])), round(float(x["priceChangePercent"]), 1))
            if "BTCUSDT" in r and "ETHUSDT" in r:
                return r["BTCUSDT"][0], r["BTCUSDT"][1], r["ETHUSDT"][0], r["ETHUSDT"][1]
        except Exception:
            pass
    b1 = http_get("www.okx.com", "/api/v5/market/ticker?instId=BTC-USDT", 3)
    b2 = http_get("www.okx.com", "/api/v5/market/ticker?instId=ETH-USDT", 3)
    try:
        d1, d2 = ujson.loads(b1)["data"][0], ujson.loads(b2)["data"][0]
        bp, bo = float(d1["last"]), float(d1["open24h"])
        ep, eo = float(d2["last"]), float(d2["open24h"])
        return int(bp), round((bp - bo) / bo * 100, 1), int(ep), round((ep - eo) / eo * 100, 1)
    except Exception:
        return None, None, None, None

def fire_hook(u, txt):
    if not u.startswith("http://"):
        return
    r = u[7:].rstrip("/")
    i = r.find("/")
    h, p = (r[:i], r[i:]) if i != -1 else (r, "")
    http_get(h, p + "/" + txt, 3)
