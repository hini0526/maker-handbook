# 单板 AI 桌面量化管家 V6

在项目 01 的 NodeMCU #1 上继续跑温湿度、OLED 与番茄钟，再把桌面提醒接到 Mac 本地网页。Mac 以 LaunchAgent 常驻 `http://127.0.0.1:8765`，按已收盘的 15 分钟 K 线计算 `EMA20 / EMA60 / EMA200`，边沿触发后通过局域网 HTTP 让 01 号板蜂鸣、OLED 打出 ASCII 告警条，同时可走 Edge-TTS 中文播报和 iPhone Bark 推送。Gemini `gemini-3.5-flash-lite` 用 Function Calling 查询行情、开关报警、控制番茄钟和蜂鸣器。

本项目只使用 **一块** NodeMCU。接线在项目 01 的 OLED + DHT11 上增加 `D7` 有源蜂鸣器；板上程序复用项目 01 V5.1 的 `net.py`、`ui.py`、`setup.py` 与 `index.html`，只把主程序换成加固后的 [`code/main.py`](./code/main.py)。

## 1. 项目简介与系统架构

适合已经跑通项目 01 V5.1、希望桌面在 15 分钟收盘后主动提醒，并且能用中文对话查询温湿度、行情和报警开关的复刻者。Mac 与 NodeMCU 必须在同一 2.4GHz 局域网。网页只监听本机 `127.0.0.1:8765`，不对外网开放。

上电后可以同时看到这些效果：

- OLED 仍按项目 01 的 4 页显示温湿度、天气、番茄钟和 BTC / ETH。量化报警到来时，屏幕切到 ASCII 告警条：多头显示 `BULL`，跌破显示 `! ALERT !`，底部提示 `FLASH=STOP`。
- `D7` 有源蜂鸣器：多头成型走轻快三连短鸣，跌破 `EMA200` 走更急的长鸣。按板上 **FLASH** 立即消音。
- Mac 弹出系统通知，并用晓晓 / 云希 / 云健 / 晓伊或系统 `say` 播报中文。夜间静音时段（默认 `23:00–07:00`）只保留 Mac 通知，蜂鸣器和语音暂停。
- 可选打开 iPhone Bark。夜间可选静默推送，或完全不推送。
- 网页可查看 01 号板温湿度与番茄钟，增删盯盘币种，测试多头音 / 跌破音，并与 Gemini 对话。

```mermaid
flowchart LR
  subgraph Mac["Mac LaunchAgent"]
    WEB["本机网页<br/>127.0.0.1:8765"]
    GEM["Gemini<br/>gemini-3.5-flash-lite"]
    BN["Binance<br/>15m / 1H K 线"]
    TTS["Edge-TTS<br/>中文神经语音"]
    SAY["macOS say 回退"]
    BARK["iPhone Bark"]
  end
  LAN["局域网 HTTP<br/>/api/status · /api/alarm · /api/pomo"]
  subgraph Node1["NodeMCU #1 ESP8266"]
    OLED["0.96 寸 OLED"]
    DHT["DHT11"]
    BUZ["D7 有源蜂鸣器"]
    FLASH["FLASH 消音"]
  end

  WEB --> GEM
  WEB --> BN
  WEB --> TTS
  TTS -.-> SAY
  WEB --> BARK
  WEB <-->|"状态回读 / 报警下发"| LAN
  LAN <--> Node1
  Node1 --> OLED
  DHT --> Node1
  Node1 --> BUZ
  FLASH --> Node1
```

数据流可以记成三句话：

1. **Mac 负责决策**：每 30 秒拉取 Binance 1000 根 15 分钟 K 线，丢掉尚未收盘的最后一根，计算 `EMA20 / EMA60 / EMA200`。1 小时 `EMA200` 单独缓存 5 分钟，只作为趋势标签。
2. **局域网 HTTP 负责执行**：报警时 Mac 向 01 号板发 `GET /api/alarm?on=1&mode=bull|bear&sec=10&msg=...`。网页轮询 `/api/status` 读取温湿度、番茄钟和当前是否正在报警。
3. **NodeMCU #1 负责桌面反馈**：OLED 切到 ASCII 告警条，蜂鸣器按 `bull` / `bear` 两种节奏响，FLASH 键立刻停。超时后自动恢复原来的 4 页显示。

