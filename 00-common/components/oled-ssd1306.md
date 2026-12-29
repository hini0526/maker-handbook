# 0.96 寸 I2C OLED（SSD1306）速查

本卡对应项目 01 使用的 **0.96 寸、4 针 I2C、SSD1306、128×64、黄蓝双色** 屏。软件上仍按单色 128×64 来画；颜色由屏幕自身的分区决定。

## 黄蓝双色分区

| 区域 | 像素行 | 颜色 |
| --- | --- | --- |
| 顶部 | `y = 0` 到 `y = 15`（共 16 px） | 黄色 |
| 下方 | `y = 16` 到 `y = 63`（共 48 px） | 蓝色 |

项目 01 把标题放在顶部黄区，用 `oled.hline(0, 16, 128, 1)` 在黄蓝交界处画分隔线，正文放在蓝区。

## 4 针接线

不同厂家丝印顺序可能是 `GND VCC SCL SDA` 或 `VCC GND SCL SDA`，**以模块丝印为准**。供电一律 3.3V。

| OLED 丝印 | NodeMCU | 说明 |
| --- | --- | --- |
| VCC | 3V3 | 不要接 5V |
| GND | GND | 共地 |
| SCL | D1 / GPIO5 | I2C 时钟 |
| SDA | D2 / GPIO4 | I2C 数据 |

部分 4 针模块把 `SCL` / `SDA` 标成 `SCK` / `SDA` 或 `D0` / `D1`。只要确认是 I2C 版本（通常背面没有一排电阻跳线，或标明 I2C），按上表接到 D1 / D2 即可。

## I2C 地址扫描

常见地址是 **`0x3C`**（十进制 60）。少数模块是 `0x3D`。接线完成后，先在 Thonny REPL 扫描：

```python
from machine import Pin, SoftI2C
i2c = SoftI2C(scl=Pin(5), sda=Pin(4), freq=400000)
print([hex(d) for d in i2c.scan()])
```

- 打印出 `['0x3c']`：地址正常。
- 打印出 `[]`：先查 VCC / GND、SCL / SDA 是否接反，以及杜邦线是否插进了面包板同一侧却没导通。
- 同时扫到多个地址：把列表里的第一个地址传给驱动即可，或改成你确认过的 `0x3C`。

## MicroPython 初始化

先安装驱动（只需一次）：

```python
import mip
mip.install("micropython-ssd1306")
```

也可在 Thonny 中：`工具` → `管理包`，搜索并安装 `micropython-ssd1306`。

```python
from machine import Pin, SoftI2C
import ssd1306

i2c = SoftI2C(scl=Pin(5), sda=Pin(4), freq=400000)
devices = i2c.scan()
if not devices:
    raise RuntimeError("未检测到 OLED，请检查 SCL/SDA 接线")

oled = ssd1306.SSD1306_I2C(128, 64, i2c, addr=devices[0])
oled.fill(0)
oled.text("Hello OLED", 8, 4)
oled.hline(0, 16, 128, 1)
oled.show()
```

`SSD1306_I2C` 继承自 `framebuf.FrameBuffer`。坐标原点在左上角，`x` 向右增大，`y` 向下增大。内置字体每个字符大约 8×8 像素，一行大约能放 16 个 ASCII 字符。

## 常用绘图 API

| 方法 | 作用 | 示例 |
| --- | --- | --- |
| `fill(c)` | 全屏填色。`0` 黑，`1` 亮 | `oled.fill(0)` |
| `text(s, x, y, c=1)` | 在 `(x, y)` 写 ASCII 字符串 | `oled.text("T:27C", 56, 23)` |
| `pixel(x, y, c)` | 画一个点 | `oled.pixel(22, 47, 1)` |
| `hline(x, y, w, c)` | 横线，宽 `w` 像素 | `oled.hline(0, 16, 128, 1)` |
| `vline(x, y, h, c)` | 竖线，高 `h` 像素 | `oled.vline(8, 20, 38, 1)` |
| `rect(x, y, w, h, c)` | 空心矩形 | `oled.rect(8, 20, 40, 38, 1)` |
| `fill_rect(x, y, w, h, c)` | 实心矩形 | `oled.fill_rect(17, 30, 5, 6, 1)` |
| `show()` | 把缓冲区刷新到屏幕 | `oled.show()` |
| `poweroff()` | 关闭屏幕显示 | `oled.poweroff()` |
| `poweron()` | 重新打开屏幕 | `oled.poweron()` |

注意：

- 改完像素后必须调用 `show()`，否则屏幕不更新。
- 默认字体只能稳定显示 ASCII。中文需要额外字库，本手册示例一律用英文、数字和符号。
- `poweroff()` / `poweron()` 只关显示，不切断 VCC。项目 01 用它做远程熄屏和夜间熄屏。
- 全屏 `fill` + `show` 走 SoftI2C，刷新偏慢。V5.1 用脏标记，只在状态变化时重绘。

## 快速判断

- 全黑：先 `i2c.scan()`，再确认 `show()` 有没有调用。
- 花屏或只有一半亮：供电是否 3.3V，杜邦线是否接触不良。
- 文字上下颠倒或镜像：模块方向装反，或驱动宽高写成了 64×128。本卡模块按 **128×64** 初始化。

## 相关速查

- [NodeMCU ESP8266 引脚速查](../boards/esp8266-nodemcu.md)
- [MicroPython 调试速查](../micropython-cheatsheet.md)
- [通用排错指南](../troubleshooting.md)
- [项目 01：室内外联网气象站](../../01-esp8266-weather-station/README.md)
