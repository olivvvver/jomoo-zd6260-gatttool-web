"""九牧 ZD6260 私有 BLE 协议（九牧智联小程序 bleProtocol=0）.

来源：九牧智联微信小程序反编译源码
``OUTPUT/utils/bluetooth/toilet/ToiletController.js``（1221 行）。

帧格式（双向同构）::

    F3 F4 | LEN | SRC | DST | CMD | DATA... | SUM | FC
     [0][1]  [2]   [3]   [4]   [5]    [6..]   [n-2] [n-1]

* ``LEN = 总长 - 4``
* 手机侧 SRC 固定 ``0x92``；马桶 ``0x21``；广播查询目标 ``0x00``
* 校验 ``SUM = sum(bytes[2 .. n-3]) & 0xFF``（含长度字节，不含 F3F4 与帧尾 FC）
* 下行写特征值 FFE1 使用 write-without-response，无 ACK，设备会回显命令帧

三种下行：
1. 19 字节动作帧：``CMD`` 为动作码（大冲 0x0E、小冲 0x0F …），且**携带全量参数**
   （水温/座温/风温/水压/喷嘴/幅度/各开关），所以必须镜像设备状态后再发；
2. ``0x19`` 参数帧：改任何档位/开关都整帧重发；
3. ``0x1F`` 设置帧：脚感 / 预湿润 / 关盖冲厕 / 感应距离 等独立子命令。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
CHARACTERISTIC_UUID = "0000ffe1-0000-1000-8000-00805f9b34fb"

ADDR_BLE = 0x92
ADDR_TOILET = 0x21
ADDR_BROADCAST = 0x00
TAIL = 0xFC

# 动作码（19 字节帧 byte5）
ORDER_STOP = 0x00
ORDER_AUTO_TEMP = 0x02  # 四季温感（切换）
ORDER_DRY = 0x04  # 暖风烘干
ORDER_AUTO_WOMAN = 0x07
ORDER_HIP = 0x08
ORDER_NOZZLE_CLEAN = 0x09
ORDER_DEFECATION = 0x0A  # 助便洗
ORDER_WOMAN = 0x0B
ORDER_AUTO_HIP = 0x0C
ORDER_FLUSH_LARGE = 0x0E
ORDER_FLUSH_SMALL = 0x0F
ORDER_COVER_CLOSE = 0x10  # 关盖 + 关圈
ORDER_COVER_OPEN = 0x11  # 开盖 + 关圈
ORDER_COVER_RING_OPEN = 0x13  # 开盖 + 开圈
ORDER_PARAMS = 0x19  # 参数批量设置

CMD_PARAMS = 0x19
CMD_SETTING = 0x1F
CMD_QUERY = 0xE2

# 设置子命令（0x1F 帧 byte6）
SET_FOOT = 0x24
SET_AUTO_BUBBLE = 0x20
SET_CLOSE_COVER_FLUSH = 0x25
SET_PRE_WETTING = 0x30
SET_SENSE_DISTANCE = 0x12
SET_SENSITIVITY_HIGH = 0x10
SET_SENSITIVITY_LOW = 0x11
SET_FILTER_RESET = 0xC7

# 上报帧 byte5
UP_FA = 0xFA  # 全量设置快照
UP_EC = 0xEC  # 冲水状态（源码空实现，忽略）
UP_20 = 0x20  # 发泡状态（源码空实现，忽略）
UP_E9 = 0xE9  # 工作状态 / 着座 / 故障
UP_EA = 0xEA  # 盖板 / 座圈
UP_E2 = 0xE2  # 参数快照（查询应答）
UP_C2 = 0xC2  # 倒计时
UP_E7 = 0xE7  # 滤芯
UP_ED = 0xED  # 激活状态
UP_ECHO = 0x11  # 下行帧回显

FRAME_NAMES = {
    UP_FA: "FA",
    UP_EC: "EC",
    UP_20: "20",
    UP_E9: "E9",
    UP_EA: "EA",
    UP_E2: "E2",
    UP_C2: "C2",
    UP_E7: "E7",
    UP_ED: "ED",
}


def build_frame(cmd: int, data: bytes = b"", dst: int = ADDR_TOILET) -> bytes:
    """构造一帧下行数据."""
    frame = bytearray((0xF3, 0xF4, 0x00, ADDR_BLE, dst, cmd)) + bytearray(data)
    frame[2] = len(frame) - 2
    frame.append(sum(frame[2:]) & 0xFF)
    frame.append(TAIL)
    return bytes(frame)


def is_valid(frame: bytes) -> bool:
    """长度 + 校验码校验（对应源码 isValidData）."""
    return (
        len(frame) >= 7
        and frame[0] == 0xF3
        and frame[1] == 0xF4
        and frame[-1] == TAIL
        and frame[2] == len(frame) - 4
        and (sum(frame[2:-2]) & 0xFF) == frame[-2]
    )


def query_state_frame() -> bytes:
    """状态查询：F3 F4 08 92 00 E2 00 00 00 00 7C FC."""
    return build_frame(CMD_QUERY, b"\x00" * 4, dst=ADDR_BROADCAST)


def query_timer_frame() -> bytes:
    """倒计时查询：F3 F4 08 92 21 C2 00 00 00 00 7D FC."""
    return build_frame(UP_C2, b"\x00" * 4)


def query_filter_frame() -> bytes:
    """滤芯查询：F3 F4 08 92 21 E7 00 00 00 00 A2 FC."""
    return build_frame(UP_E7, b"\x00" * 4)


@dataclass
class ToiletState:
    """由 FA / E2 / E9 / EA / C2 / E7 / ED 上报拼出的马桶状态."""

    # ---- 会随每个动作帧回写的参数（必须镜像，否则会把设备设置刷成 0） ----
    water_temp: int = 0  # 0-5
    seat_temp: int = 0  # 0-5
    air_temp: int = 0  # 0-3
    wide_wash: int = 1  # 1-5
    wind_speed: int = 1  # 1-5（ZD6260 机型忽略）
    auto_cover: bool = False
    auto_flush: bool = False
    gesture: bool = False
    night_light: bool = False
    power_save: bool = False
    light_sensor: bool = False
    hip_nozzle: int = 1  # 1-5
    hip_pressure: int = 1  # 1-5
    woman_nozzle: int = 1
    woman_pressure: int = 1
    is_latest_woman: bool = False

    # ---- 0x1F 设置项回读 ----
    foot_sensor: bool = False
    pre_wetting: bool = False
    close_cover_flush: bool = False
    auto_temp: bool = False
    filter_alarm: bool = True
    filter_low: bool = False

    # ---- 运行时状态 ----
    on_seat: bool = False
    cover_open: bool = False
    ring_open: bool = False
    cover_running: bool = False
    ring_running: bool = False
    flushing_small: bool = False
    flushing_large: bool = False
    work_mode: int = 0  # toilet_enum.CleanMode
    on_dry: bool = False
    remain_time: int = 0  # 秒
    filter_level: float | None = None  # 剩余百分比
    active: bool | None = None
    faults: dict[str, bool] = field(default_factory=dict)

    # ---- 内部记录 ----
    seen: set[str] = field(default_factory=set)

    @property
    def has_settings(self) -> bool:
        """是否已拿到参数快照（FA 或 E2）。没有时禁止下发，避免回写全 0 参数."""
        return bool(self.seen & {"FA", "E2"})

    @property
    def fault(self) -> bool:
        return any(self.faults.values())

    @property
    def flushing(self) -> bool:
        return self.flushing_small or self.flushing_large

    @property
    def work_text(self) -> str:
        return CLEAN_MODE_TEXT.get(self.work_mode, "待机")


#: CleanMode（config/toilet_enum.js:207-220）
CLEAN_MODE_TEXT = {
    0: "待机",
    101: "臀洗",
    102: "妇洗",
    103: "暖风烘干",
    104: "助便洗",
    105: "自动臀洗",
    106: "自动妇洗",
    107: "喷嘴清洁",
    108: "更换喷嘴",
    109: "舒适坐浴",
    110: "红光/蓝光",
    111: "柔雾洗",
}

#: E9 的 f[9] 特值（区分“动作模式”与 CleanMode 枚举）
_WORK_SPECIAL = {
    1: 0,
    2: 0,
    3: 107,
    131: 108,
    16: 103,
    144: 103,
}

#: 故障位 -> 中文（错误码见源码 getErrorCode）
FAULT_TEXT = {
    "flow_abnormal": "水路流量异常",
    "outlet_over_temp": "出水超温",
    "inlet_over_temp": "进水超温",
    "inlet_sensor": "进水温度传感器故障",
    "outlet_sensor": "出水温度传感器故障",
    "seat_temp_over": "座温超温",
    "seat_temp_error": "座圈温度传感器故障",
    "ambient_sensor": "环境温度传感器故障",
    "filter_low": "滤芯寿命不足",
    "water_shortage": "冲刷缺水",
}


def _bit(value: int, shift: int) -> bool:
    return bool((value >> shift) & 1)


def _apply_fa(frame: bytes, st: ToiletState) -> None:
    """0xFA 全量设置快照（最少 16 字节）."""
    if len(frame) < 16:
        return
    b6, b7, b8, b9 = frame[6], frame[7], frame[8], frame[9]
    st.auto_cover = _bit(b6, 3)
    st.water_temp = (b6 >> 4) & 0x07
    st.auto_flush = _bit(b6, 1)
    st.power_save = _bit(b7, 7)
    st.hip_nozzle = (b7 >> 4) & 0x07
    st.seat_temp = b7 & 0x07
    st.light_sensor = _bit(b8, 7)
    st.hip_pressure = (b8 >> 4) & 0x07
    st.air_temp = b8 & 0x07
    st.woman_pressure = (b9 >> 4) & 0x0F
    st.woman_nozzle = b9 & 0x0F

    b10 = frame[10]
    st.close_cover_flush = _bit(b10, 1)
    st.flushing_small = _bit(b10, 2)
    st.flushing_large = _bit(b10, 3)
    st.wind_speed = (b10 >> 4) & 0x07

    b11 = frame[11]
    st.auto_temp = _bit(b11, 3)

    b12 = frame[12]
    st.filter_alarm = _bit(b12, 0)
    st.filter_low = _bit(b12, 1)
    st.pre_wetting = _bit(b12, 5)

    b13 = frame[13]
    st.wide_wash = b13 & 0x07
    st.foot_sensor = _bit(b13, 5)

    st.faults["filter_low"] = st.filter_low
    st.seen.add("FA")


def _apply_e2(frame: bytes, st: ToiletState) -> None:
    """0xE2 参数快照（对 0xE2 查询的应答）."""
    if len(frame) < 10:
        return
    b6, b7, b8, b9 = frame[6], frame[7], frame[8], frame[9]
    st.water_temp = (b6 >> 4) & 0x07
    st.auto_cover = _bit(b6, 3)
    st.gesture = _bit(b6, 2)
    st.auto_flush = _bit(b6, 1)
    st.night_light = _bit(b6, 0)
    st.hip_nozzle = (b7 >> 4) & 0x07
    st.seat_temp = b7 & 0x0F
    st.light_sensor = _bit(b8, 7)
    st.hip_pressure = (b8 >> 4) & 0x07
    st.air_temp = b8 & 0x07
    st.woman_pressure = (b9 >> 4) & 0x07
    st.woman_nozzle = b9 & 0x07
    # 注意：E2 的盖板/座圈位是取反的，且 ZD6260 型号表 useE2CoverRing=false；
    # 这里不用 E2 更新盖/圈，统一以 0xEA 为准。
    st.seen.add("E2")


def _apply_e9(frame: bytes, st: ToiletState) -> None:
    """0xE9 工作状态 / 着座 / 故障."""
    if len(frame) < 12:
        return
    b6, b7, b8, b10 = frame[6], frame[7], frame[8], frame[10]
    st.on_seat = _bit(b6, 7)

    st.faults.update(
        {
            "inlet_sensor": _bit(b7, 0),
            "outlet_sensor": _bit(b7, 2),
            "flow_abnormal": _bit(b7, 3) or _bit(b7, 6),
            "inlet_over_temp": _bit(b7, 4),
            "outlet_over_temp": _bit(b7, 5),
            "water_shortage": _bit(b7, 7),
            "ambient_sensor": _bit(b8, 0),
            "seat_temp_error": _bit(b8, 1),
            "seat_temp_over": _bit(b8, 5),
        }
    )

    # 工作状态判定（严格按源码优先级）
    code = frame[9]
    is_auto = _bit(b10, 3)
    st.is_latest_woman = bool(code >> 6 & 1)
    if code in _WORK_SPECIAL:
        st.work_mode = _WORK_SPECIAL[code]
    elif _bit(b10, 5):
        st.work_mode = 104  # 助便洗
    elif code >> 5 & 1:
        st.work_mode = 105 if is_auto else 101
    elif code >> 6 & 1:
        st.work_mode = 106 if is_auto else 102
    st.on_dry = st.work_mode == 103
    st.seen.add("E9")


def _apply_ea(frame: bytes, st: ToiletState) -> None:
    """0xEA 盖板 / 座圈状态."""
    if len(frame) < 9:
        return
    b6 = frame[6]
    st.ring_open = _bit(b6, 1)
    st.cover_open = _bit(b6, 3)
    st.ring_running = _bit(b6, 5)
    st.cover_running = _bit(b6, 6)
    st.seen.add("EA")


def _apply_c2(frame: bytes, st: ToiletState) -> None:
    """0xC2 倒计时."""
    if len(frame) < 11:
        return
    remain = frame[8] + 256 * frame[9]
    if remain <= 600:
        st.remain_time = remain
    st.seen.add("C2")


def _apply_e7(frame: bytes, st: ToiletState) -> None:
    """0xE7 滤芯：已用分钟 -> 剩余百分比（总寿命 13980 分钟）."""
    if len(frame) < 10:
        return
    hours = ((frame[9] & 0xC0) >> 6) << 8 | frame[8]
    used = 60 * hours + (frame[9] & 0x3F)
    level = 100 * (13980 - used) / 13980
    st.filter_level = round(max(0.0, min(100.0, level)), 1)
    st.seen.add("E7")


def _apply_ed(frame: bytes, st: ToiletState) -> None:
    """0xED 激活状态."""
    if len(frame) < 8:
        return
    st.active = frame[7] == 1
    st.seen.add("ED")


_PARSERS = {
    UP_FA: _apply_fa,
    UP_E9: _apply_e9,
    UP_E2: _apply_e2,
    UP_EA: _apply_ea,
    UP_C2: _apply_c2,
    UP_E7: _apply_e7,
    UP_ED: _apply_ed,
}


def apply_frame(state: ToiletState, frame: bytes) -> str | None:
    """把一帧 notify 数据合并进 ``state``；返回帧类型名，非本协议/无效返回 None."""
    if not is_valid(frame):
        return None
    if frame[3] != ADDR_TOILET:
        # SRC=0x92 是设备对下行命令的回显（无状态），SRC=0x00 是广播，均忽略
        return None
    parser = _PARSERS.get(frame[5])
    if parser is None:
        return None
    parser(frame, state)
    return FRAME_NAMES.get(frame[5], f"{frame[5]:02X}")


# ---------------------------------------------------------------------------
# 下行帧构造
# ---------------------------------------------------------------------------


def param_data(st: ToiletState, *, woman: bool | None = None, clean_time: int = 0,
               dry_time: int = 0, clean_mode_id: int = 0, user_id: int = 0) -> bytes:
    """19 字节动作帧/参数帧的 11 字节参数区（byte6 ~ byte16）."""
    if woman is None:
        woman = st.is_latest_woman
    nozzle = st.woman_nozzle if woman else st.hip_nozzle
    pressure = st.woman_pressure if woman else st.hip_pressure

    b6 = (
        (st.water_temp & 0x0F) << 4
        | int(st.auto_cover) << 3
        | int(st.gesture) << 2
        | int(st.auto_flush) << 1
        | int(st.night_light)
    )
    b7 = int(st.power_save) << 7 | (nozzle & 0x07) << 4 | (st.seat_temp & 0x0F)
    b8 = int(st.light_sensor) << 7 | (pressure & 0x07) << 4 | (st.air_temp & 0x07)
    b9 = (st.wide_wash & 0x0F) << 4
    b10 = 0x00  # 源码恒 0，含义未确认
    b11 = (st.wind_speed & 0x0F) << 4
    b12 = clean_time % 256
    b13 = (clean_time // 256) & 0xFF
    b14 = dry_time % 256
    b15 = (dry_time // 256) & 0xFF
    b16 = (user_id & 0x0F) << 4 | (clean_mode_id & 0x0F)
    return bytes((b6, b7, b8, b9, b10, b11, b12, b13, b14, b15, b16))


def action_frame(st: ToiletState, order: int) -> bytes:
    """动作帧（19 字节）。带全量参数，因此必须先有真实状态."""
    woman: bool | None
    if order in (ORDER_AUTO_WOMAN, ORDER_WOMAN):
        woman = True
    elif order in (ORDER_HIP, ORDER_AUTO_HIP):
        woman = False
    elif order in (ORDER_STOP, ORDER_FLUSH_LARGE, ORDER_FLUSH_SMALL, ORDER_NOZZLE_CLEAN,
                   ORDER_DEFECATION, ORDER_COVER_CLOSE, ORDER_COVER_OPEN,
                   ORDER_COVER_RING_OPEN):
        woman = False
    else:  # 暖风 0x04 / 四季温感 0x02 跟随最近一次清洗类型
        woman = st.is_latest_woman
    return build_frame(order, param_data(st, woman=woman))


def param_frame(st: ToiletState) -> bytes:
    """0x19 参数帧：把当前镜像的档位/开关整帧写回."""
    return build_frame(CMD_PARAMS, param_data(st))


def setting_frame(sub: int, *values: int) -> bytes:
    """0x1F 设置帧."""
    return build_frame(CMD_SETTING, bytes((sub, *values)))


#: 开关类设置 -> (开帧, 关帧)
SWITCH_FRAMES: dict[str, tuple[bytes, bytes]] = {
    "foot_sensor": (setting_frame(SET_FOOT, 0x01), setting_frame(SET_FOOT, 0x02)),
    "pre_wetting": (setting_frame(SET_PRE_WETTING, 0x04), setting_frame(SET_PRE_WETTING, 0x00)),
    "close_cover_flush": (
        setting_frame(SET_CLOSE_COVER_FLUSH, 0x01),
        setting_frame(SET_CLOSE_COVER_FLUSH, 0x02),
    ),
}

#: 档位文案（顺序即取值）
LEVEL_TEXTS: dict[str, list[str]] = {
    "water_temp": ["常温", "最低", "偏低", "标准", "偏高", "最高"],
    "seat_temp": ["常温", "最低", "偏低", "标准", "偏高", "最高"],
    "air_temp": ["常温", "低", "标准", "高"],
    "hip_pressure": ["最弱", "偏弱", "标准", "偏强", "最强"],
    "woman_pressure": ["最弱", "偏弱", "标准", "偏强", "最强"],
    "hip_nozzle": ["最后", "偏后", "标准", "偏前", "最前"],
    "woman_nozzle": ["最后", "偏后", "标准", "偏前", "最前"],
    "wide_wash": ["1 档", "2 档", "3 档", "4 档", "5 档"],
}

#: 档位字段 -> 取值基数（1 表示从 1 开始，0 表示从 0 开始）
LEVEL_BASE: dict[str, int] = {
    "water_temp": 0,
    "seat_temp": 0,
    "air_temp": 0,
    "hip_pressure": 1,
    "woman_pressure": 1,
    "hip_nozzle": 1,
    "woman_nozzle": 1,
    "wide_wash": 1,
}

#: 档位字段 -> ToiletState 属性名
LEVEL_ATTR: dict[str, str] = {
    "water_temp": "water_temp",
    "seat_temp": "seat_temp",
    "air_temp": "air_temp",
    "hip_pressure": "hip_pressure",
    "woman_pressure": "woman_pressure",
    "hip_nozzle": "hip_nozzle",
    "woman_nozzle": "woman_nozzle",
    "wide_wash": "wide_wash",
}

#: 状态上报位 -> ToiletState 属性名（开关类）
SWITCH_ATTR: dict[str, str] = {
    "auto_flush": "auto_flush",
    "auto_temp": "auto_temp",
    "auto_cover": "auto_cover",
    "light_sensor": "light_sensor",
    "foot_sensor": "foot_sensor",
    "pre_wetting": "pre_wetting",
    "close_cover_flush": "close_cover_flush",
}


def state_dict(st: ToiletState) -> dict[str, Any]:
    """给实体取值用的扁平字典."""
    return {
        "work_mode": st.work_mode,
        "work_text": st.work_text,
        "on_seat": st.on_seat,
        "cover_open": st.cover_open,
        "ring_open": st.ring_open,
        "flush_small": st.flushing_small,
        "flush_large": st.flushing_large,
        "flushing": st.flushing,
        "fault": st.fault,
        "faults": {k: v for k, v in st.faults.items() if v},
        "filter_level": st.filter_level,
        "remain_time": st.remain_time,
        "active": st.active,
        **{attr: getattr(st, attr) for attr in LEVEL_ATTR.values()},
        **{attr: getattr(st, attr) for attr in SWITCH_ATTR.values()},
    }
