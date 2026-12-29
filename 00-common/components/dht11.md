# DHT11 引脚与接线速查

DHT11 用于测量环境温度与相对湿度。MicroPython 内置 `dht` 模块即可读取，采样间隔不要短于 **2 秒**。

## 4 脚裸传感器

正面朝向自己、网格面朝前时，从左到右：

| 引脚 | 名称 | 接法 |
| --- | --- | --- |
| 1 | VCC | 3.3V |
| 2 | DATA | 单片机 GPIO，并外接上拉 |
| 3 | NC | 悬空，不要接线 |
| 4 | GND | GND |

裸片 **没有** 板载上拉。必须在 Pin 1（VCC）与 Pin 2（DATA）之间跨接 **4.7kΩ–10kΩ** 电阻，电阻两脚插在面包板不同行。

## 3 脚模块

常见丝印为 `VCC` / `DATA`（或 `DAT`、`OUT`）/ `GND`。模块板上通常已焊接上拉电阻，按丝印接到 3.3V、GPIO、GND 即可，一般不必再外接电阻。

## 与 ESP8266 的推荐接法

以 NodeMCU 为例：

| DHT11 | NodeMCU |
| --- | --- |
| VCC | 3V3 |
| DATA | D5 / GPIO14 |
| GND | GND |
| 上拉电阻 | 跨接 VCC 与 DATA（仅 4 脚裸片） |

供电与上拉统一使用 3.3V，避免 5V 进入 ESP8266 GPIO。

## 快速判断

- 读数失败或 `OSError`：先查上拉、DATA 脚位、供电是否为 3.3V。
- 数值跳变：确认采样间隔 ≥ 2 秒，传感器远离热源与出风口。
- 3 脚模块仍读不到：核对该模块 DATA 脚是否接到程序里的 GPIO。

## 相关速查

- [NodeMCU ESP8266 引脚速查](../boards/esp8266-nodemcu.md)
- [面包板与电阻色环](../breadboard-and-resistors.md)
- [通用排错指南](../troubleshooting.md)
- [项目 01：室内外联网气象站](../../01-esp8266-weather-station/README.md)
