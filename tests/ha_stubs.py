"""Minimal stand-ins for the Home Assistant modules the integration imports.

Only what the integration touches is modelled. Names and values follow
Home Assistant 2026.12.0 (homeassistant/components/climate/const.py).
"""
import enum
import importlib
import importlib.util
import sys
import types

import support


class HomeAssistantError(Exception):
    pass


class _HVACMode(enum.StrEnum):
    OFF = "off"
    HEAT = "heat"
    COOL = "cool"
    HEAT_COOL = "heat_cool"
    AUTO = "auto"
    DRY = "dry"
    FAN_ONLY = "fan_only"


class _ClimateEntityFeature(enum.IntFlag):
    TARGET_TEMPERATURE = 1
    TARGET_TEMPERATURE_RANGE = 2
    TARGET_HUMIDITY = 4
    FAN_MODE = 8
    PRESET_MODE = 16
    SWING_MODE = 32
    TURN_OFF = 128
    TURN_ON = 256


class ClimateEntity:
    """Records state writes; models only what the tests check."""

    hass = None

    def async_write_ha_state(self):
        self.__dict__.setdefault("state_writes", 0)
        self.state_writes += 1

    @property
    def available(self):
        return True

    async def async_added_to_hass(self):
        pass

    async def async_will_remove_from_hass(self):
        pass


class ConfigEntry:
    def __init__(self, entry_id, data):
        self.entry_id = entry_id
        self.data = data


class ConfigFlow:
    def __init_subclass__(cls, domain=None, **kwargs):
        super().__init_subclass__(**kwargs)
        cls.handler = domain


def _module(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


def install():
    """Register the stub modules in sys.modules (idempotent)."""
    if "homeassistant" in sys.modules and getattr(sys.modules["homeassistant"], "_is_stub", False):
        return
    ha = _module("homeassistant", _is_stub=True)
    ha.config_entries = _module("homeassistant.config_entries", ConfigEntry=ConfigEntry, ConfigFlow=ConfigFlow)
    ha.core = _module("homeassistant.core", HomeAssistant=object, callback=lambda f: f)
    ha.const = _module(
        "homeassistant.const",
        ATTR_TEMPERATURE="temperature",
        UnitOfTemperature=types.SimpleNamespace(CELSIUS="°C", FAHRENHEIT="°F"),
    )
    ha.exceptions = _module("homeassistant.exceptions", HomeAssistantError=HomeAssistantError)
    ha.components = _module("homeassistant.components")
    climate = _module("homeassistant.components.climate", ClimateEntity=ClimateEntity)
    ha.components.climate = climate
    climate.const = _module(
        "homeassistant.components.climate.const",
        HVACMode=_HVACMode,
        ClimateEntityFeature=_ClimateEntityFeature,
        FAN_AUTO="auto", FAN_LOW="low", FAN_MEDIUM="medium", FAN_HIGH="high",
        SWING_OFF="off", SWING_VERTICAL="vertical",
    )
    _module(
        "voluptuous",
        Schema=lambda *a, **k: ("schema", a, k),
        Required=lambda *a, **k: ("required", a, k),
        Optional=lambda *a, **k: ("optional", a, k),
    )


def load_integration():
    """Import the integration package (as 'haier_kzw_w002') against the stubs."""
    install()
    name = "haier_kzw_w002"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, support.PKG_DIR + "/__init__.py", submodule_search_locations=[support.PKG_DIR]
    )
    pkg = importlib.util.module_from_spec(spec)
    sys.modules[name] = pkg
    spec.loader.exec_module(pkg)
    importlib.import_module(name + ".climate")
    importlib.import_module(name + ".config_flow")
    return pkg


class FakeConfigEntries:
    def __init__(self):
        self.forwarded = []
        self.unloaded = []

    async def async_forward_entry_setups(self, entry, platforms):
        self.forwarded.append((entry.entry_id, list(platforms)))

    async def async_unload_platforms(self, entry, platforms):
        self.unloaded.append((entry.entry_id, list(platforms)))
        return True


class FakeHass:
    def __init__(self):
        self.data = {}
        self.config_entries = FakeConfigEntries()
        self.jobs = 0

    def add_job(self, target, *args):
        self.jobs += 1
        target(*args)
