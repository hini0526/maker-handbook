# 室内外联网气象站

基于 NodeMCU ESP8266 的室内外气象站：DHT11 采集室内温湿度，0.96" OLED 显示结果；V3 再通过 2.4GHz Wi-Fi 拉取室外天气，并给出开窗或加湿建议。V4 在同一套硬件上增加手机局域网 Web 监控面板。V5.1 升级为满血桌面智能工作站（All-in-One），继续复用同一套接线与 `schematic.png`。

## 1. 成品效果与项目简介

面包板上完成接线后，OLED 可显示室内温度与湿度。V1 为最小监视器，V2 增加折线图与按键翻页，V3 接入网络后同时显示室内外数据与时间。V4 继续复用同一套接线与原理图，用手机浏览器打开局域网面板，查看实时数据、Flash 历史曲线，并远程控制屏幕与低湿提醒。V5.1 在同一套硬件上做成桌面工作站：4 页 OLED、AP 热点配网、夜间熄屏、手机总控台，以及 iPhone Bark 低湿远程推送。

V1 点亮后，OLED 显示室内温度与湿度：

![V1 成品点亮图](./photos/lit_up.jpg)

V3 联网运行时，OLED 显示 NTP 时间 `14:55 12/29 W`、室内外温湿度，以及 `DRY! Humidifier` 加湿建议。室内湿度偏低时，板载蓝色 LED 点亮提示：

![V3 联网气象站点亮图](./photos/v3_weather_lit.jpg)

V4 手机局域网面板实测效果：室内 `27°C` / `17%`，室外 `-1°C` / `34%`，低湿阈值调到 `30%` 后提示加湿，下方为 Flash 中保存的历史曲线：

![V4 手机局域网 Web 监控面板](./photos/v4_web_panel.jpg)

V5.1 实测效果见第 5 节。OLED 第 1 页显示电子宠物表情与室内温湿度，第 4 页显示 BTC / ETH 行情；手机总控台可查看 Free RAM、Uptime 与历史曲线；低湿时 iPhone Bark 会弹出带实时温湿度的通知。

本项目使用 MicroPython，适合作为 ESP8266 入门后的第一个完整作品：先点亮本地传感器，再逐步加上交互、联网、手机面板与桌面工作站。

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

### BOM 物料清单与参考预算

下表单价为国内电商常见区间估价，会随店铺与运费浮动，仅供备料参考。整套大约 **20–30 元**。400 孔面包板即可完成本项目；上方清单中的 830 孔同样可用。

| 名称 | 规格 / 型号 | 数量 | 参考单价 |
| --- | --- | --- | --- |
| NodeMCU | ESP8266，CP2102 USB 转串口 | 1 | 8–15 元 |
| OLED 显示屏 | 0.96 寸 I2C，SSD1306，128×64 | 1 | 6–12 元 |
| 温湿度传感器 | DHT11，4 针裸片 | 1 | 2–4 元 |
| 上拉电阻 | 10kΩ | 1 | 0.1–0.5 元 |
| 面包板 | 400 孔 | 1 | 3–6 元 |
| 杜邦线 | 公对公 / 公对母 | 若干 | 3–6 元 |
| 数据线 | Micro-USB | 1 | 3–6 元 |
| **合计** | 同一套硬件从 V1 用到 V5.1 | — | **约 20–30 元** |

## 3. 引脚接线表与原理图

全部外设统一使用 **3.3V**。OLED 走 I2C：`D1` 为 SCL，`D2` 为 SDA。DHT11 的 DATA 接到 `D5`。V4 与 V5.1 完全复用同一套硬件接线与下方 `schematic.png`，无需改线。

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
| FLASH 按键 | GPIO0 | V2 短按翻页、长按复位统计；V3 短按刷新室外天气；V4 短按切换 OLED 熄屏 / 点亮；V5.1 短按切换 4 页 OLED，长按约 1.2 秒触发当前页动作。上电或复位时不要按住 |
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

### V5.1 五文件模块化部署

V5.1 由 [`code/v5_desk_station/`](./code/v5_desk_station/) 下 5 个文件组成，全部保存到 MicroPython 设备根目录：

| 文件 | 职责 |
| --- | --- |
| [`v5_desk_station.py`](./code/v5_desk_station/v5_desk_station.py) | 主程序：160MHz 超频、传感器、HTTP 服务、按键与主循环 |
| [`net.py`](./code/v5_desk_station/net.py) | Wi-Fi、NTP、室外天气、BTC / ETH 行情、Bark 推送 |
| [`ui.py`](./code/v5_desk_station/ui.py) | 4 页 OLED 绘制与屏幕电源 |
| [`setup.py`](./code/v5_desk_station/setup.py) | 仅在连不上 Wi-Fi 时加载的 AP 配网门户 |
| [`index.html`](./code/v5_desk_station/index.html) | 手机局域网总控台页面 |

