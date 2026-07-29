import logging
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from .haier_ac import HaierAC

_LOGGER = logging.getLogger(__name__)
DOMAIN = "haier_kzw_w002"

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    host = entry.data["host"]
    mac = entry.data["mac"]
    
    # Passing hass object for thread-safe callbacks
    device = HaierAC(host, mac, hass)
    await device.start()
    
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = device
    
    await hass.config_entries.async_forward_entry_setups(entry, ["climate"])
    return True

async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, ["climate"])
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
    return unload_ok