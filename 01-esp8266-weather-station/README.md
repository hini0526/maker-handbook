# 室内外联网气象站

基于 NodeMCU ESP8266 的室内外气象站：DHT11 采集室内温湿度，0.96" OLED 显示结果；V3 再通过 2.4GHz Wi-Fi 拉取室外天气，并给出开窗或加湿建议。V4 在同一套硬件上增加手机局域网 Web 监控面板。

## 1. 成品效果与项目简介

面包板上完成接线后，OLED 可显示室内温度与湿度。V1 为最小监视器，V2 增加折线图与按键翻页，V3 接入网络后同时显示室内外数据与时间。V4 继续复用同一套接线与原理图，用手机浏览器打开局域网面板，查看实时数据、Flash 历史曲线，并远程控制屏幕与低湿提醒。

V1 点亮后，OLED 显示室内温度与湿度：

![V1 成品点亮图](./photos/lit_up.jpg)

V3 联网运行时，OLED 显示 NTP 时间 `14:55 12/29 W`、室内外温湿度，以及 `DRY! Humidifier` 加湿建议。室内湿度偏低时，板载蓝色 LED 点亮提示：

![V3 联网气象站点亮图](./photos/v3_weather_lit.jpg)

V4 手机局域网面板实测效果：室内 `27°C` / `17%`，室外 `-1°C` / `34%`，低湿阈值调到 `30%` 后提示加湿，下方为 Flash 中保存的历史曲线：

![V4 手机局域网 Web 监控面板](./photos/v4_web_panel.jpg)

本项目使用 MicroPython，适合作为 ESP8266 入门后的第一个完整作品：先点亮本地传感器，再逐步加上交互、联网与手机面板。

## 2. 硬件清单（BOM）

| 名称 | 规格 / 型号 | 数量 | 备注 |
| --- | --- | --- | --- |
| NodeMCU | ESP8266MOD，CP2102 USB 转串口 | 1 | 主控，仅支持 2.4GHz Wi-Fi |
| OLED 显示屏 | 0.96" I2C，SSD1306，128×64，黄蓝双色 | 1 | 默认地址多为 `0x3C` |
| 温湿度传感器 | DHT11，4 脚裸传感器 | 1 | 必须外接上拉电阻 |
| 上拉电阻 | 10kΩ | 1 | 跨接 DHT11 的 VCC 与 DATA |
| 面包板 | 830 孔 | 1 |  |
| 杜邦线 | 公对公 / 公对母 | 若干 | 按实际走线准备 |
| USB 线 | Micro-USB | 1 | 供电与烧录 |

## 3. 引脚接线表与原理图

全部外设统一使用 **3.3V**。OLED 走 I2C：`D1` 为 SCL，`D2` 为 SDA。DHT11 的 DATA 接到 `D5`。V4 完全复用同一套硬件接线与下方 `schematic.png`，无需改线。

### OLED（SSD1306）

| OLED 引脚 | NodeMCU | 说明 |
| --- | --- | --- |
| VCC | 3V3 | 3.3V 供电 |
| GND | GND | 共地 |
| SCL | D1 / GPIO5 | I2C 时钟 |
| SDA | D2 / GPIO4 | I2C 数据 |

### DHT11（4 脚裸传感器）

正面网格朝前时，从左到右编号：

| DHT11 引脚 | 名称 | NodeMCU / 接法 | 说明 |
| --- | --- | --- | --- |
| 1 | VCC | 3V3 | 3.3V 供电 |
| 2 | DATA | D5 / GPIO14 | 单总线数据 |
| 3 | NC | 悬空 | 不要接线 |
| 4 | GND | GND | 共地 |
| 1–2 之间 | 上拉 | 10kΩ 电阻 | 跨接 VCC 与 DATA，电阻两脚分插不同行 |

### 板载资源（无需外接线）

| 资源 | 引脚 | 用途 |
| --- | --- | --- |
| FLASH 按键 | GPIO0 | V2 短按翻页、长按复位统计；V3 短按刷新室外天气；V4 短按切换 OLED 熄屏 / 点亮。上电或复位时不要按住 |
| 蓝色 LED | GPIO2 | 湿度过低时闪烁；低电平点亮 |

![接线原理图](./schematic.png)

实物接线可对照下图：

![实物接线图](./photos/wiring.jpg)

## 4. 软件环境与依赖

