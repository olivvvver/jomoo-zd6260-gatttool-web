"""jomoo_zd6260_ble 常量定义."""

from __future__ import annotations

import logging

DOMAIN = "jomoo_zd6260_ble"

CONF_ADDRESS = "address"

# 九牧 ZD6260（I30pro）出厂默认 MAC 占位，可在配置流程中修改
DEFAULT_ADDRESS = ""

# 空闲多久自动断开（把 BLE 让给手机小程序；同一时间只能有一个中心设备）
IDLE_DISCONNECT_SECONDS = 60

LOGGER = logging.getLogger(__package__)
