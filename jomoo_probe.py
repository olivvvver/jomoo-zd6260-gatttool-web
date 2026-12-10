#!/usr/bin/env python3
"""九牧 ZD6260（九牧智联小程序 bleProtocol=0）BLE 协议探测/调试工具.

在**任意**有蓝牙的机器上跑（PC / 树莓派 / HA 宿主机），用来验证协议、读状态、
发测试指令。不需要安装 HA。

依赖:
    pip install bleak

用法:
    python3 jomoo_probe.py scan                    # 扫描九牧设备
    python3 jomoo_probe.py read AA:BB:CC:DD:EE:FF  # 连接+查询+解码状态（只读）
    python3 jomoo_probe.py listen AA:BB:CC:DD:EE:FF           # 只监听上报 30s
    python3 jomoo_probe.py send AA:BB:CC:DD:EE:FF f3f4089200e2000000007cfc
    python3 jomoo_probe.py action AA:BB:CC:DD:EE:FF small_flush
    python3 jomoo_probe.py decode f3f4...          # 离线解码一帧（可多个）

注意:
* 马桶 BLE 同一时间只能被一个中心设备占用：用微信小程序时先退出/断开。
* 动作帧会携带“全量参数”，本脚本会先读一次状态再发，避免把档位刷成 0。
* 协议来自小程序反编译源码，<b>未经官方文档确认</b>，H 桥/冲水属于水电设备，谨慎操作。
"""

from __future__ import annotations

import argparse
import asyncio
import sys

SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
CHAR_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"

ADDR_BLE = 0x92
ADDR_TOILET = 0x21
ADDR_BROADCAST = 0x00
TAIL = 0xFC

ACTION_NAMES = {
    "stop": 0x00,
    "flush_large": 0x0E,
    "flush_small": 0x0F,
    "cover_close": 0x10,
    "cover_open": 0x11,
    "cover_ring_open": 0x13,
    "hip_wash": 0x08,
    "woman_wash": 0x0B,
    "auto_hip": 0x0C,
    "auto_woman": 0x07,
    "dry": 0x04,
    "defecation_wash": 0x0A,
    "nozzle_clean": 0x09,
    "params": 0x19,
}

CLEAN_MODE_TEXT = {
    0: "待机", 101: "臀洗", 102: "妇洗", 103: "暖风烘干", 104: "助便洗",
    105: "自动臀洗", 106: "自动妇洗", 107: "喷嘴清洁", 108: "更换喷嘴",
    109: "舒适坐浴", 110: "红光/蓝光", 111: "柔雾洗",
}

LEVEL_TEXTS = {
    "water_temp": ["常温", "最低", "偏低", "标准", "偏高", "最高"],
    "seat_temp": ["常温", "最低", "偏低", "标准", "偏高", "最高"],
    "air_temp": ["常温", "低", "标准", "高"],
    "pressure": ["最弱", "偏弱", "标准", "偏强", "最强"],
    "nozzle": ["最后", "偏后", "标准", "偏前", "最前"],
}


# --------------------------------------------------------------------------- 帧
def build_frame(cmd: int, data: bytes = b"", dst: int = ADDR_TOILET) -> bytes:
    frame = bytearray((0xF3, 0xF4, 0x00, ADDR_BLE, dst, cmd)) + bytearray(data)
    frame[2] = len(frame) - 2
    frame.append(sum(frame[2:]) & 0xFF)
    frame.append(TAIL)
    return bytes(frame)


def is_valid(frame: bytes) -> bool:
    return (
        len(frame) >= 7
        and frame[0] == 0xF3
        and frame[1] == 0xF4
        and frame[-1] == TAIL
        and frame[2] == len(frame) - 4
        and (sum(frame[2:-2]) & 0xFF) == frame[-2]
    )


QUERY_STATE = build_frame(0xE2, b"\x00" * 4, dst=ADDR_BROADCAST)
QUERY_TIMER = build_frame(0xC2, b"\x00" * 4)
QUERY_FILTER = build_frame(0xE7, b"\x00" * 4)


def _bit(v: int, n: int) -> bool:
    return bool((v >> n) & 1)


