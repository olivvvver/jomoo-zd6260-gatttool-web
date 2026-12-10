"""九牧 ZD6260 BLE 连接管理（手动连接 + 空闲超时断开）."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

from bleak.exc import BleakError
from bleak_retry_connector import (
    BleakClientWithServiceCache,
    close_stale_connections_by_address,
    establish_connection,
)

from homeassistant.components.bluetooth import (
    async_ble_device_from_address,
    async_discovered_service_info,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later

from .const import IDLE_DISCONNECT_SECONDS, LOGGER
from .protocol import (
    CHARACTERISTIC_UUID,
    ToiletState,
    apply_frame,
    query_state_frame,
)

#: 连接后等“参数快照”的时间（小程序是发 E2 查询后 1s / 1.5s 各补一次）
READY_TIMEOUT = 3.0


class JomooBleClient:
    """维护到马桶的 GATT 连接，把上报帧合并成 ToiletState."""

    def __init__(self, hass: HomeAssistant, address: str) -> None:
        self.hass = hass
        self.address = address
        self.on_state: Callable[[ToiletState], None] | None = None
        self.on_connectivity: Callable[[bool], None] | None = None
        self.state = ToiletState()
        self._client: BleakClientWithServiceCache | None = None
        self._lock = asyncio.Lock()
        self._frame_event = asyncio.Event()
        self._settings_event = asyncio.Event()
        self._idle_unsub: Callable[[], None] | None = None
        self._last_frames: list[str] = []

    # ------------------------------------------------------------------ 连接
    @property
    def connected(self) -> bool:
        return self._client is not None and self._client.is_connected

    async def async_connect(self) -> None:
        """连接并订阅 FFE1 通知，然后发一次状态查询."""
        if self.connected:
            return

        try:
            await close_stale_connections_by_address(self.address)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("清理残留连接失败: %s", err)

        info = self._best_service_info() or async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if info is None:
            raise HomeAssistantError(
                f"蓝牙范围内未找到 {self.address}，请确认 HA 蓝牙适配器/ESPHome 代理可连接"
            )

        device = self._as_ble_device(info)
        LOGGER.debug(
            "开始连接 %s（name=%s, rssi=%s）",
            self.address,
            getattr(info, "name", None),
            getattr(info, "rssi", None),
        )

        try:
            client = await establish_connection(
                BleakClientWithServiceCache,
                device,
                self.address,
                max_attempts=3,
                ble_device_callback=self._best_fresh_device,
                disconnected_callback=self._handle_disconnect,
            )
            await client.start_notify(CHARACTERISTIC_UUID, self._handle_notify)
        except Exception as err:  # noqa: BLE001
            LOGGER.warning("连接 %s 失败: %r", self.address, err, exc_info=True)
            raise HomeAssistantError(f"连接马桶失败：{err or type(err).__name__}") from err

        self._client = client
        self._notify_connectivity(True)
        self._schedule_idle_disconnect()
        LOGGER.debug("%s 已连接", self.address)

    async def async_ready(self, timeout: float = READY_TIMEOUT) -> bool:
        """确保已连接并拿到了参数快照（FA/E2）。返回是否就绪."""
        if not self.connected:
            await self.async_connect()
        if self.state.has_settings:
            return True

        self._settings_event.clear()
        await self._write(query_state_frame())
        for _delay in (1.0, 0.5):
            try:
                await asyncio.wait_for(self._settings_event.wait(), timeout)
                return True
            except asyncio.TimeoutError:
                if not self.connected:
                    return False
                await self._write(query_state_frame())
        return self.state.has_settings

    # ------------------------------------------------------------------ 发送
    async def async_send(self, frame: bytes, *, need_state: bool = True) -> None:
        """下发一帧；``need_state`` 时先确保拿到了真实参数（避免回写全 0）."""
        async with self._lock:
            if need_state and not await self.async_ready():
                raise HomeAssistantError(
                    "还没拿到马桶状态，无法下发（否则会把档位刷成 0）。"
                    "请先点「刷新状态」，或确认马桶蓝牙没被手机小程序占用"
                )
            if not self.connected:
                await self.async_connect()
            await self._write(frame)
            self._schedule_idle_disconnect()

    async def _write(self, frame: bytes) -> None:
        assert self._client is not None
        LOGGER.debug("%s 下发 %s", self.address, frame.hex())
        try:
            await self._client.write_gatt_char(
                CHARACTERISTIC_UUID, frame, response=False
            )
        except BleakError as err:
            await self._drop_connection()
            raise HomeAssistantError(f"指令下发失败：{err}") from err

    async def async_refresh(self, timeout: float = 2.0) -> bool:
        """主动查询一次状态（E2 查询会带回 FA/E9/E2 三连帧）."""
        async with self._lock:
            if not self.connected:
                await self.async_connect()
            self._frame_event.clear()
            await self._write(query_state_frame())
            self._schedule_idle_disconnect()
            try:
                await asyncio.wait_for(self._frame_event.wait(), timeout)
            except asyncio.TimeoutError:
                LOGGER.debug("等待 %s 状态上报超时", self.address)
                return False
            return True

    async def async_connect_now(self) -> bool:
        """“连接”按钮：连接并拉一次状态."""
        async with self._lock:
            return await self.async_ready()

    async def async_disconnect(self) -> None:
        if self._idle_unsub is not None:
            self._idle_unsub()
            self._idle_unsub = None
        await self._drop_connection()

    # ------------------------------------------------------------------ 内部
    async def _drop_connection(self) -> None:
        client, self._client = self._client, None
        if client is None:
            return
        try:
            await client.disconnect()
        except BleakError:
            pass
        self._notify_connectivity(False)

    def _schedule_idle_disconnect(self) -> None:
        if self._idle_unsub is not None:
            self._idle_unsub()
        self._idle_unsub = async_call_later(
            self.hass, IDLE_DISCONNECT_SECONDS, self._idle_disconnect
        )

    @callback
    def _idle_disconnect(self, _now=None) -> None:
        self._idle_unsub = None
        self.hass.async_create_task(self.async_disconnect())

    @callback
    def _handle_disconnect(self, _client) -> None:
        self._client = None
        self._notify_connectivity(False)

    def _notify_connectivity(self, connected: bool) -> None:
        if self.on_connectivity is not None:
            self.on_connectivity(connected)

    def _handle_notify(self, _char, data: bytearray) -> None:
        raw = bytes(data)
        name = apply_frame(self.state, raw)
        if name is None:
            LOGGER.debug("%s 忽略帧 %s", self.address, raw.hex())
            return
        self._last_frames.append(name)
        del self._last_frames[:-12]
        LOGGER.debug("%s 收到 %s 帧：%s", self.address, name, raw.hex())
        if self.state.has_settings:
            self._settings_event.set()
        self._frame_event.set()
        if self.on_state is not None:
            self.on_state(self.state)

    # ------------------------------------------------------------- 广播缓存
    def _matching_infos(self) -> list:
        now = time.monotonic()
        try:
            return [
                info
                for info in async_discovered_service_info(self.hass, connectable=True)
                if info.address.upper() == self.address.upper()
                and getattr(info, "time", now) >= now - 120
            ]
        except Exception as err:  # noqa: BLE001
            LOGGER.warning("读取广播缓存失败: %s", err)
            return []

    def _best_service_info(self):
        infos = self._matching_infos()
        if not infos:
            return None
        local = [info for info in infos if str(info.source).lower().startswith("hci")]
        return local[0] if local else infos[0]

    @staticmethod
    def _as_ble_device(info):
        device = getattr(info, "device", None)
        return device if device is not None else info

    def _best_fresh_device(self):
        info = self._best_service_info() or async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        return self._as_ble_device(info) if info is not None else None