部署步骤：

1. 先清理板子上的旧文件，**仅保留** `boot.py` 与 `lib/`（OLED 驱动在 `lib/` 中）。
2. 如需固定城市，编辑 `v5_desk_station.py` 中的 `LAT` / `LON`。默认值为北京（`39.9042`，`116.4074`）。`DEF_SSID` / `DEF_PASS` 可保持占位符，连不上网时会自动开热点配网；也可改成自己的 **2.4GHz** Wi-Fi。
3. 在 Thonny 中分别打开上述 5 个文件，对每个文件执行 `文件` → `另存为` → 选择 **MicroPython 设备**，保存到板子根目录，文件名保持不变。
4. 在 Thonny 中运行 `v5_desk_station.py`。连上 Wi-Fi 后，串口会打印面板地址，形如 `Web Panel: http://192.168.x.x`。
5. 调试通过后，可把 `v5_desk_station.py` 另存一份为板上的 `main.py`，上电即可自启。其余 4 个文件仍需留在根目录。

**Bark 配置要点**：在手机总控台填写推送地址 `http://api.day.app/你的Key/ESP8266_Dry_Alert`。必须使用纯 HTTP，把 Bark 默认 `https` 里的 `s` 去掉。板子只会请求以 `http://` 开头的地址。

## 5. 代码演进记录（V1 / V2 / V3 / V4 / V5.1）

| 版本 | 文件 | 功能 |
| --- | --- | --- |
| V1 | [`code/v1_basic_monitor.py`](./code/v1_basic_monitor.py) | 最小室内监视器：读取 DHT11，在 OLED 上显示温度与湿度；读失败时显示 `DHT11 Error!` |
| V2 | [`code/v2_trend_chart.py`](./code/v2_trend_chart.py) | 三页界面：大字实时值、湿度折线图、温湿度极值。短按 FLASH 翻页，长按约 1.2 秒复位统计。湿度低于 35% 时标题闪烁，板载蓝灯同步提示 |
| V3 | [`code/v3_weather_station.py`](./code/v3_weather_station.py) | 连接 Wi-Fi，NTP 校时，每 10 分钟拉取室外温湿度，OLED 显示室内外数据、时间与开窗 / 加湿建议。短按 FLASH 立即刷新室外天气 |
| V4 | [`code/v4_web_dashboard.py`](./code/v4_web_dashboard.py) + [`code/index.html`](./code/index.html) | 手机局域网 Web 监控面板：Flash 历史曲线、远程熄屏、在线调阈值。完全复用 V3 的硬件接线与 `schematic.png` |
| V5.1 | [`code/v5_desk_station/`](./code/v5_desk_station/) 下 5 个文件 | 满血桌面智能工作站（All-in-One，160MHz 超频模块化版）：4 页 OLED、AP 配网、夜间熄屏、手机总控台、Bark 低湿推送。完全复用同一套硬件接线与 `schematic.png` |

建议按 V1 → V2 → V3 → V4 → V5.1 顺序验证：V1 确认 OLED 与 DHT11 接线，V2 确认按键与显示逻辑，V3 再配置网络，V4 部署双文件面板，V5.1 最后部署五文件桌面工作站。

### V1 → V5.1 版本演进与选型对照

| 版本 | 功能 | 文件数量 | 适合人群 |
| --- | --- | --- | --- |
| V1 | 最小室内监视器：DHT11 + OLED 显示温湿度 | 1 | 第一次点亮屏幕和传感器 |
| V2 | 折线图、极值统计、FLASH 翻页、低湿提醒 | 1 | 想练按键交互与多页显示 |
| V3 | 2.4GHz Wi-Fi、NTP 校时、室外天气与开窗 / 加湿建议 | 1 | 准备让板子联网 |
| V4 | 手机局域网 Web 面板、Flash 历史曲线、远程熄屏、在线调阈值 | 2 | 想用手机查看和控制 |
| V5.1 | 桌面工作站：4 页 OLED、AP 配网、夜间熄屏、总控台、Bark 推送 | 5 | 想在同一套接线上跑满功能 |

硬件接线从 V1 到 V5.1 保持不变。先用文件少的版本确认硬件，再升级到文件更多的版本。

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

### V5.1：满血桌面智能工作站（All-in-One，160MHz 超频模块化版）

V5.1 完全复用同一套硬件接线与 `schematic.png`。程序启动时执行 `machine.freq(160000000)`，把 ESP8266 主频提到 160MHz；代码按职责拆成多个小模块，避免单文件过大导致编译阶段 `MemoryError`。