def parse_state(frames: list[bytes]) -> dict:
    """把一批上报帧拼成状态字典."""
    st: dict = {}

    def apply_fa(f: bytes) -> None:
        if len(f) < 16:
            return
        st.update(
            water_temp=(f[6] >> 4) & 7, auto_cover=_bit(f[6], 3), auto_flush=_bit(f[6], 1),
            power_save=_bit(f[7], 7), hip_nozzle=(f[7] >> 4) & 7, seat_temp=f[7] & 7,
            light_sensor=_bit(f[8], 7), hip_pressure=(f[8] >> 4) & 7, air_temp=f[8] & 7,
            woman_pressure=(f[9] >> 4) & 15, woman_nozzle=f[9] & 15,
            close_cover_flush=_bit(f[10], 1), flush_small=_bit(f[10], 2),
            flush_large=_bit(f[10], 3), wind_speed=(f[10] >> 4) & 7,
            auto_temp=_bit(f[11], 3), filter_low=_bit(f[12], 1),
            pre_wetting=_bit(f[12], 5), wide_wash=f[13] & 7, foot_sensor=_bit(f[13], 5),
        )
        st["_seen"] = st.get("_seen", set()) | {"FA"}

    def apply_e2(f: bytes) -> None:
        if len(f) < 10:
            return
        st.update(
            water_temp=(f[6] >> 4) & 7, auto_cover=_bit(f[6], 3), gesture=_bit(f[6], 2),
            auto_flush=_bit(f[6], 1), night_light=_bit(f[6], 0),
            hip_nozzle=(f[7] >> 4) & 7, seat_temp=f[7] & 15,
            light_sensor=_bit(f[8], 7), hip_pressure=(f[8] >> 4) & 7, air_temp=f[8] & 7,
            woman_pressure=(f[9] >> 4) & 7, woman_nozzle=f[9] & 7,
        )
        st["_seen"] = st.get("_seen", set()) | {"E2"}

    def apply_e9(f: bytes) -> None:
        if len(f) < 12:
            return
        faults = {
            "进水传感器": _bit(f[7], 0), "出水传感器": _bit(f[7], 2),
            "流量异常": _bit(f[7], 3) or _bit(f[7], 6),
            "进水超温": _bit(f[7], 4), "出水超温": _bit(f[7], 5),
            "缺水": _bit(f[7], 7), "环温传感器": _bit(f[8], 0),
            "座圈传感器": _bit(f[8], 1), "座温超温": _bit(f[8], 5),
        }
        code = f[9]
        is_auto = _bit(f[10], 3)
        special = {1: 0, 2: 0, 3: 107, 131: 108, 16: 103, 144: 103}
        if code in special:
            mode = special[code]
        elif _bit(f[10], 5):
            mode = 104
        elif code >> 5 & 1:
            mode = 105 if is_auto else 101
        elif code >> 6 & 1:
            mode = 106 if is_auto else 102
        else:
            mode = st.get("work_mode", 0)
        st.update(on_seat=_bit(f[6], 7), work_mode=mode,
                  faults={k: v for k, v in faults.items() if v})
        st["_seen"] = st.get("_seen", set()) | {"E9"}

    def apply_ea(f: bytes) -> None:
        if len(f) < 9:
            return
        st.update(ring_open=_bit(f[6], 1), cover_open=_bit(f[6], 3),
                  ring_running=_bit(f[6], 5), cover_running=_bit(f[6], 6))
        st["_seen"] = st.get("_seen", set()) | {"EA"}

    def apply_c2(f: bytes) -> None:
        if len(f) < 11:
            return
        st["remain_time"] = f[8] + 256 * f[9]

    def apply_e7(f: bytes) -> None:
        if len(f) < 10:
            return
        hours = ((f[9] & 0xC0) >> 6) << 8 | f[8]
        used = 60 * hours + (f[9] & 0x3F)
        st["filter_level"] = round(max(0.0, min(100.0, 100 * (13980 - used) / 13980)), 1)

    for f in frames:
        if not is_valid(f) or f[3] != ADDR_TOILET:
            continue
        {0xFA: apply_fa, 0xE2: apply_e2, 0xE9: apply_e9,
         0xEA: apply_ea, 0xC2: apply_c2, 0xE7: apply_e7}.get(f[5], lambda _f: None)(f)
    return st


def build_action(state: dict, order: int, woman: bool | None = None) -> bytes:
    """用已读到的状态构造 19 字节动作帧."""
    if woman is None:
        woman = order in (0x07, 0x0B)
    nozzle = (state.get("woman_nozzle") if woman else state.get("hip_nozzle")) or 1
    pressure = (state.get("woman_pressure") if woman else state.get("hip_pressure")) or 1
    b6 = ((state.get("water_temp") or 0) & 0xF) << 4
    b6 |= int(bool(state.get("auto_cover"))) << 3 | int(bool(state.get("gesture"))) << 2
    b6 |= int(bool(state.get("auto_flush"))) << 1 | int(bool(state.get("night_light")))
    b7 = int(bool(state.get("power_save"))) << 7 | (nozzle & 7) << 4
    b7 |= (state.get("seat_temp") or 0) & 0xF
    b8 = int(bool(state.get("light_sensor"))) << 7 | (pressure & 7) << 4
    b8 |= (state.get("air_temp") or 0) & 7
    b9 = ((state.get("wide_wash") or 1) & 0xF) << 4
    b11 = ((state.get("wind_speed") or 1) & 0xF) << 4
    data = bytes((b6, b7, b8, b9, 0, b11, 0, 0, 0, 0, 0))
    return build_frame(order, data)


