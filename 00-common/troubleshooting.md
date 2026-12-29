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
