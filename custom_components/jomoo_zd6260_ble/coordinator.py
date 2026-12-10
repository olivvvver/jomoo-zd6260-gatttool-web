"""协调器：把实体操作翻译成 BLE 指令，并维护乐观状态."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .client import JomooBleClient
from .const import DOMAIN, LOGGER
from .protocol import (
    LEVEL_ATTR,
    ORDER_AUTO_TEMP,
    SWITCH_ATTR,
    SWITCH_FRAMES,
    ToiletState,
    action_frame,
    param_frame,
    query_filter_frame,
    query_timer_frame,
    state_dict,
)


class JomooCoordinator(DataUpdateCoordinator[ToiletState]):
    """无轮询：命令下发 / 手动刷新时才连接，状态由设备上报驱动."""

    def __init__(self, hass: HomeAssistant, client: JomooBleClient,
                 entry: ConfigEntry) -> None:
        super().__init__(
            hass, LOGGER, name=f"{DOMAIN}-{client.address}", update_interval=None
        )
        self.client = client
        self.entry = entry
        self.address = client.address
        self.connected = False
        self._optimistic: dict[str, Any] = {}
        self._lock = asyncio.Lock()
        client.on_state = self._handle_state
        client.on_connectivity = self._handle_connectivity

    # ------------------------------------------------------------- 状态读取
    def value(self, key: str) -> Any:
        if key in self._optimistic:
            return self._optimistic[key]
        return state_dict(self.client.state).get(key)

    @callback
    def _handle_connectivity(self, connected: bool) -> None:
        self.connected = connected
        self.async_update_listeners()

    @callback
    def _handle_state(self, state: ToiletState) -> None:
        reported = state_dict(state)
        # 上报值和乐观值一致（或上报里有真实值）时清掉乐观值
        self._optimistic = {
            k: v for k, v in self._optimistic.items() if reported.get(k) != v
        }
        self.data = state
        self.async_update_listeners()

    # ------------------------------------------------------------- 动作/设置
    async def _send_and_refresh(self, frame: bytes, optimistic: dict | None = None) -> None:
        if optimistic:
            self._optimistic.update(optimistic)
            self.async_update_listeners()
        try:
            await self.client.async_send(frame, need_state=True)
        except HomeAssistantError:
            self._optimistic.clear()
            self.async_update_listeners()
            raise
        # 主动拉一次状态（E2 查询 → FA/E9/E2 三连帧）
        refreshed = False
        try:
            refreshed = await self.client.async_refresh(2.0)
        except Exception as err:  # noqa: BLE001
            LOGGER.debug("刷新状态失败：%s", err)
        if refreshed and optimistic:
            # 设备已给出真实值：乐观值退场（若设备没接受，界面会回到真实状态）
            for key in optimistic:
                self._optimistic.pop(key, None)
            self.async_update_listeners()

    async def async_action(self, order: int) -> None:
        """按钮类动作（大冲/小冲/翻盖/清洗…）."""
        async with self._lock:
            await self._send_and_refresh(action_frame(self.client.state, order))

    async def async_set_level(self, key: str, value: int) -> None:
        """档位设置：改镜像状态后整帧重发 0x19."""
        async with self._lock:
            setattr(self.client.state, LEVEL_ATTR[key], value)
            await self._send_and_refresh(param_frame(self.client.state), {key: value})

    async def async_set_switch(self, key: str, on: bool) -> None:
        """开关设置：脚感/预湿润/关盖冲厕走 0x1F，其余走 0x19 参数帧."""
        async with self._lock:
            if key == "auto_temp":
                # 四季温感只有“切换”动作 0x02，没有开关参数
                if bool(self.client.state.auto_temp) == on:
                    return
                await self._send_and_refresh(action_frame(self.client.state, ORDER_AUTO_TEMP))
                return
            if key in SWITCH_FRAMES:
                frame = SWITCH_FRAMES[key][0 if on else 1]
            else:
                setattr(self.client.state, SWITCH_ATTR[key], on)
                frame = param_frame(self.client.state)
            await self._send_and_refresh(frame, {key: on})

    async def async_connect(self) -> bool:
        async with self._lock:
            ok = await self.client.async_connect_now()
            if ok:
                self.data = self.client.state
                self.async_update_listeners()
            return ok

    async def async_disconnect(self) -> None:
        await self.client.async_disconnect()

    async def async_refresh_state(self) -> bool:
        async with self._lock:
            ok = await self.client.async_refresh(2.5)
            if ok:
                self.data = self.client.state
                self.async_update_listeners()
            return ok

    async def async_query_extras(self) -> None:
        """刷新滤芯与倒计时（可选）."""
        async with self._lock:
            try:
                await self.client.async_send(query_filter_frame(), need_state=False)
                await asyncio.sleep(0.2)
                await self.client.async_send(query_timer_frame(), need_state=False)
            except HomeAssistantError as err:
                LOGGER.debug("查询滤芯/倒计时失败：%s", err)
            self.async_update_listeners()
