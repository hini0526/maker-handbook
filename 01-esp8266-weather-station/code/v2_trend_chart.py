import time
import framebuf
from machine import Pin, SoftI2C
import dht
import ssd1306

# ===== 可调参数 =====
HUMI_LOW = 35             # 低湿度提醒阈值（%）
HIST_INTERVAL_MS = 10000  # 折线图记录间隔（毫秒）：10000=10秒，改60000=1分钟
MAX_POINTS = 100          # 最多保留 100 个历史点

# ===== 硬件初始化 =====
i2c = SoftI2C(scl=Pin(5), sda=Pin(4), freq=400000)
devices = i2c.scan()
if not devices:
    raise RuntimeError("未检测到 OLED，请检查 SCL/SDA 接线")
oled = ssd1306.SSD1306_I2C(128, 64, i2c, addr=devices[0])

sensor = dht.DHT11(Pin(14))         # D5 = GPIO14
btn = Pin(0, Pin.IN, Pin.PULL_UP)   # 板载 FLASH 按键（按下为 0）
led = Pin(2, Pin.OUT)               # 板载蓝灯（0 亮 1 灭）
led.value(1)

# ===== 状态变量 =====
page = 0  # 0: 大字实时, 1: 湿度折线图, 2: 极值统计
temp = None
humi = None
t_min = t_max = None
h_min = h_max = None
samples = 0
history = []

blink = False
last_read = -2000
last_hist = -HIST_INTERVAL_MS
last_blink = 0
btn_down_ms = None
need_redraw = True


def draw_big_text(text, x, y, scale=2):
    w = len(text) * 8
    fb = framebuf.FrameBuffer(bytearray(w), w, 8, framebuf.MONO_HLSB)
    fb.fill(0)
    fb.text(text, 0, 0, 1)
    for py in range(8):
        for px in range(w):
            if fb.pixel(px, py):
                oled.fill_rect(x + px * scale, y + py * scale, scale, scale, 1)


def draw_page_now(is_dry):
    if is_dry:
        if blink:
            oled.fill_rect(0, 0, 128, 16, 1)
            oled.text("! TOO DRY !", 20, 4, 0)
        else:
            oled.text("! TOO DRY !", 20, 4, 1)
    else:
        oled.text("NOW  1/3", 32, 4, 1)
        oled.hline(0, 16, 128, 1)

    oled.text("T", 6, 25, 1)
    draw_big_text("{}C".format(temp), 22, 20, 2)
    oled.text("H", 6, 47, 1)
    draw_big_text("{}%".format(humi), 22, 42, 2)
    oled.text("DRY" if is_dry else "OK", 98, 35, 1)


def draw_page_chart():
    oled.text("Trend {}% 2/3".format(humi), 8, 4, 1)
    oled.hline(0, 16, 128, 1)

    x0, y0, cw, ch = 24, 20, 102, 40
    oled.rect(x0, y0, cw, ch, 1)

    if len(history) < 2:
        oled.text("Collecting...", 28, 36, 1)
        return

    ymin = max(0, min(history) - 3)
    ymax = min(100, max(history) + 3)
    if ymax - ymin < 10:
        mid = (ymax + ymin) // 2
        ymin = max(0, mid - 5)
        ymax = min(100, ymin + 10)

    oled.text("{:>2}".format(ymax), 2, y0, 1)
    oled.text("{:>2}".format(ymin), 2, y0 + ch - 8, 1)

    if ymin <= HUMI_LOW <= ymax:
        ly = y0 + ch - 2 - int((HUMI_LOW - ymin) * (ch - 4) / (ymax - ymin))
        for dx in range(x0 + 2, x0 + cw - 2, 4):
            oled.pixel(dx, ly, 1)

    n = len(history)
    prev_x = prev_y = None
    for i, val in enumerate(history):
        px = x0 + 2 + int(i * (cw - 4) / (n - 1))
        py = y0 + ch - 2 - int((val - ymin) * (ch - 4) / (ymax - ymin))
        if prev_x is not None:
            oled.line(prev_x, prev_y, px, py, 1)
        prev_x, prev_y = px, py


def draw_page_stats():
    oled.text("Min/Max  3/3", 16, 4, 1)
    oled.hline(0, 16, 128, 1)
    oled.text("T: {} - {} C".format(t_min, t_max), 8, 22, 1)
    oled.text("H: {} - {} %".format(h_min, h_max), 8, 36, 1)
    oled.text("Cnt:{} Hold:Rst".format(samples), 4, 52, 1)


def render():
    oled.fill(0)
    if temp is None or humi is None:
        oled.text("Reading DHT11...", 0, 26, 1)
        oled.show()
        return

    is_dry = humi < HUMI_LOW
    if page == 0:
        draw_page_now(is_dry)
    elif page == 1:
        draw_page_chart()
    else:
        draw_page_stats()
    oled.show()


while True:
    now = time.ticks_ms()

    if btn.value() == 0:
        if btn_down_ms is None:
            btn_down_ms = now
    else:
        if btn_down_ms is not None:
            held = time.ticks_diff(now, btn_down_ms)
            btn_down_ms = None
            if held >= 1200:
                t_min = t_max = temp
                h_min = h_max = humi
                samples = 1 if humi is not None else 0
                history = [humi] if humi is not None else []
                oled.fill(0)
                oled.text("Stats Reset!", 16, 26, 1)
                oled.show()
                time.sleep_ms(500)
                need_redraw = True
            elif held >= 40:
                page = (page + 1) % 3
                need_redraw = True

    if time.ticks_diff(now, last_read) >= 2000:
        last_read = now
        try:
            sensor.measure()
            temp = sensor.temperature()
            humi = sensor.humidity()
            samples += 1
            if t_min is None or temp < t_min:
                t_min = temp
            if t_max is None or temp > t_max:
                t_max = temp
            if h_min is None or humi < h_min:
                h_min = humi
            if h_max is None or humi > h_max:
                h_max = humi

            if time.ticks_diff(now, last_hist) >= HIST_INTERVAL_MS:
                last_hist = now
                history.append(humi)
                if len(history) > MAX_POINTS:
                    history.pop(0)
            need_redraw = True
        except OSError as e:
            print("DHT11 error:", e)

    if time.ticks_diff(now, last_blink) >= 1000:
        last_blink = now
        is_dry = (humi is not None) and (humi < HUMI_LOW)
        if is_dry:
            blink = not blink
            led.value(0 if blink else 1)
        else:
            blink = False
            led.value(1)
        need_redraw = True

    if need_redraw:
        render()
        need_redraw = False

    time.sleep_ms(50)
