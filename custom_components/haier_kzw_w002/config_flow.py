import voluptuous as vol
from homeassistant import config_entries
from .const import DOMAIN, DEFAULT_NAME

class HaierConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            mac_clean = "".join(c for c in user_input["mac"].upper() if c in "0123456789ABCDEF")
            if len(mac_clean) != 12:
                errors["base"] = "invalid_mac"
            else:
                await self.async_set_unique_id(mac_clean)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=user_input["name"], data={"host": user_input["host"], "mac": mac_clean, "name": user_input["name"]})
        return self.async_show_form(step_id="user", data_schema=vol.Schema({vol.Required("host"): str, vol.Required("mac"): str, vol.Optional("name", default=DEFAULT_NAME): str}), errors=errors)