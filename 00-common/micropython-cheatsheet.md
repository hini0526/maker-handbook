# MicroPython 调试速查（Thonny + ESP8266）

下面命令在 Thonny 底部 **Shell / REPL** 中输入，提示符为 `>>>`。先在 Thonny 里把解释器选成 **MicroPython (ESP8266)**，并选对串口。

上电或按 RST 时闪一下红色乱码是正常的：Bootloader 用 74880 波特率，Thonny 用 115200。详见 [通用排错指南](./troubleshooting.md)。

## 常用 REPL 命令

### 看剩余内存

```python
import gc
gc.collect()
print(gc.mem_free())
```

ESP8266 可用 RAM 大约 30 KB。运行网页或大脚本前先 `gc.collect()`。数字突然掉到几千字节时，优先怀疑把 HTML 写进了 `.py`，或单文件过大。

### 列出板上文件

```python
import os
print(os.listdir())
```

根目录常见文件：`boot.py`、`main.py`、`lib/`、`index.html`。V5.1 还应看到 `net.py`、`ui.py`、`setup.py`。

若 `main.py` 正在运行，Thonny 可能打不开 MicroPython 设备文件列表。先点红色 **Stop** 或按 `Ctrl+C`；停不下来时按 **RST** 再点 Stop，等 Shell 出现 `>>>` 后再列出文件。

### 删除会开机自启的 main.py

调试阶段如果旧程序死循环，Thonny 可能停不下来。先删掉板上的 `main.py`：

```python
import os
os.remove("main.py")
print(os.listdir())
```

确认新程序稳定后，再把目标文件另存为板上的 `main.py`。

### 扫描 I2C 设备

```python
from machine import Pin, SoftI2C
i2c = SoftI2C(scl=Pin(5), sda=Pin(4), freq=400000)
print(i2c.scan())
print([hex(d) for d in i2c.scan()])
```

OLED 常见结果是 `[60]` 或 `['0x3c']`。空列表表示没扫到设备，先查接线。引脚约定见 [OLED 速查卡](./components/oled-ssd1306.md)。

### 查看或设置主频

```python
import machine
print(machine.freq())       # 当前主频，单位 Hz
machine.freq(160000000)     # 解锁 160MHz
print(machine.freq())
```

默认常见为 `80000000`。V5.1 启动时会切到 `160000000`。

### 软件复位

```python
import machine
machine.reset()
```

这会重启开发板，效果接近按一下 RST。复位后 REPL 会重新出现启动信息。

### Wi-Fi 状态排查

```python
import network
sta = network.WLAN(network.STA_IF)
sta.active(True)
print("connected:", sta.isconnected())
print("status:", sta.status())
print("ifconfig:", sta.ifconfig())
```

- `isconnected()` 为 `True` 时，`ifconfig()[0]` 是局域网地址，形如 `192.168.x.x`。
- ESP8266 **只支持 2.4GHz**。连不上时先确认 SSID 不是纯 5GHz。
- 需要重新连接时：

```python
sta.disconnect()
sta.connect("你的2.4G_WiFi名", "你的WiFi密码")
```

仓库源码里的 Wi-Fi 名称和密码都是占位符，不要把真实账号写进公开文档或提交记录。

扫描附近热点：

```python
print(sta.scan())
```

## 硬复位恢复串口

Thonny 提示 `TimeoutError: Backend did not respond in time` 或 `Could not interrupt current process` 时，串口多半被板上旧死循环占住。按下面顺序恢复：

1. 拔掉 USB，或按板上 **RST** 做硬复位。
2. 重新插上 USB，在 Thonny 中确认端口仍是这块 NodeMCU。
3. 连续点击红色 **Stop/Restart**，直到 Shell 出现 `>>>`。
4. 若 `main.py` 仍会开机自启并再次卡死：在出现 `>>>` 后立刻执行 `import os; os.remove("main.py")`。
5. 仍无响应：换一根能传数据的 Micro-USB 线，并避免使用只能充电的线。供电不足也会导致反复重启。

恢复后先 `os.listdir()` 看板上还剩哪些文件，再重新上传目标版本。

## 相关速查

- [通用排错指南](./troubleshooting.md)
- [NodeMCU ESP8266 引脚速查](./boards/esp8266-nodemcu.md)
- [0.96 寸 OLED SSD1306](./components/oled-ssd1306.md)
- [项目 01：室内外联网气象站](../01-esp8266-weather-station/README.md)
- [项目 02：双 NodeMCU 局域网桌面物理智能管家](../02-dual-nodemcu-desktop-manager/README.md)
