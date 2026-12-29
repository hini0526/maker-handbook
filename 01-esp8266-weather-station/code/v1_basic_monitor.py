import time
from machine import Pin, SoftI2C
import dht
import ssd1306

# 1. 初始化 OLED（D1=GPIO5 -> SCL, D2=GPIO4 -> SDA）
i2c = SoftI2C(scl=Pin(5), sda=Pin(4), freq=400000)
devices = i2c.scan()
print("I2C devices:", [hex(d) for d in devices])

if not devices:
    raise RuntimeError("未检测到 OLED，请检查 SCL/SDA 接线")

oled = ssd1306.SSD1306_I2C(128, 64, i2c, addr=devices[0])

# 2. 初始化 DHT11（D5=GPIO14）
sensor = dht.DHT11(Pin(14))

while True:
    try:
        sensor.measure()
        temp = sensor.temperature()
        humi = sensor.humidity()
        print("Temp: {} C, Humi: {} %".format(temp, humi))

        oled.fill(0)
        oled.text("Indoor Monitor", 8, 4)
        oled.hline(0, 16, 128, 1)
        oled.text("Temp: {} C".format(temp), 12, 28)
        oled.text("Humi: {} %".format(humi), 12, 46)
        oled.show()
    except OSError as e:
        print("DHT11 read error:", e)
        oled.fill(0)
        oled.text("DHT11 Error!", 16, 26)
        oled.show()

    # DHT11 采样间隔不能短于 2 秒
    time.sleep(2)
