# 通用排错指南

以下条目来自实际搭建中反复遇到的问题，优先按现象对照排查。

## 1. 裸片 DHT11 必须外接上拉电阻

4 脚裸传感器没有板载上拉。DATA 线需要在 **VCC 与 DATA** 之间跨接 **4.7kΩ–10kΩ** 电阻。

- 电阻两端必须插在面包板的**不同行**。
- 切勿把电阻两脚插进同一行，否则会把 VCC 与 DATA 短路。
- 3 脚模块通常已带上拉，一般不必再外接。详见 [DHT11 速查卡](./components/dht11.md)。

未接上拉时，常见现象是读数失败、`OSError`，或 OLED 显示 `DHT11 Error!`。

## 2. ESP8266 上电 / 复位时 Thonny Shell 闪红色乱码

ESP8266 的 Bootloader 固定以 **74880** 波特率打印启动信息，而 Thonny 默认使用 **115200**。开机或按 RST 时闪一下红色乱码属于正常现象。

若乱码持续刷屏并反复重启：

1. 按一下板上的 **RST**。
2. 在 Thonny 中点击红色 **Stop**，重新连接串口。
3. 检查 USB 线与供电是否稳定。供电不足也会导致反复重启。

## 3. ESP8266 仅支持 2.4GHz Wi-Fi

ESP8266 只能连接 **2.4GHz** Wi-Fi，无法加入 5GHz 网络。路由器若把 2.4GHz / 5GHz 合成同一 SSID，请确认设备实际连上的是 2.4GHz。

开机或按 RST 时不要按住 **FLASH** 键。FLASH 会把 GPIO0 拉低，芯片会进入下载模式，正常程序不会运行。

## 4. 3.3V 系统保护

ESP8266 的 GPIO 为 **3.3V** 电平。DHT11 上拉和 OLED 供电请统一接到 **3.3V**，避免 5V 倒灌损坏芯片。

NodeMCU 板上虽有 `VIN` / `5V` 脚，外设信号与上拉仍应使用 `3V3`。

## 5. ESP8266 `MemoryError: memory allocation failed`

- **现象**：运行带网页的程序时，Thonny 报 `MemoryError: memory allocation failed`，脚本起不来。
- **根因**：ESP8266 可用 RAM 仅约 30 KB。把大段 HTML 写死在 `.py` 变量里，再用 Thonny `%Run -c` 做内存编译，会直接把内存用尽。
- **解法**：把网页独立保存为板子 Flash 中的 `index.html`。发送页面时按 256 字节流式读取，并配合 `gc.collect()` 回收内存。项目 01 的 V4 即按此方式部署 `v4_web_dashboard.py` 与 `index.html`。

## 6. 网页壳子能打开，但 `/api/status` 一直卡在 `--` / `读取中`

- **现象**：手机能打开面板页面，室内温湿度却一直显示 `--`，状态停在 `读取中`。
- **根因**：Chrome 请求头大约 400–600 字节。若服务端只 `recv(256)`，请求头还没读完就回包并 `close()`，ESP8266 的 lwIP 在接收缓冲区非空时会发送 `TCP RST`，浏览器随即掐断 `fetch()`。
- **解法**：循环读取请求头，直到出现 `\r\n\r\n`；JSON 与 HTML 响应都加上 `Content-Length`，让浏览器知道正文何时结束。

## 7. 浏览器自动请求 `/favicon.ico` 拖慢并发

- **现象**：面板偶发打不开，或接口响应明显变慢。浏览器还会额外请求 `/favicon.ico`。
- **根因**：ESP8266 同时能处理的连接很少。页面请求和自动发出的图标请求叠在一起时，监听队列容易被占满。
- **解法**：将 `srv.listen(5)` 调大；对 `/favicon` 直接秒回 `HTTP/1.0 204 No Content`，避免再去读不存在的图标文件。

## 8. Thonny 报错 `TimeoutError: Backend did not respond in time` / `Could not interrupt current process`

- **现象**：Thonny 无法停止当前脚本，提示 `TimeoutError: Backend did not respond in time` 或 `Could not interrupt current process`。
- **根因**：串口被板子上仍在跑的旧死循环占住，Thonny 发不出中断。
- **解法**：拔插 USB，或按 **RST** 做硬复位，然后多次点击 **Stop/Restart**，直到 Shell 出现 `>>>`。调试阶段建议先删除会开机自启的 `main.py`，确认新程序稳定后再写回。

## 9. ESP8266 单文件大于约 10 KB，编译阶段直接报 `MemoryError:`

