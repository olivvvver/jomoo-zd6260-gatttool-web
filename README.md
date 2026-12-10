# JOMOO ZD6260 智能马桶 · BLE 本地控制与远程访问

把九牧 ZD6260（I30pro）智能马桶从「只能用小程序的云端」变成**完全本地、可远程、可编程**的设备。

不经过九牧云、不需要小程序、不需要 Home Assistant。协议来自「九牧智联」小程序反编译逆向。

> ⚠️ **第三方非官方项目。** 涉及水/电，冲水、翻盖、清洗等动作请自行评估风险；可能导致设备保修失效。
> 默认只开放**小冲**和**停止**两个动作，其余动作需显式开启。

---

## 目录

- [它能做什么](#它能做什么)
- [架构](#架构)
- [快速开始](#快速开始)
- [协议速查](#协议速查)
- [踩坑记录（重点）](#踩坑记录重点)
- [硬件选择与信号问题](#硬件选择与信号问题)
- [API](#api)
- [故障排查](#故障排查)
- [目录结构](#目录结构)
- [深入文档](#深入文档)

---

## 深入文档

仓库里的 `docs/` 按阅读顺序编号，**建议从 01 开始**：

| 文档 | 内容 |
|---|---|
| [`docs/01-协议研究报告.md`](docs/01-协议研究报告.md) | 协议全解 + 接入方案，最全面的一份 |
| [`docs/02-下行协议.md`](docs/02-下行协议.md) | 手机→马桶指令，逐字节对照（含实测 hex） |
| [`docs/03-上行协议.md`](docs/03-上行协议.md) | 马桶→手机状态上报，逐字段解码 |
| [`docs/04-部署指南-LinuxMint.md`](docs/04-部署指南-LinuxMint.md) | 在 Linux Mint 上从零跑通的完整步骤 |
| [`docs/05-远程控制说明.md`](docs/05-远程控制说明.md) | 远程访问部署与日常运维 |
| [`docs/06-HA集成说明.md`](docs/06-HA集成说明.md) | Home Assistant 集成细节 |

---

## 它能做什么

| 能力 | 说明 |
|---|---|
| **读状态** | 20 项参数：工作状态、着座、盖板/座圈、水温/座温/风温、水压、喷嘴位置、滤芯剩余、故障码等 |
| **发指令** | 小冲、停止（默认）；大冲、开盖、关盖、臀洗、妇洗、暖风等需 `JOMOO_ALLOW_ALL=1` |
| **远程访问** | 公网 IPv6 + HTTPS + Bearer Token，手机浏览器直接控制 |
| **安全兜底** | 下发动作前必先读状态快照，读不到就拒绝执行 |
| **数据时效提示** | 页面按数据年龄分级警告，避免把缓存当实时 |

**不支持**：配网、固件升级、绑定账号等厂商云功能。

---

## 架构

```
┌─────────────┐   HTTPS/8443    ┌──────────────────┐   gatttool    ┌──────────┐
│  手机浏览器  │ ──────────────► │    src/daemon.py │ ────────────► │ 马桶 BLE │
│ remote.html │ ◄────────────── │  (Docker 容器)   │ ◄──────────── │ ZD6260   │
└─────────────┘   JSON + Token  └──────────────────┘   通知帧      └──────────┘
                                        │
                                        │ 原始 HCI socket
                                        ▼
                                  ┌──────────┐
                                  │  hci0    │  USB 蓝牙适配器
                                  └──────────┘
```

**为什么用 gatttool 而不是 bleak / bluetoothctl？**
见下方[踩坑记录 #3](#3-csr-40-仿制芯片bleak--bluetoothctl-连不上)。

> 📡 **还有第二条路线**：用一块 ESP32 放进卫生间做 BLE 代理，主机经 WiFi 转发 GATT 连接。
> 配置、刷机指南与踩坑记录都在本仓库的 [`esp/`](esp/) 目录。
> 不用 ESP32 时它完全不参与，两者是**并列选项**而非依赖关系。

---

## 快速开始

### 1. 前置条件

- Linux 主机（本项目在 Linux Mint 22.3 / 内核 6.14 上验证）
- 一个**能连 BLE 外设**的蓝牙适配器（见[硬件选择](#硬件选择与信号问题)）
- Python 3.9+ 或 Docker
- 知道马桶的 BLE MAC（用 `hcitool lescan` 或手机 App「nRF Connect」扫）

### 2. 配置

```bash
git clone https://github.com/olivvvver/jomoo-zd6260-gatttool-web.git
cd jomoo-zd6260-gatttool-web
cp .env.example .env
```

编辑 `.env`，**必填**马桶 MAC：

```ini
JOMOO_ADDR=AA:BB:CC:DD:EE:FF
JOMOO_ALLOW_ALL=0
JOMOO_PORT=8443
```

### 3. Docker 部署（推荐）

```bash
docker compose -f deploy/docker-compose.yml build
docker compose -f deploy/docker-compose.yml up -d
docker compose -f deploy/docker-compose.yml logs -f
```

首次启动会自动生成自签证书和访问令牌，日志里会打印令牌。

> compose 文件的构建上下文指向仓库根（`context: ..`），所以 `COPY src/` 才找得到文件。
> 别在 `deploy/` 目录里单独 `docker build .`。

### 4. 或者裸机部署

```bash
# 需要 root（gatttool 要开原始 HCI socket）
sudo python3 src/daemon.py --host :: --port 8443
```

systemd 方式见 `deploy/jomoo-daemon.service`（**记得把里面的 `/path/to/` 改成实际路径**）。

### 5. 访问

```bash
./tools/address.sh          # 自动打印当前 IPv6 地址 + 令牌
```

浏览器打开 `https://[你的IPv6]:8443/`，输入令牌即可。

**自签证书**首次访问会提示不安全 → 选择「继续前往」。

---

## 协议速查

### 帧格式

```
F3 F4 | LEN | SRC | DST | CMD | DATA... | SUM | FC
```

- `LEN` = 从 `LEN` 到 `DATA` 末尾的字节数
- `SUM` = `sum(bytes[2 : len-2]) & 0xFF`
- `FC` = 固定 `0xFC`

### 地址

| 名称 | 值 |
|---|---|
| 手机/BLE 中心 | `0x92` |
| 马桶 | `0x21` |
| 广播 | `0x00` |

### 常用帧

| 用途 | 帧 |
|---|---|
| 查询状态 | `F3 F4 08 92 00 E2 00 00 00 00 7C FC` |
| 查询滤芯 | 见 `src/protocol.py` 的 `QUERY_FILTER` |
| 小冲 | `F3 F4 0F 92 21 0F 2A 52 B2 30 00 10 ...`（19 字节，携带全量参数） |

动作帧必须携带**当前全量参数**，所以下发前必须先读状态——这就是安全兜底的由来。

### 上行帧类型

| CMD | 含义 |
|---|---|
| `E2` | 基础状态 |
| `E9` | 温度/夜灯类设置 |
| `EA` | 喷嘴位置/宽幅 |
| `FA` | 全量参数快照（**最关键**） |
| `E7` | 状态变更回显 |

`FA` 帧的 `f[10]` 字节是动作位图：bit0=大冲、bit2=小冲、bit3=停止。

详见 [`docs/03-上行协议.md`](docs/03-上行协议.md) / [`docs/02-下行协议.md`](docs/02-下行协议.md)。

---

## 踩坑记录（重点）

这一节是整份文档最值钱的部分。每一个坑都是真实撞过的。

### 1. 蓝牙 rfkill 软阻塞：开机自愈失败

**现象**：`rfkill list` 显示 `Soft blocked: yes`，`Powered: no`，`bluetoothctl power on` 也起不来。

**根因**：`/var/lib/systemd/rfkill/<device-id>` 这个状态文件被持久化成了 `1`，systemd-rfkill 每次开机都会按它恢复软阻塞，**覆盖了 `main.conf` 里的 `AutoEnable=true`**。

**解决**：
```bash
sudo rfkill unblock bluetooth
sudo rm /var/lib/systemd/rfkill/pci-0000:00:14.0-usb-0:7:1.0:bluetooth
sudo systemctl restart bluetooth
```

> 那个状态文件删掉后会重新生成为 `0`，问题才算彻底解决。

### 2. `sudo -S` 在受限沙箱里永远认证失败

**现象**：`echo '密码' | sudo -S command` 无论密码对错都返回「对不起，请重试」。

**根因**：不是密码问题。受限环境（容器 / 沙箱）里 PAM 无法正常认证，`/etc/sudo.conf` 属主可能都不对。

**解决**：这类环境里只能：
- 用真正的终端执行，或
- 检查 `/etc/sudo.conf` 和 `/etc/sudoers` 的属主是否为 `root:root` 且权限 `0440`

### 3. CSR 4.0 仿制芯片：bleak / bluetoothctl 连不上

**这是本项目最大的坑。**

**现象**：
- `bleak`、`bluetoothctl connect`、任何走 BlueZ D-Bus 的方式，连接 BLE 外设时**静默超时 15~30 秒**，没有任何错误信息
- `bluetoothctl` 只吐一句 `remove_accept_list_complete() Invalid Parameters (0x0d)`

**排查过程**：
```bash
sudo btmon -w /tmp/log.btsnoop     # 抓 HCI 层
# 同时另开终端：bluetoothctl --timeout 20 connect XX:XX:XX:XX:XX:XX
```

btmon 日志里**完全没有 `LE Create Connection` 命令**，也没有 `MGMT Command: Connect Device`。说明 BlueZ 在**下发连接命令之前**就失败了。

**根因**：这颗 `0a12:0001` 的 CSR 4.0 仿制芯片，在 BlueZ 5.72 的 **LE accept-list 路径**上有缺陷。BlueZ 试图先设置 accept list 再连接，芯片返回 `Invalid Parameters`，BlueZ 就放弃了。

**验证**：
```bash
sudo hcitool lecc AA:BB:CC:DD:EE:FF
# 一次就连上：Connection handle 70
```

`hcitool lecc` 走的是**原始 HCI**，不走 accept-list，所以能成。

**解决方案：绕开 BlueZ，用 gatttool 裸 HCI 通道**

```python
# 核心思路：喂命令给 gatttool 交互模式，从输出里正则抓通知帧
NOTIFY_RE = re.compile(r"Notification handle = 0x0013 value: ([0-9a-f ]+)")

script = [
    (8, "connect"),
    (1, "char-write-req 0x0014 0100"),          # 开 CCCD 通知
    (1, "char-write-cmd 0x0013 <frame-hex>"),   # 发查询
    (3, "exit"),
]
```

**GATT 句柄表**（ZD6260 实测）：

| 句柄 | 用途 |
|---|---|
| `0x0013` | FFE1 value（读写 + 通知） |
| `0x0014` | FFE1 的 CCCD（写 `0100` 开通知） |

**代价**：gatttool 需要 **root**（原始 HCI socket），所以 Docker 要 `privileged: true`。

### 4. Docker 里访问宿主机蓝牙

**必须**同时满足：

```yaml
privileged: true        # gatttool 要开原始 HCI socket
network_mode: host      # bridge 模式下 HCI / D-Bus 路径容易出问题
```

**容器选型坑**：
- Alpine 的 `bluez-deprecated` **不含 gatttool**
- Debian bookworm 需要装 `bluez-test-tools`

```dockerfile
FROM debian:bookworm-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends \
      bluez bluez-test-tools python3 ca-certificates
```

### 5. 令牌每次重启都变

**现象**：容器重启后旧令牌失效，手机要重新输入。

**根因**：`load_or_create_token()` 里硬编码 `~/.config/jomoo`，在容器里是 `/root/.config/jomoo`，**这个路径没挂卷**，容器一重建就丢。

**解决**：令牌放到**证书同目录**（即挂载的 `./config`）：
```python
cfg_dir = os.path.dirname(os.path.abspath(args.cert))
CONFIG["token"] = args.token or load_or_create_token(cfg_dir)
```

### 6. `Object of type set is not JSON serializable`

**现象**：`GET /api/state` 直接 500，浏览器收到空响应。

**根因**：`parse_state()` 返回的 state 里有个 `_seen` 字段是 Python `set`，`json.dumps` 不支持。

**解决**：两道保险
```python
def _json_default(o):
    if isinstance(o, (set, frozenset)): return sorted(o)
    if isinstance(o, (bytes, bytearray)): return o.hex()
    return str(o)

# 序列化时兜底
json.dumps(obj, default=_json_default)

# 同时把 _seen 转成对外友好的 seen 数组
clean = {k: v for k, v in state.items() if k != "_seen"}
clean["seen"] = sorted(state.get("_seen") or [])
```

### 7. `.dockerignore` 漏掉配置目录导致构建失败

**现象**：`docker build` 报 `no permission to read from 'config/key.pem'`。

**根因**：`config/` 里私钥是 `600` 权限，Docker 构建上下文读取时被拒。

**解决**：`.dockerignore` 里加上 `config/`（该目录本来就靠卷挂载，不需要进镜像）。

### 8. Web Bluetooth 在 Linux 上默认关闭

**现象**：Chrome 打开调试台提示「浏览器不支持 Web Bluetooth」，`navigator.bluetooth === undefined`。

**根因**：Linux 版 Chrome 默认关闭该特性。

**解决**：
```bash
google-chrome --enable-features=WebBluetooth
```

**另一个坑**：`device.gatt.connect()` **没有任何超时参数**。BlueZ 卡住就永久挂起，页面永远停在「正在连接」。必须自己加超时：
```js
const server = await Promise.race([
  device.gatt.connect(),
  new Promise((_, rej) => setTimeout(() => rej(new Error('GATT 超时')), 45000)),
]);
```

### 9. 前端 `fetch` 报 `non ISO-8859-1 code point`

**现象**：
```
Failed to execute 'fetch': Failed to read the 'headers' property
from 'RequestInit': String contains non ISO-8859-1 code point
```

**根因**：粘贴令牌时混进了**全角空格 `\u3000`、中文标点、零宽字符 `\u200b`**。`trim()` 只处理半角空格。HTTP 头只允许 ISO-8859-1，浏览器在**构造请求阶段**就抛错——请求根本没发出去。

**解决**：清洗令牌
```js
function cleanToken(s) {
  let v = (s || '').replace(/[^A-Za-z0-9\-_]/g, '');   // 只留 URL-safe
  v = v.replace(/^Bearer/i, '');                        // 去掉误粘的前缀
  return v;
}
```
同时要在 `boot()` 里清洗 localStorage 的历史脏数据，否则用户会一直卡在报错。

### 10. 后台进程被 shell 回收

**现象**：`nohup` / `setsid` / `disown` 都留不住进程，命令一结束就消失。

**根因**：部分受限环境会在命令结束时回收该命令的整个进程组。

**解决**：常驻服务必须用 **systemd** 或 **Docker**，不要靠 `&`。

### 11. `curl` 本地请求返回 502

**现象**：`curl https://127.0.0.1:8443/...` 返回 502。

**根因**：环境变量 `http_proxy` / `https_proxy` 指向了某个本地代理，`127.0.0.1` 也被劫持。

**解决**：`curl --noproxy '*'` 或 `export no_proxy='*'`。

### 12. 残留 HCI 连接导致 `Device or resource busy`

**现象**：`gatttool` 报 `Device or resource busy (16)`，`hcitool con` 显示残留连接。

**解决**：
```bash
hciconfig hci0 down && sleep 1 && hciconfig hci0 up
```

### 13. 弱信号下"看起来成功"其实是缓存

**现象**：`/api/state?refresh=1` 返回 `ok=true`、`frames` 有 5 条，看起来一切正常。

**实际**：耗时 32 秒、`error` 字段里躺着上次的失败信息，`frames` 是**旧缓存**。

**教训**：判断真实连通性**必须看 `age_sec` / `stale` / `error`**，不能只看 `ok` 和帧数。

**解决**：
- 单次连接限 **12 秒**，超时快速失败
- **不重试**——12 秒连不上就是连不上，重试只是把 12 秒拖成 37 秒
- 前端按数据年龄分三级提示（见下）

---

## 硬件选择与信号问题

### 必须满足

| 要求 | 说明 |
|---|---|
| **BLE**（不是纯蓝牙音频） | 参数表要写 BLE 5.0+ / 支持 GATT |
| **芯片**：RTL8761B / RTL8761BU / CSR8510 A10 | Linux 内核原生支持 |
| 天线可拆（SMA/IPEX） | 能给天线留位置 |

### 绝对不要买

- ❌ **MT7601U** —— **纯 WiFi 芯片，根本没有蓝牙**
- ❌ **AX300 / WiFi6+BT 二合一** —— 那是 WiFi 网卡附带蓝牙，Linux 驱动差、BLE 不可靠
- ❌ 只标「Bluetooth 6.0 (LMP:14.5X)」+ A2DP/AVRCP/HID 的 —— 全是传统蓝牙音频协议，和 BLE 是两套东西
- ❌ **ESP8266** —— 没有蓝牙

### 关门就连不上？这是射频问题

**实测数据**（厕所门关上）：

| 层面 | 结果 |
|---|---|
| 广播 | `btmon` 抓 16 秒 / 1372 个包，周边扫到 12+ 个设备（RSSI -72 ~ -79），**马桶一个包都没有** |
| 连接 | `gatttool connect` 12 秒超时，完全连不上 |

BLE 走 2.4GHz，穿门（尤其金属门框 + 瓷砖墙 + 水管）再掉 10~20 dB。原来门开着 -70 dBm，关门直接跌破阈值。

**解决方案（按性价比）**：

| 方案 | 成本 | 效果 |
|---|---|---|
| USB 延长线把 dongle 挪近 | 10 元 | 省 10~15 dB，大概率够 |
| 换 RTL8761BU + 外置天线 | 15~25 元 | 省 5~9 dB，**可能仍在临界点** |
| **ESP32 蓝牙代理放卫生间内** | 20~30 元 | 彻底解决，且看不到线 |

### ESP32 蓝牙代理（另一条技术路线）

本项目（gatttool + CSR dongle）之外的**独立方案**：把一块 ESP32 放卫生间里做 BLE 代理，
主机侧通过 `bleak-esphome` 把 GATT 连接转发过去，彻底绕开距离和 CSR 仿制芯片的问题。

**这条路线在本仓库的 [`esp/`](esp/) 目录**，包含完整 ESPHome 配置、刷机指南和踩坑记录：

👉 [`esp/README.md`](esp/README.md)　·　刷机步骤 [`esp/docs/刷机指南.md`](esp/docs/刷机指南.md)

原先独立的 `jomoo-zd6260-esp` 仓库已废弃、不再单独维护，内容与提交历史均已并入本仓库 `esp/`。

两者关系：

| | gatttool 路线（本仓库主体） | ESP 代理路线（`esp/`） |
|---|---|---|
| 蓝牙通路 | CSR dongle → 直连马桶 | ESP32（卫生间内）→ WiFi → 主机 |
| 前提 | dongle 距马桶够近 | 多买一块 ESP32 + 卫生间有 WiFi |
| 状态 | 可用，受射频距离限制 | 待部署（板子已买） |

**为什么值得单独走一条路线**（详见 [`esp/README.md`](esp/README.md)）：

- **CSR 4.0 仿制芯片**（`0a12:0001`）在 BlueZ 5.72 下有 LE accept-list 缺陷，
  只能用 gatttool 走裸 HCI，是个长期维护负担
- 马桶在卫生间、主机在别的房间，**隔墙 + 金属门框**会让 RSSI 掉 10~20 dB
- ESP32 直接放进卫生间吊顶，距离缩短到 1~3 米，射频问题彻底消失
- 缺点：装**铝扣板（金属）** 必须用 **IPEX 外接天线**，板载陶瓷天线会被金属板屏蔽

---

## API

所有接口需 `Authorization: Bearer <token>`（`/api/health` 除外）。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查（**免认证**） |
| GET | `/api/state` | 读缓存状态（快速） |
| GET | `/api/state?refresh=1` | 强制连设备刷新（最长 12 秒） |
| GET | `/api/actions` | 列出当前允许的动作 |
| POST | `/api/action/<name>` | 执行动作 |

### 状态响应

```json
{
  "ok": true,
  "stale": false,
  "error": null,
  "age_sec": 2.1,
  "updated": "2026-12-08 17:30:00",
  "frames": ["f3f40b2122ea...", "..."],
  "state": {
    "work_mode": 0,
    "on_seat": false,
    "cover_open": true,
    "water_temp": 2,
    "seat_temp": 2,
    "filter_level": 99.9,
    "seen": ["E2", "E9", "EA", "FA"]
  },
  "text": "..."
}
```

**判断数据是否可信**：看 `age_sec` 和 `stale`，不要只看 `ok`。

### 错误码

| 码 | 含义 |
|---|---|
| 401 | 令牌无效 |
| 403 | 动作未开放 |
| 429 | 认证失败次数过多（封禁中） |
| 502 | BLE 连接或通信失败 |

---

## 安全设计

| 机制 | 说明 |
|---|---|
| **动作白名单** | 默认只放行 `flush_small` / `stop`，其余 403 |
| **状态兜底** | 下发前必读状态快照，读不到就拒绝（防止参数错误的动作帧） |
| **防爆破** | 同 IP 10 分钟内失败 8 次 → 封 30 分钟（429） |
| **令牌隔离** | 32 位 URL-safe 随机串，存 `config/token`（600 权限） |
| **数据时效提示** | < 30s 正常；30s~5min 黄色警告；> 5min 或失败 红色「已过期」 |

**改令牌**：删掉 `config/token` 重启，会重新生成。

---

## 故障排查

**服务起不来**
```bash
docker compose logs -n 50 jomoo-toilet
```
- `需要 root 权限` → 容器没加 `privileged: true`
- `缺少马桶 BLE MAC` → `.env` 里没设 `JOMOO_ADDR`
- `监听 :: 失败` → 端口被占，`ss -ltn | grep 8443`

**连不上马桶**
```bash
hcitool con                          # 看有没有残留连接
sudo hciconfig hci0 down && sleep 1 && sudo hciconfig hci0 up
docker restart jomoo-toilet
```

**动作失败 / 一直转圈**
看 `age_sec`。如果持续 > 30 秒，说明设备端连不上，不是接口问题。

**手机打不开**
- 确认手机有 IPv6（用流量试，别用 WiFi）
- 确认路由器 IPv6 防火墙关闭
- 前缀可能变了 → 跑 `./tools/address.sh`

---

## 目录结构

```
.
├── src/                        # 运行时代码
│   ├── protocol.py             # 协议库：帧构造/解析、状态格式化
│   ├── daemon.py               # HTTPS 守护服务（主程序）
│   ├── cli.py                  # 命令行工具（read / action / send）
│   └── self_test.py            # 自测脚本（同进程起服务并打各接口）
├── web/                        # 前端
│   ├── remote.html             # 手机端控制页（纯 fetch，自包含，无外部依赖）
│   ├── protocol.js             # 前端协议实现（仅调试页引用）
│   └── debug.html              # Web Bluetooth 调试台（仅 Chrome，需 --enable-features）
├── deploy/                     # 部署
│   ├── Dockerfile
│   ├── docker-compose.yml      # 构建上下文指向仓库根
│   ├── .dockerignore
│   ├── jomoo-daemon.service    # systemd 模板（需改路径）
│   └── install-ha-integration.sh  # 装进 HA 配置目录
├── tools/                      # 运维小工具
│   ├── address.sh              # 打印当前访问地址 + 令牌
│   ├── start.sh                # 后台常驻启动
│   ├── debug.sh                # 起调试台 + 带 Web Bluetooth 开关的 Chrome
│   └── debug_server.py         # 调试台本地服务
├── esp/                        # ESP32-S3 BLE 代理（可选路线）
│   ├── jomoo-proxy.yaml        # ESPHome 主配置
│   ├── secrets.example.yaml    # WiFi/密钥模板（secrets.yaml 已 gitignore）
│   ├── tools/esphome.sh        # esphome 包装脚本（venv + TMPDIR）
│   ├── docs/刷机指南.md
│   └── README.md               # 为什么要走这条路、踩坑记录
├── custom_components/
│   └── jomoo_zd6260_ble/       # Home Assistant 集成（可选）
├── docs/                       # 文档
│   ├── 01-协议研究报告.md        # 协议全解 + 接入方案（先看这个）
│   ├── 02-下行协议.md           # 手机→马桶，逐字节
│   ├── 03-上行协议.md           # 马桶→手机，逐字节
│   ├── 04-部署指南-LinuxMint.md
│   ├── 05-远程控制说明.md        # 部署与运维
│   ├── 06-HA集成说明.md
│   └── THIRD-PARTY-LICENSE.txt
├── config/                     # 运行时数据（gitignore：证书/令牌/快照）
├── .env.example                # 配置模板
└── .gitignore
```

**核心代码只有 3 个文件**：`src/protocol.py`（协议）+ `src/daemon.py`（服务）+ `web/remote.html`（界面）。
其余都是文档、部署脚本和可选集成。

---

## 致谢

- 协议逆向参考 [sxz799/jomoo_sq9650_ble](https://github.com/sxz799/jomoo_sq9650_ble)（SQ9650 型号，协议不同）
- ESPHome 蓝牙代理文档 https://esphome.io/components/bluetooth_proxy.html
- `bleak-esphome` https://github.com/Bluetooth-Devices/bleak-esphome

## License

MIT（第三方协议实现的授权见 `docs/THIRD-PARTY-LICENSE.txt`）

> 本仓库**不包含**小程序反编译源码（`docs/参考资料-小程序源码/`，已 gitignore）。协议细节已在
> `docs/03-上行协议.md` / `docs/02-下行协议.md` 中完整描述，足以实现同样的功能。


**免责声明**：本项目仅供学习研究。使用导致的设备损坏、人身伤害、保修失效等后果由使用者自行承担。
