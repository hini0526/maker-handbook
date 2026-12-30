# NodeMCU ESP8266 引脚速查

本卡对应仓库项目 01、项目 02 使用的 **NodeMCU（ESP8266MOD，CP2102 USB 转串口）**。板上丝印是 `D0`–`D8`，MicroPython 里要用 **GPIO 编号**。项目 01 与项目 02 的 02 号板会复用部分丝印，接线时按各自项目文档区分。

## 丝印与 GPIO 对照

| 丝印 | GPIO | 本手册常用用途 | 备注 |
| --- | --- | --- | --- |
| D0 | GPIO16 | 项目 02 的 TB6612 `AIN2` | 可做普通 IO；深度睡眠唤醒脚，不适合当中断键 |
| D1 | GPIO5 | 项目 01：**I2C SCL**；项目 02：风扇 `PWMA` | 项目 01 推荐接 OLED `SCL` |
| D2 | GPIO4 | 项目 01：**I2C SDA**；项目 02：TB6612 `AIN1` | 项目 01 推荐接 OLED `SDA` |
| D3 | GPIO0 | 板载 **FLASH** 键 | 按下为低电平；上电时必须为高 |
| D4 | GPIO2 | 板载蓝色 LED | **低电平点亮**；上电时必须为高 |
| D5 | GPIO14 | 项目 01：DHT11 DATA；项目 02：可选舵机 `SIG` | 项目 01 默认数据脚 |
| D6 | GPIO12 | 项目 02：反射红外 `DO` | 普通 IO |
| D7 | GPIO13 | 项目 02：有源蜂鸣器 `I/O` | 普通 IO |
| D8 | GPIO15 | 普通 IO | 上电时必须为低，板上已下拉 |
| RX | GPIO3 | 串口接收 | 调试占用，尽量不要接外设 |
| TX | GPIO1 | 串口发送 | 调试占用，尽量不要接外设 |
| A0 | ADC0 | 模拟输入 | 量程约 0–1.0 V（部分 NodeMCU 板载分压后可到 3.3 V，以实物为准） |
| 3V3 | — | 3.3 V 供电 | 外设与上拉统一接这里 |
| GND | — | 地 | 与外设共地 |
| VIN / 5V | — | USB 5 V | 只给需要 5 V 的模块供电，**不要**接到 ESP8266 GPIO |

`CLK` / `SD0` / `CMD` / `SD1` / `SD2` / `SD3` 接到板载 Flash，不要外接。

MicroPython 示例：丝印 `D5` 写成 `Pin(14)`，不要写成 `Pin(5)`。

```python
from machine import Pin
btn = Pin(0, Pin.IN, Pin.PULL_UP)   # D3 / FLASH
led = Pin(2, Pin.OUT)              # D4 / 板载蓝灯，0 亮 1 灭
led.value(1)
```

## 上电启动防坑

ESP8266 上电或按 RST 时，会采样几根启动脚。电平不对时，程序不跑，或进入下载模式。

| 引脚 | 上电要求 | 板上现状 | 接错时的现象 |
| --- | --- | --- | --- |
| GPIO0 / D3 | 必须为 **高** | FLASH 键按下会拉低 | 上电或复位时按住 FLASH，芯片进入下载模式，用户程序不运行 |
| GPIO2 / D4 | 必须为 **高** | 板载蓝灯低电平点亮；灯灭时该脚为高 | 外接电路把 GPIO2 拉低，可能无法正常启动 |
| GPIO15 / D8 | 必须为 **低** | NodeMCU 已下拉 | 外接电路把 GPIO15 拉高，可能无法正常启动 |

补充：

- 开机或按 RST 时不要按住 **FLASH**。需要下载固件时，才按住 FLASH 再上电或按 RST。
- 板载蓝灯：`led.value(0)` 点亮，`led.value(1)` 熄灭。
- GPIO0、GPIO2 可以在启动完成后再当普通 IO 或按键使用。项目 01 就是在启动后把 FLASH 键当作翻页键。

## 推荐 I2C 引脚

| 信号 | 丝印 | GPIO | 接到 |
| --- | --- | --- | --- |
| SCL | D1 | GPIO5 | OLED `SCL` |
| SDA | D2 | GPIO4 | OLED `SDA` |

```python
from machine import Pin, SoftI2C
i2c = SoftI2C(scl=Pin(5), sda=Pin(4), freq=400000)
print(i2c.scan())  # OLED 常见地址 0x3C，即 60
```

ESP8266 没有独立的硬件 I2C 控制器给用户随意映射，本手册统一用 `SoftI2C`。详见 [OLED 速查卡](../components/oled-ssd1306.md)。

## 3.3V 逻辑电平

ESP8266 GPIO 为 **3.3V**。DHT11 上拉、OLED 供电、杜邦线信号都接到 `3V3`。

- 不要把 5V 模块的信号脚直接接到 GPIO。
- NodeMCU 的 `VIN` / `5V` 来自 USB，只适合给明确需要 5V 的模块供电。
- 共地：外设 `GND` 必须接到板子 `GND`。
- 项目 02 的风扇和可选舵机启动电流较大。电机 5V 请改由外部电源提供，并与 NodeMCU 共地；TB6612FNG 的 `STBY` 必须接到 `3V3`。详见 [项目 02 文档](../../02-dual-nodemcu-desktop-manager/README.md)。

## 内存与主频

ESP8266 跑 MicroPython 时，可用 RAM 大约只有 **30 KB**。网页和大段字符串不要写进 `.py`；单文件过大时，编译阶段就可能报 `MemoryError`。详见 [通用排错指南](../troubleshooting.md)。

默认主频多为 80 MHz。需要更高刷新和联网余量时，在程序开头执行：

```python
import machine
machine.freq(160000000)  # 解锁 160MHz 满频
print(machine.freq())    # 确认当前主频，单位 Hz
```

项目 01 的 V5.1 在启动时执行上述语句。超频后注意 USB 供电稳定，避免边跑 Wi-Fi 边反复掉电。

## 相关速查

- [DHT11 引脚与接线](../components/dht11.md)
- [0.96 寸 OLED SSD1306](../components/oled-ssd1306.md)
- [面包板与电阻色环](../breadboard-and-resistors.md)
- [MicroPython 调试速查](../micropython-cheatsheet.md)
- [通用排错指南](../troubleshooting.md)
- [项目 02：双 NodeMCU 局域网桌面物理智能管家](../../02-dual-nodemcu-desktop-manager/README.md)
