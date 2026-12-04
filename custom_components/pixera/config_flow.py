"""Config flow for Pixera."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import PixeraClient, PixeraError
from .const import (
    CONF_BUTTON_PLAY,
    CONF_MODE,
    DEFAULT_MODE,
    DEFAULT_PORT,
    DOMAIN,
    MODE_DL,
    MODE_TCP,
)


def _schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=65535)
            ),
            vol.Required(CONF_MODE, default=defaults.get(CONF_MODE, DEFAULT_MODE)): SelectSelector(
                SelectSelectorConfig(
                    options=[MODE_TCP, MODE_DL],
                    translation_key="mode",
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
        }
    )


async def _validate(data: dict[str, Any]) -> int:
    client = PixeraClient(data[CONF_HOST], data[CONF_PORT], data[CONF_MODE])
    try:
        return await client.get_api_revision()
    finally:
        await client.close()


class PixeraConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Pixera."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return PixeraOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(
                f"{user_input[CONF_HOST]}:{user_input[CONF_PORT]}"
            )
            self._abort_if_unique_id_configured()
            try:
                await _validate(user_input)
            except PixeraError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(
                    title=f"Pixera {user_input[CONF_HOST]}", data=user_input
                )
        return self.async_show_form(
            step_id="user", data_schema=_schema(user_input or {}), errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await _validate(user_input)
            except PixeraError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=f"{user_input[CONF_HOST]}:{user_input[CONF_PORT]}",
                    title=f"Pixera {user_input[CONF_HOST]}",
                    data=user_input,
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_schema(user_input or dict(entry.data)),
            errors=errors,
        )


class PixeraOptionsFlow(OptionsFlow):
    """Options: whether cue buttons also start playback."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_BUTTON_PLAY,
                        default=self.config_entry.options.get(CONF_BUTTON_PLAY, False),
                    ): bool,
                }
            ),
        )