Gemini 通过 Function Calling 调用本机已经实现的工具，例如查询 15 分钟 EMA、增删盯盘币种、开关多头 / 跌破报警、控制番茄钟、测试语音和 Bark。系统提示要求先拿到实时数据再回答。API Key 只保存在这台 Mac 的 `butler_config.json`（权限 `600`），网页回读时不会把明文 Key 发给浏览器。

## 2. 硬件清单（BOM）

01 号板继续使用项目 01 的 NodeMCU、OLED、DHT11 与 10kΩ 上拉。本项目新增一只 3.3V 有源蜂鸣器。Mac、Python 3 与可选的 iPhone 按现有设备计算，不计入物料合计。

| 名称 | 规格 / 型号 | 数量 | 备注 |
| --- | --- | --- | --- |
| NodeMCU | ESP8266MOD V2，CP2102 USB 转串口 | 1 | 沿用项目 01 的 01 号板；仅支持 2.4GHz Wi-Fi |
| OLED 显示屏 | 0.96 寸 I2C，SSD1306，128×64 | 1 | `SCL` → `D1`，`SDA` → `D2` |
| 温湿度传感器 | DHT11，4 脚裸传感器 | 1 | DATA 接到 `D5`，必须外接上拉 |
| 上拉电阻 | 10kΩ | 1 | 跨接 DHT11 的 VCC 与 DATA |
| 有源蜂鸣器 | 3.3V 模块 | 1 | 本仓库代码默认低电平触发；接到 `D7` |
| 面包板 | 830 孔 | 1 | 可继续用项目 01 的面包板 |
| 杜邦线 | 公对公 / 公对母 | 若干 | 按实际走线准备 |
| USB 线 | Micro-USB | 1 | 供电与烧录 |
| Mac | macOS，已安装 Python 3 | 1 | 运行本机网页与 LaunchAgent |
| iPhone | 安装 Bark，**可选** | 0 或 1 | 不配 Bark 时，桌面蜂鸣、Mac 通知和语音仍可用 |

### BOM 物料清单与参考预算

下表单价为国内电商常见区间估价，会随店铺与运费浮动，仅供备料参考。若已经完成项目 01，本项目新增物料大约 **1–3 元**；从零配齐 01 号板大约 **21–33 元**。

| 名称 | 规格 / 型号 | 数量 | 参考单价 |
| --- | --- | --- | --- |
| NodeMCU | ESP8266 V2，CP2102 USB 转串口 | 1 | 8–15 元 |
| OLED 显示屏 | 0.96 寸 I2C，SSD1306，128×64 | 1 | 6–12 元 |
| 温湿度传感器 | DHT11，4 针裸片 | 1 | 2–4 元 |
| 上拉电阻 | 10kΩ | 1 | 0.1–0.5 元 |
| 有源蜂鸣器 | 3.3V 模块 | 1 | 1–3 元 |
| 面包板 | 830 孔 | 1 | 4–8 元 |
| 杜邦线 | 公对公 / 公对母 | 若干 | 3–6 元 |
| 数据线 | Micro-USB | 1 | 3–6 元 |
| **合计（从零配齐）** | 01 号板 + 蜂鸣器 | — | **约 21–33 元** |
| **合计（已有项目 01）** | 只新增有源蜂鸣器 | — | **约 1–3 元** |

## 3. 引脚接线表与原理图

全部外设统一使用 **3.3V**。OLED 与 DHT11 的接法与项目 01 相同；本项目只多接一只低电平触发的有源蜂鸣器。信号脚避开启动绑带脚 `D3` / `D4` / `D8`。板上 **FLASH** 键就是 `Pin(0)`，报警期间按下即可消音；上电或按 RST 时不要按住它。

```mermaid
flowchart LR
  V33["NodeMCU 3V3"]
  GND["NodeMCU GND"]
  D1["D1 / GPIO5"]
  D2["D2 / GPIO4"]
  D5["D5 / GPIO14"]
  D7["D7 / GPIO13"]
  FLASH["FLASH 键 Pin 0"]

  OLED["0.96 寸 OLED<br/>VCC · GND · SCL · SDA"]
  DHT["DHT11<br/>VCC · DATA · GND"]
  R10["10kΩ 上拉"]
  BUZ["有源蜂鸣器<br/>VCC · GND · I/O"]

  V33 --> OLED
  V33 --> DHT
  V33 --> BUZ
  GND --> OLED
  GND --> DHT
  GND --> BUZ
  D1 -->|"SCL"| OLED
  D2 -->|"SDA"| OLED
  D5 -->|"DATA"| DHT
  R10 --- DHT
  D7 -->|"I/O 低电平触发"| BUZ
  FLASH -->|"报警中按下即消音"| D7
```