#### V5.1 系统架构

```mermaid
flowchart LR
  DHT11["DHT11 温湿度"]
  FLASH["FLASH 键 GPIO0"]
  ESP["ESP8266 160MHz 模块化调度"]
  OLED["OLED 4 页显示"]
  STORE["Flash 持久化"]
  WEB["局域网 Web 控制台"]
  BARK["iPhone Bark APNs 推送"]

  DHT11 --> ESP
  FLASH --> ESP
  ESP --> OLED
  ESP --> STORE
  ESP --> WEB
  ESP --> BARK
```

数据流：DHT11 采样与 FLASH 键输入进入 ESP8266；主程序以 160MHz 做模块化调度后，分别送到 OLED 四页显示、Flash 中的 `config.json` / `history.csv`、局域网 Web 控制台，以及湿度过低时的 iPhone Bark 推送。

全部功能：

- **4 页 OLED 交互**：第 1 页电子宠物表情 + 室内温湿度；第 2 页室内外气象对比；第 3 页 25 分钟专注番茄钟；第 4 页 BTC / ETH 实时行情。
- **FLASH 键**：短按切换页面；长按约 1.2 秒触发动作。番茄钟页长按开始 / 暂停，其余页长按切换 OLED 熄屏 / 点亮。
- **AP 热点无感配网**：连不上已保存的 Wi-Fi 时，板子开启热点 `ESP-Desk-Setup`，手机连接后打开 `192.168.4.1` 填写 2.4GHz 账号，保存后自动重启。
- **夜间自动熄屏**：NTP 校时成功且开启夜间模式后，`23:00–07:00` 自动熄屏；期间可用按键或网页临时点亮。
- **手机局域网总控台**：查看室内外温湿度、BTC / ETH、番茄钟，切换 OLED 页面，控制屏幕 / 蓝灯 / 夜间模式，调节低湿阈值；页面底部显示实时 Free RAM、Uptime，以及 Flash 历史曲线。
- **iPhone Bark 低湿远程推送**：湿度低于阈值时向 Bark 发送通知，正文带实时温湿度；同一告警有 1 小时防刷屏冷却。

OLED 第 1 页实测：电子宠物表情、室内 `T:27C` / `H:20%`，湿度偏低时显示 `DRY! H2O`，板载蓝灯同步提示：

![V5.1 OLED 电子宠物页](./photos/v5_oled_pet.jpg)

OLED 第 4 页实测：BTC / ETH 现价与 24 小时涨跌幅：

![V5.1 OLED 币价行情页](./photos/v5_oled_crypto.jpg)

手机局域网总控台实测：室内 `27°C` / `17%`，室外 `-1°C` / `38%`，底部显示 `Free RAM: 16.8 KB` 与运行时长，并保留 Flash 历史曲线：

![V5.1 手机局域网总控台](./photos/v5_web_panel.jpg)

iPhone Bark 低湿推送实测：通知标题为 `ESP8266_Dry_Alert`，正文带实时温湿度，例如 `Test_27C_16pct`：

![V5.1 iPhone Bark 低湿推送](./photos/v5_bark_push.jpg)

V5.1 保存为 `main.py` 之前，确认板上已有 `net.py`、`ui.py`、`setup.py` 与 `index.html`。城市经纬度按需修改；Wi-Fi 可用 AP 配网写入 `wifi.json`，不必把真实密码写进仓库源码。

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

6. **V5 / V5.1 单文件过大，编译阶段直接 `MemoryError`**  
   把全部功能写进一个超过约 10 KB 的 `.py` 后，即便跳过 Thonny `%Run -c` 直接 `import`，片上 AST 编译器仍可能把约 30 KB RAM 用尽。解法是拆成 `net.py` / `ui.py` / `setup.py` 与主程序，并在每次 `import` 后 `gc.collect()`。详见 [通用排错指南](../00-common/troubleshooting.md)。

7. **Bark 推送发不出去，或通知正文没有温湿度**  
   ESP8266 侧使用纯 HTTP 的 `http://api.day.app/...`，并把标题、正文放在路径段里。详见 [通用排错指南](../00-common/troubleshooting.md)。

更多通用说明见 [通用排错指南](../00-common/troubleshooting.md)、[DHT11 速查卡](../00-common/components/dht11.md)、[NodeMCU 引脚速查](../00-common/boards/esp8266-nodemcu.md)、[OLED 速查卡](../00-common/components/oled-ssd1306.md)、[面包板与电阻色环](../00-common/breadboard-and-resistors.md) 与 [MicroPython 调试速查](../00-common/micropython-cheatsheet.md)。
