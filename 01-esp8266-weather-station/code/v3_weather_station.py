import gc
import time
import socket
import ujson
import network
import ntptime
from machine import Pin, SoftI2C
import dht
import ssd1306

# ===== 只需要改这 4 行 =====
WIFI_SSID = "你的2.4G_WiFi名"
WIFI_PASS = "你的WiFi密码"
LAT = 39.9042    # 纬度（默认北京）
LON = 116.4074   # 经度（默认北京）

# ===== 可选参数 =====
HUMI_LOW = 35                 # 室内低湿度提醒阈值（%）
WEATHER_INTERVAL_MS = 600000  # 室外天气每 10 分钟刷新一次
NTP_INTERVAL_MS = 21600000    # 每 6 小时自动校时一次

# ===== 硬件初始化 =====
i2c = SoftI2C(scl=Pin(5), sda=Pin(4), freq=400000)
devices = i2c.scan()
if not devices:
    raise RuntimeError("未检测到 OLED，请检查 SCL/SDA 接线")
oled = ssd1306.SSD1306_I2C(128, 64, i2c, addr=devices[0])

sensor = dht.DHT11(Pin(14))        # D5 = GPIO14
btn = Pin(0, Pin.IN, Pin.PULL_UP)  # 板载 FLASH 按键
led = Pin(2, Pin.OUT)              # 板载蓝灯（0 亮 1 灭）
led.value(1)

sta = network.WLAN(network.STA_IF)
sta.active(True)


def show_msg(line1, line2=""):
    oled.fill(0)
    oled.text(line1, 0, 20, 1)
    if line2:
        oled.text(line2, 0, 38, 1)
    oled.show()


def connect_wifi(timeout_s=15):
    if sta.isconnected():
        return True
    show_msg("Connecting WiFi", WIFI_SSID[:16])
    sta.connect(WIFI_SSID, WIFI_PASS)
    start = time.ticks_ms()
    while not sta.isconnected():
        if time.ticks_diff(time.ticks_ms(), start) > timeout_s * 1000:
            return False
        time.sleep_ms(300)
    print("WiFi OK, IP:", sta.ifconfig()[0])
    return True


def sync_ntp():
    if not sta.isconnected():
        return False
    for host in ("ntp.aliyun.com", "pool.ntp.org"):
        try:
            ntptime.host = host
            ntptime.settime()
            print("NTP synced:", host)
            return True
        except Exception as e:
            print("NTP fail:", host, e)
    return False


def fetch_outdoor_weather():
    if not sta.isconnected():
        return None, None
    host = "api.open-meteo.com"
    path = (
        "/v1/forecast?latitude={}&longitude={}"
        "&current=temperature_2m,relative_humidity_2m"
        "&timezone=Asia%2FShanghai"
    ).format(LAT, LON)

    s = None
    try:
        gc.collect()
        addr = socket.getaddrinfo(host, 80)[0][-1]
        s = socket.socket()
        s.settimeout(8)
        s.connect(addr)
        req = "GET {} HTTP/1.0\r\nHost: {}\r\nConnection: close\r\n\r\n".format(path, host)
        s.send(req.encode())

        chunks = []
        while True:
            data = s.recv(512)
            if not data:
                break
            chunks.append(data)
        raw = b"".join(chunks)
        sep = raw.find(b"\r\n\r\n")
        if sep == -1:
            return None, None
        body = raw[sep + 4:]
        info = ujson.loads(body)
        cur = info.get("current", {})
        t = cur.get("temperature_2m")
        h = cur.get("relative_humidity_2m")
        print("Outdoor:", t, "C,", h, "%")
        return t, h
    except Exception as e:
        print("Weather error:", e)
        return None, None
    finally:
        if s:
            s.close()
        gc.collect()


def get_advice(in_t, in_h, out_t, out_h):
    if in_h is None:
        return "Reading DHT11..."
    is_dry = in_h < HUMI_LOW
    if out_t is None or out_h is None:
        return "DRY! Humidifier" if is_dry else "Outdoor Offline"

    if out_t < 5:
        return "DRY! Humidifier" if is_dry else "Cold! Keep Shut"
    if out_t > 33:
        return "DRY! Humidifier" if is_dry else "Hot! Keep Shut"
    if 10 <= out_t <= 28:
        if is_dry and out_h >= in_h + 8:
            return "Open Window! +H"
        if 35 <= out_h <= 70:
            return "Good to Air Out"
        return "Short Air Out"
    return "DRY! Humidifier" if is_dry else "Short Air Out"


def render(in_t, in_h, out_t, out_h, ntp_ok):
    oled.fill(0)

    wifi_flag = "W" if sta.isconnected() else "X"
    if ntp_ok:
        lt = time.localtime(time.time() + 8 * 3600)
        top = "{:02d}:{:02d} {:02d}/{:02d} {}".format(lt[3], lt[4], lt[1], lt[2], wifi_flag)
    else:
        top = "--:-- --/-- {}".format(wifi_flag)
    oled.text(top, 8, 4, 1)
    oled.hline(0, 16, 128, 1)

    if in_t is not None and in_h is not None:
        oled.text("IN : {:>2}C  {:>2}%".format(in_t, in_h), 6, 21, 1)
    else:
        oled.text("IN : --C  --%", 6, 21, 1)

    if out_t is not None and out_h is not None:
        ot = int(round(out_t))
        oh = int(round(out_h))
        oled.text("OUT:{:>3}C  {:>2}%".format(ot, oh), 6, 35, 1)
    else:
        oled.text("OUT: --C  --%", 6, 35, 1)

    oled.hline(0, 48, 128, 1)
    tip = get_advice(in_t, in_h, out_t, out_h)
    oled.text(tip[:16], 4, 53, 1)
    oled.show()


connect_wifi()
ntp_ok = sync_ntp()
out_t, out_h = fetch_outdoor_weather()

in_t = in_h = None
last_dht = -2000
last_weather = time.ticks_ms()
last_ntp = time.ticks_ms()
last_ui = 0
blink = False
btn_prev = 1

while True:
    now = time.ticks_ms()

    cur_btn = btn.value()
    if btn_prev == 1 and cur_btn == 0:
        time.sleep_ms(30)
        if btn.value() == 0:
            show_msg("Refreshing...", "Outdoor Weather")
            if not sta.isconnected():
                connect_wifi(10)
            if not ntp_ok:
                ntp_ok = sync_ntp()
            t, h = fetch_outdoor_weather()
            if t is not None:
                out_t, out_h = t, h
            last_weather = time.ticks_ms()
    btn_prev = cur_btn

    if time.ticks_diff(now, last_dht) >= 2000:
        last_dht = now
        try:
            sensor.measure()
            in_t = sensor.temperature()
            in_h = sensor.humidity()
        except OSError as e:
            print("DHT11 error:", e)

    if time.ticks_diff(now, last_weather) >= WEATHER_INTERVAL_MS:
        last_weather = now
        if not sta.isconnected():
            connect_wifi(10)
        t, h = fetch_outdoor_weather()
        if t is not None:
            out_t, out_h = t, h

    if time.ticks_diff(now, last_ntp) >= NTP_INTERVAL_MS:
        last_ntp = now
        if sync_ntp():
            ntp_ok = True

    if time.ticks_diff(now, last_ui) >= 1000:
        last_ui = now
        if in_h is not None and in_h < HUMI_LOW:
            blink = not blink
            led.value(0 if blink else 1)
        else:
            blink = False
            led.value(1)
        render(in_t, in_h, out_t, out_h, ntp_ok)

    time.sleep_ms(50)