### OLED（SSD1306）

| OLED 引脚 | NodeMCU #1 | GPIO | 说明 |
| --- | --- | --- | --- |
| VCC | 3V3 | — | 3.3V 供电 |
| GND | GND | — | 共地 |
| SCL | D1 | GPIO5 | I2C 时钟 |
| SDA | D2 | GPIO4 | I2C 数据 |

### DHT11（4 脚裸传感器）

正面网格朝前时，从左到右编号：

| DHT11 引脚 | 名称 | NodeMCU #1 / 接法 | 说明 |
| --- | --- | --- | --- |
| 1 | VCC | 3V3 | 3.3V 供电 |
| 2 | DATA | D5 / GPIO14 | 单总线数据 |
| 3 | NC | 悬空 | 不要接线 |
| 4 | GND | GND | 共地 |
| 1–2 之间 | 上拉 | 10kΩ 电阻 | 跨接 VCC 与 DATA，电阻两脚分插不同行 |

### 有源蜂鸣器（低电平触发）

| 蜂鸣器引脚 | NodeMCU #1 | GPIO | 说明 |
| --- | --- | --- | --- |
| VCC | 3V3 | — | 3.3V 供电 |
| GND | GND | — | 共地 |
| I/O | D7 | GPIO13 | 默认低电平触发。上电长鸣就把 `main.py` 里的 `BUZ_LOW` 改成 `False` |

### 板载资源（无需外接线）

| 资源 | 引脚 | 用途 |
| --- | --- | --- |
| FLASH 按键 | GPIO0 / `Pin(0)` | 平时短按翻页、番茄钟页长按开始或暂停。报警进行中按下立即消音。上电或复位时不要按住 |
| 蓝色 LED | GPIO2 | 沿用项目 01：湿度过低时闪烁；低电平点亮 |

接线时记住这几条：

- ESP8266 GPIO 为 3.3V。OLED、DHT11 上拉和蜂鸣器都接到 `3V3`。
- 蜂鸣器 `I/O` 接到 `D7`。项目 02 的 02 号板也用 `D7` 驱动蜂鸣器，本项目把同一只蜂鸣器接到 **01 号板**，不再依赖第二块 NodeMCU。
- 裸片 DHT11 必须外接 10kΩ 上拉，详见 [DHT11 速查](../00-common/components/dht11.md)。

项目 01 的 OLED + DHT11 实物接线可继续对照 [项目 01 文档](../01-esp8266-weather-station/README.md) 里的 `schematic.png` 与 `photos/wiring.jpg`，再按上表把蜂鸣器补到 `D7`。

## 4. 量化报警规则与防过拟合审计

盯盘只使用 **已经收盘** 的 K 线。每次拉取 1000 根 15 分钟 K 线后，丢掉最后一根尚未走完的蜡烛，再用收盘价计算 EMA。接口优先走 `data-api.binance.vision`，失败再切 `api.binance.com`。默认监控 `BTCUSDT` 与 `ETHUSDT`，网页里最多可同时盯 30 个币种。

同一币种、同一条规则，对同一根已收盘 K 线最多报警一次；报警后默认再冷却 **60 分钟**。冷却按规则独立计算：多头成型和跌破 `EMA200` 互不影响。持续保持多头排列，或价格一直停在 `EMA200` 下方，都不会重复报警。未收盘的实时价格只用于网页展示。

### 规则一：15 分钟多头成型（边沿触发）

最新已收盘 15 分钟 K 线满足：

```text
EMA20 > EMA60 > EMA200
```

并且 **前一根** 已收盘 15 分钟 K 线还不满足这一排列时，触发一次多头报警。动作包括：01 号板 `bull` 三连短鸣、OLED 显示 `BULL`、Mac 通知、中文语音，以及可选的 Bark 推送。正文会带上收盘价、1 小时趋势标签，以及相对 `EMA20` 的距离。

### 规则二：15 分钟跌破 EMA200（边沿触发）

最新已收盘 15 分钟 K 线满足：

```text
Close < EMA200
```