- **现象**：V5 / V5.1 把全部功能写进一个超过约 10 KB 的 `.py` 后，编译阶段直接报 `MemoryError:`。即便跳过 Thonny `%Run -c`，改为直接 `import`，同样会在编译时爆内存。
- **根因**：MicroPython 片上 AST 编译器会一次把整份文件的语法树放进约 30 KB RAM。文件一大，还没开始跑主循环，内存就已经用尽。
- **解法**：按职责拆成多个 3–5 KB 小模块，例如 `net.py`、`ui.py`、`setup.py` 与主程序。每次 `import` 后立即 `gc.collect()`。AP 配网做成仅在断网时按需加载 `setup.py`。项目 01 的 V5.1 按此方式部署 `v5_desk_station/` 下 5 个文件；实测满功能运行时仍剩余 **16.8 KB Free RAM**。

## 10. ESP8266 性能优化四件套

V5.1 在满功能桌面工作站上同时用了下面四项，用来稳住刷新、联网和剩余内存：

1. **160MHz 满血主频**：启动时执行 `machine.freq(160000000)`，解锁 ESP8266 的 160MHz 主频。
2. **OLED 脏标记按需重绘**：只有温湿度、时间、页面、番茄钟等状态变化时才刷新屏幕，减少无必要的 SoftI2C 全屏刷新。
3. **HTTP 与 Wi-Fi 自愈**：主循环每轮最多排空 3 个并发 HTTP 连接；每 30 秒做一次非阻塞 Wi-Fi 断线自愈。
4. **行情走纯 HTTP，并收紧超时**：BTC / ETH 使用 `data-api.binance.vision`，失败再切 `www.okx.com` 主备；走 80 端口纯 HTTP，避免 HTTPS / TLS 吃光内存，超时收到 3 秒。

## 11. iPhone Bark 推送避坑

- **纯 HTTP**：`http://api.day.app` 支持 80 端口的纯 HTTP。填写推送地址时，把 Bark 默认的 `https://` 改成 `http://`。ESP8266 侧只接受以 `http://` 开头的地址。
- **路径段，不是查询参数**：Bark 读取的是路径 `/Key/标题/正文`。把实时温湿度拼进路径，通知正文才会显示当前温度和湿度。使用 `?msg=` 这类查询参数时，正文不会按预期出现在通知里。
- **示例格式**：`http://api.day.app/你的Key/ESP8266_Dry_Alert`。把 `你的Key` 换成 Bark App 里显示的设备 Key。

## 12. 新 ESP8266 板载 FM25Q32，烧录后红色乱码并反复重启

- **现象**：新 NodeMCU 烧录 MicroPython 后，Thonny 持续刷红色乱码并反复重启。串口启动信息里能看到 `Manufacturer: d8` / `Device: 4016`。
- **根因**：这块板的 Flash 芯片是 FM25Q32，容量 4MB。默认烧录参数与该芯片不匹配时，固件无法正常启动。
- **解法**：在 Thonny 安装固件界面打开 **Show install options**，将 `Flash mode` 设为 `dout`，`Flash size` 设为 `detect`，再重新安装。项目 02 的双板调试中核对过这一组参数。

## 13. 两块 CP2102 NodeMCU 同时插入 macOS，Thonny 转圈

- **现象**：两块 CP2102 NodeMCU 同时插上 Mac 后，串口驱动卡住，Thonny 出现彩虹圈，无法稳定连接。
- **根因**：两路 USB 转串口同时枚举时，macOS 侧容易卡住。
- **解法**：烧录和调试时电脑只连接当前这块板，另一块改用充电器供电。换板前先在 Thonny 中断开，再拔插 USB。

## 14. 电机启动后 USB 掉电，报 `[Errno 6] Device not configured`

- **现象**：风扇或舵机一开始转，NodeMCU 掉电重启，Thonny 提示 `[Errno 6] Device not configured`。
- **根因**：电机从 NodeMCU `VIN` 取电，启动电流把 USB 供电拉垮。
- **解法**：电机 5V 改由外部 USB 转 TTL 模块或 5V/2A 充电器提供；拔掉 `VIN` 到 5V 轨的跳线；外部电源地与 NodeMCU `GND` 共地。逻辑器件仍使用 `3V3`。项目 02 的风扇执行站按此方式供电。

## 15. `main.py` 运行中，Thonny 无法打开 MicroPython 设备文件列表

- **现象**：板上 `main.py` 正在跑时，Thonny 打不开设备文件列表，也无法另存新文件。
- **根因**：主循环占住了解释器，Thonny 发不出文件操作请求。
- **解法**：先点红色 **Stop** 或按 `Ctrl+C`。停不下来时按板上 **RST**，再点 Stop，等 Shell 出现 `>>>` 后再操作文件。详见 [MicroPython 调试速查](./micropython-cheatsheet.md)。

## 相关速查

- [NodeMCU ESP8266 引脚速查](./boards/esp8266-nodemcu.md)
- [DHT11 引脚与接线](./components/dht11.md)
- [0.96 寸 OLED SSD1306](./components/oled-ssd1306.md)
- [面包板与电阻色环](./breadboard-and-resistors.md)
- [MicroPython 调试速查](./micropython-cheatsheet.md)
- [项目 02：双 NodeMCU 局域网桌面物理智能管家](../02-dual-nodemcu-desktop-manager/README.md)
