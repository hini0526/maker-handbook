import network, socket, time, ujson, machine

HTML = b"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ESP8266 WiFi Setup</title><body style="font-family:sans-serif;background:#0f172a;color:#fff;padding:24px">
<h3>ESP8266 Wi-Fi 配网</h3><form action="/save">
<p>2.4G Wi-Fi 名称:<br><input name="s" style="width:100%;padding:8px"></p>
<p>Wi-Fi 密码:<br><input name="p" type="password" style="width:100%;padding:8px"></p>
<button style="padding:10px 20px;background:#3b82f6;color:#fff;border:0;border-radius:8px">保存并重启</button>
</form></body>"""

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

def start_portal(oled):
    ap = network.WLAN(network.AP_IF)
    ap.active(True)
    ap.config(essid="ESP-Desk-Setup")
    oled.fill(0)
    oled.text("AP Setup Mode", 8, 8, 1)
    oled.text("WiFi:ESP-Desk-", 0, 26, 1)
    oled.text("     Setup", 0, 36, 1)
    oled.text("IP:192.168.4.1", 0, 52, 1)
    oled.show()
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", 80))
    s.listen(3)
    while True:
        c, _ = s.accept()
        try:
            c.settimeout(1)
            raw = c.recv(512).decode("utf-8", "ignore")
            path = raw.split(" ")[1] if " " in raw else "/"
            if path.startswith("/save?"):
                q = {}
                for kv in path.split("?", 1)[1].split("&"):
                    if "=" in kv:
                        k, v = kv.split("=", 1)
                        q[k] = unq(v)
                with open("wifi.json", "w") as f:
                    ujson.dump({"ssid": q.get("s", ""), "pass": q.get("p", "")}, f)
                c.sendall(b"HTTP/1.0 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nSaved! Rebooting...")
                c.close()
                time.sleep(1)
                machine.reset()
            else:
                c.sendall(b"HTTP/1.0 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n\r\n" + HTML)
        except Exception:
            pass
        finally:
            c.close()
