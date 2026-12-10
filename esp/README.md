# ESP32-S3 蓝牙代理（主仓库 `esp/` 目录）

把一块 ESP32-S3 刷成 **BLE 网关**，替掉宿主机上那颗不靠谱的 USB 蓝牙适配器，
让九牧智能马桶可以放进卫生间吊顶、远离主机，依然能远程读写。

主项目：[`jomoo-zd6260-gatttool-web`](https://github.com/olivvvver/jomoo-zd6260-gatttool-web)——
本目录是它的 `esp/` 子目录，协议逆向、守护服务与手机控制面板都在上一级（`../src`、`../web`、`../docs`）。

> **这是并列的第二条路线。** 主路线是「USB 蓝牙适配器 + gatttool 裸 HCI」，
> 本目录是「ESP32 + ESPHome 蓝牙代理」。两者可以并存，也可以只用其一。
>
> 本目录原先是一个独立仓库 `jomoo-zd6260-esp`，**已废弃、不再单独维护**，
> 内容与提交历史全部并入主仓库此处。

---

## 为什么需要这个

主项目原来用一颗 **CSR 4.0 仿制芯片**（`0a12:0001`）的 USB 蓝牙适配器连马桶。
两个绕不过去的问题：

**① 芯片本身有 bug**
BlueZ 5.72 的 LE accept-list 路径在这颗芯片上失效，`Device1.Connect()` 会静默超时，
`btmon` 里连 `LE Create Connection` 指令都不发。只能退回裸 HCI 的 `gatttool`。

**② 信号连不上**
实测把卫生间门关上后，马桶的广播包一个都收不到（`btmon` 抓 16 秒 / 1372 包，
周边扫到 12+ 设备，唯独没有马桶）。RSSI 只有 **-70 dBm** 左右，门一关就断。

**ESP32 方案解决的是第二个问题**：把网关放到**马桶正上方**，距离缩短到 1~2 米，
信号不再是瓶颈。

---

## 硬件

| 项 | 型号 | 说明 |
|---|---|---|
| 主控 | ESP32-S3（N16R8） | 双核 Xtensa LX7，16MB Flash + 8MB PSRAM |
| 无线 | BLE 5.0 + WiFi 4 | **必须是 BLE 5.0**，且要支持主动连接 |
| 天线 | **外接 IPEX 天线** | 装在铝扣板里，必须外接，见下方 |
| 价格 | 约 ¥26 | 嘉顺 ESP32-S3 开发板 N16R8 已焊针 |

### ⚠️ 铝扣板必须外接天线

**铝扣板是金属，会屏蔽射频。** 吊顶夹层就是个小法拉第笼。

| 安装位置 | 板载陶瓷天线够用吗 |
|---|---|
| 铝扣板**下方**（卫生间里能看到） | ✅ 够用 |
| 铝扣板**上方**（吊顶夹层里） | ❌ **必须外接 IPEX 天线** |

买板子时选「**天线电阻改好 + 带天线**」的套餐，意思是卖家已经把
天线选择电阻挪到 IPEX 侧。收货时确认一句：

> 「天线电阻改好是指改到 IPEX 外接天线口了吗？我要外接天线用。」

天线从铝扣板缝隙里伸出来即可，2.4G 小棒状天线就够。

### 两个 Type-C 口，别插错

ESP32-S3 开发板有**两个 Type-C**：

| 口 | 丝印 | 内部连接 | 设备名 | 用途 |
|---|---|---|---|---|
| 左 | `UART` | CH340/CP2102 串口芯片 | `/dev/ttyUSB0` | ✅ **刷机用这个** |
| 右 | 无 | S3 原生 USB（GPIO19/20） | `/dev/ttyACM0` | 能用，但偶尔进不了下载模式 |

---

## 快速开始

```bash
git clone https://github.com/olivvvver/jomoo-zd6260-gatttool-web.git
cd jomoo-zd6260-gatttool-web/esp
```

### 1. 插线验证

插 **UART** 口，然后：

```bash
ls /dev/ttyUSB*
# 期望 /dev/ttyUSB0
```

**看不到设备，先换线。** 很多 Type-C 线是**只充电线**，里面没有 D+/D- 信号线。

| 现象 | 原因 | 处理 |
|---|---|---|
| `dmesg` 完全没动静 | 充电线 | 换一根能传数据的 |
| `unable to enumerate USB device` | 供电不足 | 换主机后置口，别用 HUB |
| 有设备但打不开 | 不在 `dialout` 组 | `sudo usermod -aG dialout $USER` 后注销重登 |

### 2. 装 ESPHome

```bash
mkdir -p /var/tmp/pip-build
TMPDIR=/var/tmp/pip-build pip install --no-cache-dir esphome
```

> **`TMPDIR` 不能省。** 见下方[踩坑记录](#踩坑记录)第 1 条。

本机已经装好（独立 venv，不污染系统 Python），直接用包装脚本：

```bash
./tools/esphome.sh version
# Version: 2026.11.2
```

### 3. 填 WiFi

```bash
cp secrets.example.yaml secrets.yaml
```

编辑 `secrets.yaml`：

```yaml
wifi_ssid: "你家WiFi名"
wifi_password: "你家WiFi密码"
api_key: "..."            # 已生成，不用动
ota_password: "..."       # 至少 8 位
ap_password: "..."        # 至少 8 位
```

**ESP32-S3 只支持 2.4G WiFi，不支持 5G。** 双频合一的路由器没问题；
分开 SSID 的要连 2.4G 那个。

`secrets.yaml` 已被 `.gitignore` 排除。

### 4. 首次刷机（USB）

```bash
./tools/esphome.sh run jomoo-proxy.yaml --device /dev/ttyUSB0
```

**第一次会很久（20~40 分钟）**：下载 ESP-IDF 工具链+框架（约 94MB），然后全量编译。
`Compiling...` 长时间不动是正常的，别中断。

进不了下载模式就手动强制：

> 按住 `BOOT` → 点一下 `RST` → 松开 `BOOT` → 立刻重跑命令

### 5. 之后不用插线

刷完板子已连上 WiFi，以后：

```bash
./tools/esphome.sh run jomoo-proxy.yaml
```

自动通过 mDNS 找到 `jomoo-proxy.local` 走 **OTA**。

**这就是能把板子先塞进吊顶再慢慢调的原因。**

---

## 验证

### 串口日志

```
[wifi] Connected to WiFi
[wifi] Got IP: 192.168.x.x
[bluetooth_proxy] BLE proxy is enabled
```

### 网页

`http://jomoo-proxy.local/`

### 确认代理真能建立连接

宿主机上：

```bash
pip install bleak-esphome
```

然后用标准 bleak 接口去扫/连马桶 —— 这步属于主项目的后续开发。

---

## 配置要点

### `bluetooth_proxy: active: true` 不能漏

```yaml
bluetooth_proxy:
  active: true        # ← 默认 false！
  cache_services: true
```

| 设置 | 能力 |
|---|---|
| `active: false`（默认） | 只能被动收广播，**不能建立 GATT 连接** |
| `active: true` | 能主动连接、读特征、写指令 |

发控制指令必须 `true`。

### `api.reboot_timeout: 0s`

代理要长期在线，不能被 API 超时踢着重启。

### 板载 RGB 灯（GPIO38）

`chipset: ws2812` 是猜的 —— 嘉顺这块板的 LED 型号没有官方确认。
刷完如果灯不亮或颜色乱闪，依次试 `sk6812` / `ws2812b`；
都不行就删掉整个 `light:` 段，**不影响代理功能**。

---

## 踩坑记录

### 1. `/tmp` 只有 10MB，pip 报错极具误导性

```
ERROR: Could not install packages due to an OSError: [Errno 28] 设备上没有空间
ERROR: Failed to build 'crcmod' when installing build dependencies for crcmod
```

**看起来像 crcmod 编译失败，其实是磁盘满。**
本机 `/` 有 89G 空闲，但 `/tmp` 是 **10MB tmpfs**，pip 解压 wheel 瞬间写满。

```bash
mkdir -p /var/tmp/pip-build
TMPDIR=/var/tmp/pip-build pip install --no-cache-dir esphome
```

`esphome compile` 同理，必须带 `TMPDIR`。`tools/esphome.sh` 已内置。

### 2. `api_key` 不能用全零

```
The all-zeros key is reserved and provides no protection
```

```bash
openssl rand -base64 32
# 或 esphome generate-api-key
```

### 3. 密码占位符太短会被拒

```
WPA password must be at least 8 characters long.
```

写模板时占位符要么 ≥8 位，要么这句话会一直挡住 `esphome config`。

### 4. `esp32_rmt_led_strip` 必须显式指定 chipset

```
Must contain exactly one of chipset, bit0_high.
```

必须写 `chipset: ws2812`（或 sk6812 / ws2812b）。

### 5. 装 esphome 会降级 bleak

esphome 的 `aioesphomeapi` 依赖 `bleak<4`，会把 `bleak 3.1.0` 降到 `3.0.2`。
主项目 [`../src/protocol.py`](../src/protocol.py) 用的 `BleakScanner` / `BleakClient` 不受影响（已实测）。

顺带：bleak 3.x **没有 `__version__` 属性**，要查版本用：

```python
import importlib.metadata as m
print(m.version('bleak'))
```

### 6. 首次编译真的很久

本项目实测（i3-9100T / 4 核）：下载工具链 ~6 分钟 + 编译 ~30 分钟。
看进度：

```bash
find .esphome/build/jomoo-proxy/build -newermt '-2 minutes' -type f | wc -l
```

数字持续 >0 就是在正常跑。

---

## 目录结构

```
.
├── jomoo-proxy.yaml      # ESPHome 主配置
├── secrets.example.yaml  # 配置模板（可公开）
├── secrets.yaml          # 真实密码（gitignore）
├── tools/
│   └── esphome.sh        # esphome 包装脚本（处理 venv + TMPDIR）
└── docs/
    └── 刷机指南.md        # 更详细的图文步骤
```

---

## 与主项目的关系

| | 主项目（gatttool） | 本目录（ESPHome） |
|---|---|---|
| 连接方式 | USB 蓝牙适配器 + gatttool 裸 HCI | ESP32 BLE 代理 |
| 主机需在附近 | 是（门一关就断） | 否 |
| 需要 ESP32 | 否 | 是 |
| 主要解决 | 协议逆向、远程控制面板 | 信号距离、稳定性 |
| 依赖 | CSR 适配器 | ESP32-S3 |

两者共用同一套 **F3F4 私有协议**，协议细节见上级目录的 [`docs/`](../docs/)。

---

## License

MIT