并且 **前一根** 已收盘 K 线的收盘价仍大于或等于它当时的 `EMA200` 时，触发一次跌破报警。动作包括：01 号板 `bear` 紧急长鸣、OLED 显示 `! ALERT !`、Mac 通知、中文语音，以及可选的 Bark 推送。

### 1 小时趋势标签（不拦截 15 分钟报警）

网页和播报会附加 1 小时背景，不改变上面两条 15 分钟规则：

| 标签 | 含义 |
| --- | --- |
| `1H顺势` | 最新已收盘 1 小时 K 线收盘价高于 1 小时 `EMA200` |
| `1H逆势` | 最新已收盘 1 小时 K 线收盘价低于或等于 1 小时 `EMA200` |
| `1H未知` | 1 小时行情暂时拉取失败 |

多头报警还会给出 15 分钟收盘价相对 `EMA20` 的距离，例如「距EMA20回踩空间 x.xx%」或「低于EMA20 x.xx%」。1 小时结果按币种缓存 5 分钟，避免每 30 秒重复拉 1H K 线。

### 为什么去掉短窗口成交量和实体比例阈值

更早的试验稿曾把「短窗口放量」和「K 线实体占比」写成固定数字，用来过滤 15 分钟信号。这些阈值是对着一小段历史行情手调出来的，换一段样本后，报警次数和漏报都会明显漂移。随后用 **ETH + BTC、连续 58 天** 的样本外区间复查：只保留「已收盘均线排列 / 跌破」这两条边沿规则时，信号定义稳定、可复查；把成交量倍数和实体比例的魔法数字加回去，样本外表现对阈值非常敏感，属于曲线拟合。V6 因此只保留规则一、规则二，以及不拦截报警的 1 小时趋势标签。

这套规则用于桌面提醒，方便回头看盘。它给出的是状态变化通知，复刻时仍需自己判断是否采取行动。

## 5. 软件环境与部署步骤

建议顺序：先让 01 号板跑起 V6 固件并记下局域网 IP，再在 Mac 上安装本机网页，最后在 `http://127.0.0.1:8765` 里填 IP、Gemini Key 和可选 Bark。

### 5.1 把 `code/main.py` 烧录到 NodeMCU #1

1. 01 号板继续使用项目 01 已烧录的 **ESP8266 MicroPython** 固件，以及 `lib/` 里的 `ssd1306` 驱动。
2. 板上保留项目 01 V5.1 的这些文件，文件名不要改：
   - [`net.py`](../01-esp8266-weather-station/code/v5_desk_station/net.py)：Wi-Fi、NTP、室外天气、BTC / ETH、URL 解码 `unq()`
   - [`ui.py`](../01-esp8266-weather-station/code/v5_desk_station/ui.py)：4 页 OLED 绘制
   - [`setup.py`](../01-esp8266-weather-station/code/v5_desk_station/setup.py)：连不上 Wi-Fi 时的 AP 配网门户
   - [`index.html`](../01-esp8266-weather-station/code/v5_desk_station/index.html)：手机局域网总控台
3. 打开本项目的 [`code/main.py`](./code/main.py)，按需修改顶部三处：
   - `DEF_SSID` / `DEF_PASS`：换成自己的 **2.4GHz** Wi-Fi。仓库默认值是占位符 `你的2.4G_WiFi名` / `你的WiFi密码`。保持占位符时，连不上网会开热点 `ESP-Desk-Setup` 配网。
   - `LAT,LON`：换成所在城市的纬度与经度。仓库默认值是北京（`39.9042`，`116.4074`）。
   - 若蜂鸣器一上电就长鸣，把 `BUZ_LOW` 改成 `False`。
4. 在 Thonny 中打开该文件，`文件` → `另存为` → 选择 **MicroPython 设备**，保存为板上的 `main.py`。调试通过后即可上电自启。
5. 连上 Wi-Fi 后，串口或 OLED 会给出局域网地址，形如 `http://192.168.x.x`。记下这个地址，后面填进 Mac 网页的「01 号 IP」。
6. 用同一局域网里的浏览器访问 `http://192.168.x.x/api/status`，应返回带温湿度的 JSON。也可以先请求 `http://192.168.x.x/api/beep`，确认蜂鸣器短响一声。

`main.py` 约 6.8 KB，启动时 `machine.freq(160000000)`，并在每次 `import` 后 `gc.collect()`。主循环放在 `run()` 里，避免顶层字节码过大。HTTP 查询串用 `split("?", 1)` 解析，兼容 ESP8266 MicroPython。