def fmt_state(st: dict) -> str:
    lines = []

    def add(key: str, value, text: str = "") -> None:
        lines.append(f"  {key:<16}{value!s:<6} {text}")

    def lv(key: str, label: str, table: str, max_index: int) -> None:
        value = st.get(key)
        text = ""
        if value is not None:
            text = LEVEL_TEXTS[table][min(int(value), max_index)]
        add(label, value, text)

    add("工作状态", st.get("work_mode"), CLEAN_MODE_TEXT.get(st.get("work_mode"), ""))
    if st.get("faults"):
        add("故障", "有", "、".join(st["faults"]))
    add("着座", st.get("on_seat"))
    add("盖板打开", st.get("cover_open"))
    add("座圈打开", st.get("ring_open"))
    add("冲水中", bool(st.get("flush_small") or st.get("flush_large")))
    lv("seat_temp", "座温", "seat_temp", 5)
    lv("water_temp", "水温", "water_temp", 5)
    lv("air_temp", "风温", "air_temp", 3)
    lv("hip_pressure", "臀洗水压", "pressure", 4)
    lv("woman_pressure", "妇洗水压", "pressure", 4)
    lv("hip_nozzle", "臀洗喷嘴", "nozzle", 4)
    lv("woman_nozzle", "妇洗喷嘴", "nozzle", 4)
    add("宽幅", st.get("wide_wash"))
    add("自动冲水", st.get("auto_flush"))
    add("自动翻盖", st.get("auto_cover"))
    add("光感夜灯", st.get("light_sensor"))
    add("脚感", st.get("foot_sensor"))
    add("预湿润", st.get("pre_wetting"))
    add("关盖冲厕", st.get("close_cover_flush"))
    if st.get("filter_level") is not None:
        add("滤芯剩余", st["filter_level"], "%")
    if st.get("remain_time") is not None:
        add("剩余时间", st["remain_time"], "秒")
    seen = st.get("_seen") or set()
    return "\n".join(lines) + f"\n  收到帧类型: {','.join(sorted(seen)) or '无'}"


# --------------------------------------------------------------------- 蓝牙操作
def _looks_like_jomoo(name: str | None, local_name: str | None,
                      service_uuids: list[str]) -> bool:
    for value in (name, local_name):
        if value and value.startswith(("JOMOO", "JMMO", "KeMu")):
            return True
    return any(u.lower().startswith("0000ffe0") for u in service_uuids)


async def cmd_scan(duration: float) -> None:
    from bleak import BleakScanner

    print(f"扫描 {duration:.0f}s …（马桶需通电、未被手机占用）")
    seen: dict = {}

    def on_detect(device, adv) -> None:
        if not _looks_like_jomoo(device.name, adv.local_name, adv.service_uuids or []):
            return
        mf = ", ".join(f"{k:04X}:{v.hex()}" for k, v in (adv.manufacturer_data or {}).items())
        # 九牧的型号码 = manufacturer data 第 8~10 字节的大写 hex（ZD6260 = 288512）
        type_code = ""
        for _, payload in (adv.manufacturer_data or {}).items():
            if len(payload) >= 10:
                type_code = payload[7:10].hex().upper()
        if device.address in seen:
            return
        seen[device.address] = True
        print(f"  {device.address:<18} {adv.local_name or device.name or '-':<22}"
              f" rssi={adv.rssi:<5} 型号码={type_code or '-'}  {mf}")

    scanner = BleakScanner(detection_callback=on_detect)
    await scanner.start()
    await asyncio.sleep(duration)
    await scanner.stop()
    if not seen:
        print("没扫到九牧设备：确认马桶通电、距离够近，且没被手机微信连着")


async def _connect(address: str):
    from bleak import BleakClient

    client = BleakClient(address, timeout=15.0)
    await client.connect()
    return client


