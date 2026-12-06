import logging
from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import (
    HVACMode, ClimateEntityFeature, FAN_AUTO, FAN_LOW,
    FAN_MEDIUM, FAN_HIGH, SWING_OFF, SWING_VERTICAL
)
from homeassistant.const import UnitOfTemperature, ATTR_TEMPERATURE
from homeassistant.exceptions import HomeAssistantError

from .haier_ac import HaierConnectionError

_LOGGER = logging.getLogger(__name__)

async def async_setup_entry(hass, entry, async_add_entities):
    device = hass.data["haier_kzw_w002"][entry.entry_id]
    async_add_entities([HaierClimateEntity(device, entry.data["name"])])


async def _send(awaitable):
    """Await a device command; a lost connection fails the service call visibly."""
    try:
        await awaitable
    except HaierConnectionError as err:
        raise HomeAssistantError(str(err)) from err


class HaierClimateEntity(ClimateEntity):
    # native_ names: Home Assistant 2026.11+ (old names deprecated, removed in 2027.11)
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS

    # Official Haier limits to fix frontend crashes
    _attr_min_temp = 16.0
    _attr_max_temp = 30.0
    _attr_target_temperature_step = 1.0

    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE |
        ClimateEntityFeature.FAN_MODE |
        ClimateEntityFeature.SWING_MODE |
        ClimateEntityFeature.TURN_OFF |
        ClimateEntityFeature.TURN_ON
    )
    _attr_hvac_modes = [
        HVACMode.OFF, HVACMode.COOL, HVACMode.HEAT,
        HVACMode.DRY, HVACMode.FAN_ONLY, HVACMode.AUTO
    ]
    _attr_swing_modes = [SWING_OFF, SWING_VERTICAL]

    def __init__(self, device, name):
        self._device = device
        self._attr_name = name
        self._attr_unique_id = f"haier_climate_{device.mac}"

    async def async_added_to_hass(self):
        self._device.callbacks.append(self.async_write_ha_state)

    async def async_will_remove_from_hass(self):
        if self.async_write_ha_state in self._device.callbacks:
            self._device.callbacks.remove(self.async_write_ha_state)

    @property
    def available(self):
        return self._device.available

    @property
    def native_current_temperature(self):
        return self._device.cur_temp

    @property
    def native_target_temperature(self):
        return self._device.trg_temp

    @property
    def hvac_mode(self):
        if not self._device.power:
            return HVACMode.OFF
        mapping = {0: HVACMode.AUTO, 1: HVACMode.COOL, 2: HVACMode.HEAT, 3: HVACMode.FAN_ONLY, 4: HVACMode.DRY}
        return mapping.get(self._device.mode, HVACMode.AUTO)

    @property
    def fan_modes(self):
        """Dynamic fan modes: hides 'Auto' when in 'Fan Only' mode."""
        if self.hvac_mode == HVACMode.FAN_ONLY:
            return [FAN_LOW, FAN_MEDIUM, FAN_HIGH]
        return [FAN_AUTO, FAN_LOW, FAN_MEDIUM, FAN_HIGH]

    @property
    def fan_mode(self):
        # Restored the exact mapping from the working version
        mapping = {0: FAN_HIGH, 1: FAN_MEDIUM, 2: FAN_LOW, 3: FAN_AUTO}
        return mapping.get(self._device.fan, FAN_AUTO)

    @property
    def swing_mode(self):
        return SWING_VERTICAL if self._device.swing else SWING_OFF

    async def async_set_hvac_mode(self, hvac_mode):
        if hvac_mode == HVACMode.OFF:
            await self.async_turn_off()
        else:
            mapping = {HVACMode.AUTO: 0, HVACMode.COOL: 1, HVACMode.HEAT: 2, HVACMode.FAN_ONLY: 3, HVACMode.DRY: 4}
            self._device.mode = mapping.get(hvac_mode, 1)

            # Auto fallback for Fan Only mode
            if self._device.mode == 3 and self._device.fan == 3:
                self._device.fan = 0 # Set to High

            await _send(self._device.apply(force_on=True))

    async def async_set_temperature(self, **kwargs):
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp:
            self._device.trg_temp = float(temp)
            if self._device.power:
                await _send(self._device.apply())

    async def async_set_fan_mode(self, fan_mode):
        mapping = {FAN_HIGH: 0, FAN_MEDIUM: 1, FAN_LOW: 2, FAN_AUTO: 3}
        self._device.fan = mapping.get(fan_mode, 3)
        if self._device.power:
            await _send(self._device.apply())

    async def async_set_swing_mode(self, swing_mode):
        self._device.swing = 1 if swing_mode == SWING_VERTICAL else 0
        if self._device.power:
            await _send(self._device.apply())

    async def async_turn_on(self):
        await _send(self._device.apply(force_on=True))

    async def async_turn_off(self):
        await _send(self._device.turn_off())