01 号板与本项目相关的局域网接口：

| 方法与路径 | 作用 | 示例 |
| --- | --- | --- |
| `GET /api/status` | 温湿度、行情、番茄钟、是否正在报警、剩余内存 | `http://192.168.x.x/api/status` |
| `GET /api/alarm?on=1&mode=bull&sec=10&msg=ETH%2020%3E60%3E200` | 多头报警，OLED 显示 ASCII 文案 | 由 Mac 网页下发 |
| `GET /api/alarm?on=1&mode=bear&sec=10&msg=ETH%20%3C%20EMA200` | 跌破报警 | 由 Mac 网页下发 |
| `GET /api/alarm?on=0` | 立即消音 | 网页「一键消音」 |
| `GET /api/beep` | 短鸣一声 | 对话里让管家「滴一声」 |
| `GET /api/pomo?start=1` | 开始 / 暂停 / 复位番茄钟 | `pause=1`、`rst=1` |

`msg` 最长 32 个 ASCII 字符，可用 `|` 分成两行。非 ASCII 字符会被替换成 `?`，因为 0.96 寸 OLED 默认字库只覆盖英文。

### 5.2 在 macOS 安装本机网页与 LaunchAgent

本机服务只支持 macOS。需要系统里已有 `python3`。

1. 安装运行依赖（`edge-tts` 可选，不装则自动改用系统 `say`）：

```bash
python3 -m pip install requests google-genai
python3 -m pip install edge-tts
```

2. 把 [`code/mac_ai_butler_web.py`](./code/mac_ai_butler_web.py) 和 [`code/install_mac_butler.sh`](./code/install_mac_butler.sh) 放在同一文件夹。仓库里的安装脚本已带可执行权限；若从别处拷贝后失去权限，先执行：

```bash
chmod +x install_mac_butler.sh
bash install_mac_butler.sh
```

3. 安装脚本会检查 `requests` 与 `google-genai`，必要时尝试安装 `edge-tts`，把程序复制到 `~/ai-butler/`，写入 LaunchAgent `com.maker.ai-butler`，并在桌面生成 `打开AI管家.command`。登录后服务会自动拉起；异常退出时 LaunchAgent 会按 `KeepAlive` 再启动。
4. 若终端里还没有 Gemini Key，脚本会提示输入。输入过程不回显；直接回车也可以，稍后再到网页里填写。
5. 安装成功后浏览器会打开 `http://127.0.0.1:8765`。若服务已加载但页面尚未响应，查看 `~/ai-butler/butler.log`，并确认 8765 端口没有被其他程序占用。

常用管理命令：

```bash
# 查看实时日志
tail -f ~/ai-butler/butler.log

# 停止后台（双击桌面快捷方式或下次登录会再启动）
launchctl bootout gui/$(id -u)/com.maker.ai-butler

# 重新启动后台
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.maker.ai-butler.plist
```

彻底卸载（同时删除已保存的设置、API Key 和日志）：

```bash
launchctl bootout gui/$(id -u)/com.maker.ai-butler
rm -f ~/Library/LaunchAgents/com.maker.ai-butler.plist ~/Desktop/打开AI管家.command
rm -rf ~/ai-butler
```

### 5.3 在网页里完成首次配置

打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)，点右上角 **设置**：

1. **01 号 IP**：填第 5.1 步记下的局域网地址。仓库占位符是 `192.168.1.x`，保存前必须改成开发板的真实地址。Mac 与 NodeMCU 需在同一 Wi-Fi。
2. **Gemini API Key**：粘贴自己的 Key。默认模型为 `gemini-3.5-flash-lite`。Key 只写在本机 `~/ai-butler/butler_config.json`，不要提交到公开仓库。
3. **语音音色**：默认「晓晓 · 温柔女声」。也可选云希、云健、晓伊，或「macOS 系统离线语音」。点 **测试语音播报** 确认能出声。未安装 `edge-tts` 或在线合成失败时，程序会自动改用 `say`。
4. **Bark 推送（可选）**：在 iPhone Bark App 复制设备 Key 或完整推送链接，粘贴到「Bark 推送链接 / Key」，勾选「启用 iPhone 手机推送」，再点 **测试手机推送**。夜间静音时可选择静默推送，或完全不推送。不要把真实 Bark Key 写进仓库或聊天记录。
5. 按需调整默认报警秒数、冷却分钟数、检查间隔、监控币种，以及夜间静音、中文语音开关。保存后配置立即生效。

