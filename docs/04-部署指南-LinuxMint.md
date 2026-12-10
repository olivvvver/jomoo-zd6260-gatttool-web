# 九牧 ZD6260 × Home Assistant 部署指南（客厅 Linux Mint）

本包已在一台真实 ZD6260 上验证过：状态读取全字段正确，小冲/停止/座温/脚感等指令均被设备接受并可回读。

---

## 一、先确认客厅这台 Mint 能不能蓝牙连马桶（最关键）

在 Mint 上执行：

```bash
bluetoothctl list          # 有没有控制器，出现 Controller xx:xx:... 才行
bluetoothctl show | head   # 看 Powered: yes
```

- **有控制器**：继续第二步（注意：台式机的板载蓝牙有时信号弱/驱动不稳，离马桶太远会连不上）。
- **没有控制器 / 连不上**：别折腾，直接用 **ESP32 蓝牙代理**（ESPHome `bluetooth_proxy`）放在马桶旁，
  HA 侧走代理连接，集成会自动使用。这是最稳的方案。

（Mint 上先装个探测工具就能验证：`sudo apt install -y python3-pip bluez && pip install bleak`）

---

## 二、把集成装进 HA

先找到 HA 的配置目录，常见位置：

| HA 安装方式 | 配置目录 |
|---|---|
| Home Assistant OS / Supervised | `/usr/share/hassio/homeassistant/custom_components/`（或 `/config`） |
| Docker 官方镜像 | 容器挂载的卷，常见 `/opt/ha/config`、`~/homeassistant` |
| Core（pip 装在 Mint 上） | `~/.homeassistant/custom_components/` |

复制（把 `<HA配置目录>` 换成上面对应路径）：

```bash
cp -r custom_components/jomoo_zd6260_ble <HA配置目录>/custom_components/
```

或直接跑包里脚本：

```bash
chmod +x install.sh
./install.sh /opt/ha/config      # 传你的 HA 配置目录
```

然后重启 HA：`ha core restart`（Supervised/OS）、`docker restart homeassistant`（Docker），
或网页里 设置 → 系统 → 重启。

---

## 三、添加设备

设置 → 设备与服务 → 添加集成 → 搜 `JOMOO`：

- **自动发现**：马桶广播名是 `JOMOO_SMART_288512`，HA 会弹发现通知，点确认；
- **手动添加**：填蓝牙 MAC（`AA:BB:CC:DD:EE:FF`）。MAC 怎么拿：
  - HA 主机上 `bluetoothctl scan on`，看 `JOMOO_SMART_288512`；
  - 或手机 App「nRF Connect」扫。

添加后点「刷新状态」，应能看到座温/水温/风温/着座/盖板等真实值。

---

## 四、验证协议（可选，但强烈建议先做）

### 方式 A：只读探测（不占蓝牙太久，不改设置）

```bash
python3 src/cli.py scan
python3 src/cli.py read <马桶MAC>
```

正常输出 `FA / E9 / E2` 等帧、校验 OK，且状态与实际一致。

### 方式 B：网页调试台（能发指令、看回显）

```bash
cd 调试台
python3 server.py            # 另开一个终端也行
```

Mint 上用 Chrome/Chromium 打开 <http://127.0.0.1:8000/> → 「连接马桶」→ 选 `JOMOO_SMART_288512`。
页面会显示解析后的状态、收发原始 hex 帧，可以点按钮试小冲/停止/翻盖等。

> Web Bluetooth 需要 Chrome/Chromium（Firefox 不支持）。首次会让你选设备，属于正常授权。

---

## 五、常见问题

1. **HA 里实体一直未知**
   先点「刷新状态」。看 HA 日志里有没有 `连接失败` 或 `校验失败`（校验失败会打印原始 hex）。
2. **连接失败 / 超时**
   距离太远或用了虚拟机的蓝牙直通。改用 ESP32 代理；或把 USB 蓝牙延长线放到走廊。
3. **手机小程序连不上马桶**
   HA 正占用 BLE。点「断开连接」或等 60 秒空闲自动断开（集成默认策略）。
4. **能不能同时用小程序和 HA？**
   不能，BLE 同一时刻只能一个中心设备。集成用「按需连接 + 60 秒空闲断开」来让路。
5. **想加新功能**
   `custom_components/jomoo_zd6260_ble/protocol.py` 里 `setting_frame()` 可发任意 0x1F 子命令，
   子命令表见 `docs/02-下行协议.md`（例如滤芯提醒复位 `0xC7 01`、感应距离 `0x12 02/06/10`）。

---

## 六、包内容

```
jomoo-zd6260-ha/
├── custom_components/jomoo_zd6260_ble/   # HA 集成（38 个实体）
├── src/protocol.py                        # 只读探测脚本（PC/Mint 上用）
├── docs/06-HA集成说明.md                            # 集成细节 + 实机验证结果
├── docs/01-协议研究报告.md                            # 协议全解 + 接入方案
├── docs/02-下行协议.md / docs/03-上行协议.md      # 逐字节逆向文档（含实测 hex）
├── web/                                # Web Bluetooth 调试页面（Chrome）
├── 参考资料/小程序源码/                    # 关键反编译文件（协议依据）
└── install.sh                            # 装进 HA 配置目录的小脚本
```

## 七、风险提示

第三方非官方集成，涉及水电设备：首次使用建议人在旁边。开盖/关盖/清洗/烘干这几个动作机制与小冲相同但尚未逐个实跑。