1. 为 NodeMCU 烧录 **ESP8266 MicroPython** 固件。
2. 安装 [Thonny IDE](https://thonny.org/)，解释器选择 **MicroPython (ESP8266)**，端口选择对应串口。
3. 在 Thonny 中安装 OLED 驱动：`工具` → `管理包`，搜索并安装 `micropython-ssd1306`。也可在已联网的开发板上执行：

```python
import mip
mip.install("micropython-ssd1306")
```

4. `dht`、`network`、`ntptime` 等为固件内置模块，无需另装。
5. 将选定版本的 `.py` 保存到开发板。调试时可直接在 Thonny 中运行；若要上电独立运行，把该文件保存为板上的 `main.py`。

V3 / V4 运行前，先编辑对应源码顶部 4 行：

- `WIFI_SSID` / `WIFI_PASS`：填入 **2.4GHz** Wi-Fi 名称与密码。
- `LAT` / `LON`：填入所在城市的纬度与经度。默认值为北京（`39.9042`，`116.4074`）。

室外天气来自 [Open-Meteo](https://open-meteo.com/) 的公开接口，无需 API Key。

### V4 双文件部署

V4 由两个文件组成，都要放到板子根目录：

- [`code/v4_web_dashboard.py`](./code/v4_web_dashboard.py)：传感器、Wi-Fi、HTTP 服务与 OLED 逻辑。
- [`code/index.html`](./code/index.html)：手机面板页面。网页独立存放，避免把大段 HTML 写进 `.py` 后占满 ESP8266 内存。

部署步骤：

1. 先改好 `v4_web_dashboard.py` 顶部的 2.4GHz Wi-Fi 与城市经纬度。
2. 在 Thonny 中分别打开 `index.html` 和 `v4_web_dashboard.py`。
3. 对每个文件执行 `文件` → `另存为` → 选择 **MicroPython 设备**，保存到板子根目录，文件名保持 `index.html` 与 `v4_web_dashboard.py`。
4. 在 Thonny 中运行 `v4_web_dashboard.py`。串口会打印面板地址，形如 `Web Panel: http://192.168.x.x`。手机连上同一局域网后，用浏览器打开该地址。
5. 调试通过后，可把 `v4_web_dashboard.py` 另存为板上的 `main.py`，上电即可自启。`index.html` 仍需留在根目录。

## 5. 代码演进记录（V1 / V2 / V3 / V4）

| 版本 | 文件 | 功能 |
| --- | --- | --- |
| V1 | [`code/v1_basic_monitor.py`](./code/v1_basic_monitor.py) | 最小室内监视器：读取 DHT11，在 OLED 上显示温度与湿度；读失败时显示 `DHT11 Error!` |
| V2 | [`code/v2_trend_chart.py`](./code/v2_trend_chart.py) | 三页界面：大字实时值、湿度折线图、温湿度极值。短按 FLASH 翻页，长按约 1.2 秒复位统计。湿度低于 35% 时标题闪烁，板载蓝灯同步提示 |
| V3 | [`code/v3_weather_station.py`](./code/v3_weather_station.py) | 连接 Wi-Fi，NTP 校时，每 10 分钟拉取室外温湿度，OLED 显示室内外数据、时间与开窗 / 加湿建议。短按 FLASH 立即刷新室外天气 |
| V4 | [`code/v4_web_dashboard.py`](./code/v4_web_dashboard.py) + [`code/index.html`](./code/index.html) | 手机局域网 Web 监控面板：Flash 历史曲线、远程熄屏、在线调阈值。完全复用 V3 的硬件接线与 `schematic.png` |

建议按 V1 → V2 → V3 → V4 顺序验证：V1 确认 OLED 与 DHT11 接线，V2 确认按键与显示逻辑，V3 再配置网络，V4 最后部署双文件面板。

### V4：手机局域网 Web 监控面板（Flash 历史曲线 + 远程熄屏 + 在线调阈值）

V4 不改接线。板子连上 2.4GHz Wi-Fi 后，在局域网内用手机打开面板即可查看室内外温湿度、调节低湿阈值，并控制 OLED 与蓝灯。

核心设计：

- **零外部 CDN 依赖**：前端用原生 SVG 绘制历史曲线，页面不加载任何外部脚本或样式。
- **Flash 擦写保护**：温湿度每 10 分钟记录 1 次，`history.csv` 最多循环保留 48 条；低湿阈值、OLED 开关与蓝灯开关写入 `config.json`，断电后仍保留。
- **双端一键控制**：手机网页与板载 `FLASH` 键都可以切换 OLED 硬件熄屏（`oled.poweroff()`）；网页还可开关低湿蓝灯提醒。
- **在线调阈值**：网页滑块实时调节低湿阈值（10%–80%），保存后立即生效。

独立运行步骤：

1. 在 Thonny 中打开目标版本。V4 需同时把 `index.html` 存到板子根目录。
2. `文件` → `另存为` → 选择 **MicroPython 设备**，文件名保存为 `main.py`。
3. 断开 Thonny 或给板子重新上电，程序会自动运行。

V3 / V4 保存为 `main.py` 之前，务必先填好 2.4GHz Wi-Fi 与城市经纬度。V4 还要确认板上已有 `index.html`。

## 6. 踩坑与调试记录

本次搭建中实际遇到、并已核对过的问题：

1. **裸片 DHT11 读数失败**  
   4 脚裸传感器必须在 VCC 与 DATA 之间外接 4.7kΩ–10kΩ 上拉。电阻两脚要插在面包板不同行；插进同一行会短路。本项目使用 10kΩ。

2. **Thonny 开机闪红色乱码**  
   ESP8266 Bootloader 以 74880 波特率输出启动信息，Thonny 使用 115200，上电或按 RST 时闪一下乱码是正常的。若持续刷屏并反复重启，按 RST，再点 Thonny 红色 Stop，并检查 USB 供电。

3. **连不上 Wi-Fi，或复位后程序不跑**  
   ESP8266 只支持 2.4GHz，不支持 5GHz。开机或按 RST 时不要按住 FLASH 键，否则 GPIO0 被拉低，芯片进入下载模式。

4. **电平接错**  
   ESP8266 GPIO 为 3.3V。DHT11 上拉和 OLED 供电都接到 `3V3`，避免 5V 倒灌。

5. **V4 网页能打开，但数据一直停在读取中，或 Thonny 提示内存不足**  
   ESP8266 可用 RAM 很小，大段 HTML 不宜写进 `.py`；HTTP 请求头也要读完再回包。这几类问题的现象、根因与解法见 [通用排错指南](../00-common/troubleshooting.md)。

更多通用说明见 [通用排错指南](../00-common/troubleshooting.md) 与 [DHT11 速查卡](../00-common/components/dht11.md)。
