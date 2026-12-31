# Maker Handbook｜个人电子与单片机实战手册

[![MicroPython](https://img.shields.io/badge/MicroPython-2B2728?logo=micropython&logoColor=white)](https://micropython.org/)
[![ESP8266](https://img.shields.io/badge/ESP8266-E7352C?logo=espressif&logoColor=white)](https://www.espressif.com/)
[![Docsify](https://img.shields.io/badge/Docsify-2ECE53?logo=docsify&logoColor=white)](https://docsify.js.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)

这是一份个人动手实战手册，记录 ESP8266、ESP32、STM32 与 Arduino 相关项目的接线原理图、MicroPython / C++ 源码，以及真实踩坑与调试笔记。目标是把每次实验做成可复现、可分享的项目档案。

## 在线电子书

- 阅读地址：[https://hini0526.github.io/maker-handbook](https://hini0526.github.io/maker-handbook)
- 开启方式：仓库 **Settings → Pages**，Source 选 **Deploy from a branch**，Branch 选 **`main` / `(root)`**，保存后即可自动上线。

电子书由 Docsify 渲染，支持侧栏导航、全文搜索、代码复制、图片放大和 Mermaid 图表。

## 5 分钟快速复刻路线

按项目 01 的最小路径，先把第一块板子点亮：

1. 准备 NodeMCU ESP8266、0.96 寸 I2C OLED、4 脚 DHT11、10kΩ 电阻、面包板、杜邦线和 Micro-USB 线。物料与预算见 [项目 01 文档](./01-esp8266-weather-station/README.md)。
2. 给 NodeMCU 烧录 ESP8266 MicroPython 固件，用 Thonny 连接串口。
3. 按 [NodeMCU 引脚速查](./00-common/boards/esp8266-nodemcu.md)、[OLED 速查](./00-common/components/oled-ssd1306.md)、[DHT11 速查](./00-common/components/dht11.md) 完成 3.3V 接线。
4. 运行 [`v1_basic_monitor.py`](./01-esp8266-weather-station/code/v1_basic_monitor.py)，确认 OLED 显示室内温湿度。
5. 再按 V2 → V3 → V4 → V5.1 逐步加上按键、联网、手机面板和桌面工作站。
6. 项目 01 跑通后，可继续做 [项目 02 双 NodeMCU 局域网桌面物理智能管家](./02-dual-nodemcu-desktop-manager/README.md)：01 号板负责感知与决策，02 号板驱动风扇、红外手势和蜂鸣器。
7. 若只保留一块 NodeMCU，可改做 [项目 03 单板 AI 桌面量化管家 V6](./03-ai-quant-desk-butler/README.md)：01 号板增加 D7 蜂鸣器，Mac 本机网页按 15 分钟 EMA 规则盯盘，并用 Gemini 对话控制桌面硬件。

接线或读数异常时，先查 [通用排错指南](./00-common/troubleshooting.md) 和 [面包板与电阻色环](./00-common/breadboard-and-resistors.md)。

## 项目索引

| 编号 | 项目 | 主控 | 语言 | 核心器件 | 状态 |
| --- | --- | --- | --- | --- | --- |
| 01 | [室内外联网气象站](./01-esp8266-weather-station/README.md) | NodeMCU ESP8266 | MicroPython | DHT11 + 0.96" OLED | 已完成至 V5.1 |
| 02 | [双 NodeMCU 局域网桌面物理智能管家](./02-dual-nodemcu-desktop-manager/README.md) | NodeMCU ESP8266 ×2 | MicroPython | TB6612FNG + 直流风扇 + 反射红外 + 有源蜂鸣器 | 已完成 |
| 03 | [单板 AI 桌面量化管家 V6](./03-ai-quant-desk-butler/README.md) | NodeMCU ESP8266 + macOS | MicroPython / Python | 0.96" OLED + DHT11 + D7 有源蜂鸣器 + Mac 本机网页 | 已完成 |

## 00-common 速查卡

| 文档 | 内容 |
| --- | --- |
| [通用排错指南](./00-common/troubleshooting.md) | DHT11 上拉、乱码、Wi-Fi、内存、网页、Bark 推送与双板供电 |
| [NodeMCU ESP8266 引脚速查](./00-common/boards/esp8266-nodemcu.md) | `D0–D8` 与 GPIO 对照、启动脚、I2C、3.3V、160MHz |
| [DHT11 引脚与接线](./00-common/components/dht11.md) | 4 脚裸片 / 3 脚模块、上拉电阻、推荐接到 D5 |
| [0.96 寸 OLED SSD1306](./00-common/components/oled-ssd1306.md) | 黄蓝分区、I2C 扫描、`SoftI2C` 初始化与绘图 API |
| [面包板与电阻色环](./00-common/breadboard-and-resistors.md) | 导通规律、典型插错、10kΩ / 4.7kΩ / 220Ω / 330Ω |
| [MicroPython 调试速查](./00-common/micropython-cheatsheet.md) | REPL 命令、Wi-Fi 状态、硬复位恢复串口 |

## 快速入口

- [在线电子书](https://hini0526.github.io/maker-handbook)
- [通用排错指南](./00-common/troubleshooting.md)
- [DHT11 引脚与接线速查](./00-common/components/dht11.md)
- [新项目文档模板](./_template/README.md)
- [MIT License](./LICENSE)