async def cmd_read(address: str, wait: float, send_filter: bool) -> dict:
    client = await _connect(address)
    frames: list[bytes] = []
    try:
        await client.start_notify(CHAR_UUID, lambda _c, data: frames.append(bytes(data)))
        print("已连接，已订阅 FFE1，发送 0xE2 状态查询…")
        await client.write_gatt_char(CHAR_UUID, QUERY_STATE, response=False)
        await asyncio.sleep(1.0)
        await client.write_gatt_char(CHAR_UUID, QUERY_STATE, response=False)
        if send_filter:
            await asyncio.sleep(0.2)
            await client.write_gatt_char(CHAR_UUID, QUERY_FILTER, response=False)
        await asyncio.sleep(wait)
    finally:
        await client.disconnect()

    print(f"\n共收到 {len(frames)} 帧：")
    for f in frames:
        mark = "校验OK" if is_valid(f) else "校验失败"
        print(f"  {f.hex()}   ({len(f)}B, cmd={f[5]:02X}, {mark})")
    state = parse_state(frames)
    print("\n解析出的状态：")
    print(fmt_state(state))
    return state


async def cmd_listen(address: str, duration: float) -> None:
    client = await _connect(address)
    frames: list[bytes] = []
    try:
        await client.start_notify(
            CHAR_UUID,
            lambda _c, data: (
                frames.append(bytes(data)),
                print(f"  {bytes(data).hex()}  cmd={bytes(data)[5]:02X}"),
            ),
        )
        print(f"监听 {duration:.0f}s，现在去操作马桶/小程序…")
        await asyncio.sleep(duration)
    finally:
        await client.disconnect()
    print(f"\n共 {len(frames)} 帧")
    print(fmt_state(parse_state(frames)))


async def cmd_send(address: str, frame_hex: str) -> None:
    frame = bytes.fromhex(frame_hex.replace(" ", ""))
    if not is_valid(frame):
        print("警告：这帧校验不通过（可能是手写的），仍会发送")
    client = await _connect(address)
    try:
        await client.write_gatt_char(CHAR_UUID, frame, response=False)
        print(f"已发送 {frame.hex()}")
        await asyncio.sleep(1.5)
    finally:
        await client.disconnect()


async def cmd_action(address: str, name: str) -> None:
    order = ACTION_NAMES.get(name)
    if order is None:
        print(f"未知动作，可选：{', '.join(ACTION_NAMES)}")
        return
    state = await cmd_read(address, wait=2.0, send_filter=False)
    if "FA" not in (state.get("_seen") or set()) and "E2" not in (state.get("_seen") or set()):
        print("\n没拿到参数快照（FA/E2），为安全起见不发动作帧")
        return
    frame = build_action(state, order)
    print(f"\n动作 {name} (0x{order:02X}) 帧：{frame.hex()}")
    client = await _connect(address)
    try:
        await client.write_gatt_char(CHAR_UUID, frame, response=False)
        print("已发送")
        await asyncio.sleep(1.5)
    finally:
        await client.disconnect()


def cmd_decode(frames_hex: list[str]) -> None:
    frames = [bytes.fromhex(h.replace(" ", "")) for h in frames_hex]
    for f in frames:
        print(f"{f.hex()}  长度={len(f)} 校验={'OK' if is_valid(f) else 'FAIL'}"
              f" cmd={f[5]:02X} src={f[3]:02X}")
    print(fmt_state(parse_state(frames)))


def main() -> None:
    parser = argparse.ArgumentParser(description="九牧 ZD6260 BLE 协议探测工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("scan", help="扫描九牧设备")
    p.add_argument("-t", "--time", type=float, default=10.0)

    for name in ("read", "listen"):
        p = sub.add_parser(name, help="连接并读状态 / 只监听")
        p.add_argument("address")
        p.add_argument("-t", "--time", type=float, default=20.0 if name == "listen" else 2.0)
        if name == "read":
            p.add_argument("--filter", action="store_true", help="同时查询滤芯")

    p = sub.add_parser("send", help="发送一帧原始十六进制")
    p.add_argument("address")
    p.add_argument("frame")

    p = sub.add_parser("action", help="读状态后发送动作帧")
    p.add_argument("address")
    p.add_argument("name", choices=sorted(ACTION_NAMES))

    p = sub.add_parser("decode", help="离线解码十六进制帧")
    p.add_argument("frames", nargs="+")

    args = parser.parse_args()
    if args.cmd == "scan":
        asyncio.run(cmd_scan(args.time))
    elif args.cmd == "read":
        asyncio.run(cmd_read(args.address, args.time, args.filter))
    elif args.cmd == "listen":
        asyncio.run(cmd_listen(args.address, args.time))
    elif args.cmd == "send":
        asyncio.run(cmd_send(args.address, args.frame))
    elif args.cmd == "action":
        asyncio.run(cmd_action(args.address, args.name))
    elif args.cmd == "decode":
        cmd_decode(args.frames)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
