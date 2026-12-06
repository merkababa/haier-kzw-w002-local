"""Tests for the Home Assistant glue (__init__.py, climate.py, translations) against stubs."""
import asyncio
import json
import os
import sys
import threading
import unittest
from unittest import mock

import ha_stubs
import support
from fake_unit import FakeUnit
from support import wait_until

pkg = ha_stubs.load_integration()
climate = sys.modules["haier_kzw_w002.climate"]
dev_mod = sys.modules["haier_kzw_w002.haier_ac"]


def worker_threads():
    return [t for t in threading.enumerate() if t.name.startswith("haier-ac") and t.is_alive()]


class SetupUnload(unittest.TestCase):
    def setUp(self):
        self.unit = FakeUnit()
        port = self.unit.port

        def factory(host, mac, hass):
            return dev_mod.HaierAC(host, mac, hass, port=port, **support.FAST)

        self.patch = mock.patch.object(pkg, "HaierAC", side_effect=factory)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.unit.stop()
        self.assertEqual(worker_threads(), [])

    def test_setup_then_unload_leaves_nothing_running(self):
        hass = ha_stubs.FakeHass()
        entry = ha_stubs.ConfigEntry("e1", {"host": "127.0.0.1", "mac": support.MAC, "name": "AC"})

        async def scenario():
            self.assertTrue(await pkg.async_setup_entry(hass, entry))
            device = hass.data[pkg.DOMAIN]["e1"]
            ok = await asyncio.get_running_loop().run_in_executor(
                None, lambda: wait_until(lambda: device.available))
            self.assertTrue(ok)
            self.assertTrue(await pkg.async_unload_entry(hass, entry))
            return device

        device = asyncio.run(scenario())
        self.assertEqual(hass.config_entries.forwarded, [("e1", ["climate"])])
        self.assertNotIn("e1", hass.data[pkg.DOMAIN])
        self.assertEqual(worker_threads(), [], "unload left the worker thread running")
        self.assertTrue(wait_until(lambda: self.unit.open_connections == 0, timeout=1.0))
        self.assertFalse(device.available)

    def test_failed_platform_setup_stops_device(self):
        hass = ha_stubs.FakeHass()
        entry = ha_stubs.ConfigEntry("e1", {"host": "127.0.0.1", "mac": support.MAC, "name": "AC"})

        async def boom(entry, platforms):
            raise RuntimeError("platform setup failed")

        hass.config_entries.async_forward_entry_setups = boom
        with self.assertRaises(RuntimeError):
            asyncio.run(pkg.async_setup_entry(hass, entry))
        self.assertEqual(worker_threads(), [])
        self.assertNotIn("e1", hass.data[pkg.DOMAIN])

    def test_reload_keeps_a_single_connection(self):
        hass = ha_stubs.FakeHass()
        entry = ha_stubs.ConfigEntry("e1", {"host": "127.0.0.1", "mac": support.MAC, "name": "AC"})

        async def scenario():
            for _ in range(3):
                await pkg.async_setup_entry(hass, entry)
                device = hass.data[pkg.DOMAIN]["e1"]
                await asyncio.get_running_loop().run_in_executor(
                    None, lambda: wait_until(lambda: device.available))
                await pkg.async_unload_entry(hass, entry)
            await pkg.async_setup_entry(hass, entry)
            device = hass.data[pkg.DOMAIN]["e1"]
            await asyncio.get_running_loop().run_in_executor(
                None, lambda: wait_until(lambda: device.available))
            self.assertEqual(len(worker_threads()), 1)
            self.assertTrue(wait_until(lambda: self.unit.open_connections == 1, timeout=1.0))
            await pkg.async_unload_entry(hass, entry)

        asyncio.run(scenario())


class ClimateEntityGlue(unittest.TestCase):
    def make(self):
        hass = ha_stubs.FakeHass()
        device = dev_mod.HaierAC("127.0.0.1", support.MAC, hass, port=support.free_port(), **support.FAST)
        entity = climate.HaierClimateEntity(device, "AC")
        return hass, device, entity

    def test_available_follows_device(self):
        _, device, entity = self.make()
        device.available = False
        self.assertFalse(entity.available)
        device.available = True
        self.assertTrue(entity.available)

    def test_native_temperature_names(self):
        _, device, entity = self.make()
        cls = climate.HaierClimateEntity
        for old in ("current_temperature", "target_temperature", "_attr_temperature_unit"):
            self.assertNotIn(old, cls.__dict__, f"deprecated name {old} still defined")
        self.assertEqual(cls._attr_native_temperature_unit, "°C")
        device.cur_temp, device.trg_temp = 21.0, 26.0
        self.assertEqual(entity.native_current_temperature, 21.0)
        self.assertEqual(entity.native_target_temperature, 26.0)

    def test_service_failures_become_homeassistant_errors(self):
        _, device, entity = self.make()  # device never started: not connected
        device.power = True
        calls = [
            entity.async_turn_on(),
            entity.async_turn_off(),
            entity.async_set_hvac_mode(climate.HVACMode.COOL),
            entity.async_set_hvac_mode(climate.HVACMode.OFF),
            entity.async_set_temperature(temperature=22),
            entity.async_set_fan_mode("low"),
            entity.async_set_swing_mode("vertical"),
        ]
        for coro in calls:
            with self.assertRaises(ha_stubs.HomeAssistantError):
                asyncio.run(coro)

    def test_callback_registered_and_removed(self):
        _, device, entity = self.make()
        asyncio.run(entity.async_added_to_hass())
        self.assertEqual(len(device.callbacks), 1)
        asyncio.run(entity.async_will_remove_from_hass())
        self.assertEqual(device.callbacks, [])

    def test_entity_behaviour_unchanged(self):
        _, device, entity = self.make()
        device.power = False
        self.assertEqual(entity.hvac_mode, climate.HVACMode.OFF)
        device.power, device.mode, device.fan = True, 3, 0
        self.assertEqual(entity.hvac_mode, climate.HVACMode.FAN_ONLY)
        self.assertEqual(entity.fan_mode, "high")
        self.assertEqual(entity.fan_modes, ["low", "medium", "high"])
        self.assertEqual(entity._attr_unique_id, f"haier_climate_{support.MAC}")
        self.assertEqual((entity._attr_min_temp, entity._attr_max_temp), (16.0, 30.0))


class Translations(unittest.TestCase):
    def test_en_json_matches_strings_json(self):
        with open(os.path.join(support.PKG_DIR, "translations", "en.json"), encoding="utf-8") as f:
            en = json.load(f)
        with open(os.path.join(support.PKG_DIR, "strings.json"), encoding="utf-8") as f:
            strings = json.load(f)
        self.assertEqual(en, strings)
        self.assertEqual(set(en["config"]["step"]["user"]["data"]), {"host", "mac", "name"})
        self.assertIn("invalid_mac", en["config"]["error"])

    def test_manifest_has_no_requirements(self):
        with open(os.path.join(support.PKG_DIR, "manifest.json"), encoding="utf-8") as f:
            manifest = json.load(f)
        self.assertEqual(manifest["requirements"], [])
        self.assertEqual(manifest["domain"], "haier_kzw_w002")


class PureModule(unittest.TestCase):
    def test_haier_ac_does_not_import_homeassistant(self):
        with open(os.path.join(support.PKG_DIR, "haier_ac.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("homeassistant", src.replace("Home Assistant", ""))


if __name__ == "__main__":
    unittest.main()