网页上还可以：

- 查看 01 号板室内温湿度、室外温度和番茄钟，并开始 / 暂停 / 重置。
- 用「测试多头音」「测试跌破音」「一键消音」确认 `D7` 蜂鸣器和 OLED 告警条。
- 在盯盘表查看现价、`EMA20` / `EMA60` / `EMA200` 与状态，手动添加或删除币种。
- 在对话框里用中文提问，例如查询 ETH 的 15 分钟 EMA、开关多头报警、让管家播报或测试 Bark。

配置、报警去重状态和日志都留在 `~/ai-butler/`：`butler_config.json`、`alert_state.json`、`butler.log`。LaunchAgent 重启后，冷却时间和「这根 K 线已经报过」会从 `alert_state.json` 恢复，避免刚开机就把旧信号再响一遍。

## 6. 实战踩坑记录

本次 V6 桌面联调中实际遇到、并已核对过的问题：

1. **ESP8266 软重启时 `MemoryError`，程序起不来**  
   把联网、OLED、HTTP 和报警全写进一个偏大的 `main.py` 后，软重启阶段片上编译器容易把 RAM 用尽。处理：继续复用项目 01 已拆好的 `net.py` / `ui.py`，把主循环收进 `def run()`，让文件顶层只保留常量、引脚初始化和很短的函数定义；本仓库这份 `main.py` 控制在约 **6.8 KB**。每次 `import` 后立刻 `gc.collect()`。若仍报内存错误，先确认板上没有再塞进大段 HTML，网页继续用独立的 `index.html`。

2. **MicroPython ESP8266 没有 `str.partition()`，HTTP 客户端表现为静默断开**  
   早期用 `partition("?")` 拆查询串时，ESP8266 固件会抛出属性错误。HTTP 处理函数若没把异常回成 JSON，Mac 侧 `requests` 只能看到 `RemoteDisconnected`，网页显示 01 号离线。处理：改成 `"?" in p` 再 `p.split("?", 1)`，键值再用 `split("=", 1)`。当前 [`code/main.py`](./code/main.py) 已按此写法解析 `/api/alarm`。

3. **为 7×24 值守做的加固**  
   桌面管家需要长时间挂着，下面几处是针对掉线、内存碎片和日志膨胀补上的：
   - 01 号板所有网络调用走 `safe()`：先回收内存，失败返回 `None`，主循环继续跑温湿度、按键和 HTTP。
   - 主循环每 60 秒 `gc.collect()` 一次；未捕获异常会打印 `FATAL`，等待 3 秒后 `machine.reset()`。`KeyboardInterrupt` 仍向上抛出，方便 Thonny 停下来调试。
   - Mac 端把每根已报警 K 线和冷却时间写入 `alert_state.json`，进程被 LaunchAgent 拉起后继续去重。
   - `butler.log` 超过 **2 MB** 时原地裁剪，只保留末尾约 512 KB，并丢掉被截断的半行，避免日志把磁盘慢慢写满。

另外几条和本项目直接相关、前面项目已经写过的提醒：

- ESP8266 只连 2.4GHz Wi-Fi。Mac 与 01 号板必须在同一局域网，网页才能访问 `/api/status` 和 `/api/alarm`。
- 蜂鸣器若一上电就长鸣，把 `BUZ_LOW` 改成 `False`。报警节奏不对时，先在网页点「测试多头音 / 测试跌破音」。
- 板上 `main.py` 正在运行时，Thonny 可能打不开设备文件列表。先 Stop 或按 RST，等 Shell 出现 `>>>` 再传文件。
- Bark Key、Gemini API Key、Wi-Fi 密码都只留在自己的设备和本机配置里。公开仓库中的源码使用占位符。

更多通用说明见 [通用排错指南](../00-common/troubleshooting.md)、[NodeMCU 引脚速查](../00-common/boards/esp8266-nodemcu.md)、[OLED 速查](../00-common/components/oled-ssd1306.md)、[DHT11 速查](../00-common/components/dht11.md)、[MicroPython 调试速查](../00-common/micropython-cheatsheet.md)，以及 [项目 01 文档](../01-esp8266-weather-station/README.md)。
