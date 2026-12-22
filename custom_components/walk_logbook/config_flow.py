"""UI configuration for Walk Logbook."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    DateTimeSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
)
from homeassistant.helpers.config_validation import datetime as cv_datetime
from homeassistant.util import dt as dt_util, slugify

from .compat import vol
from .const import (
    CONF_DEPARTURE_DELAY,
    CONF_DOOR,
    CONF_DOOR_WINDOW,
    CONF_EVENT_TYPES,
    CONF_HOME_SSIDS,
    CONF_MAX_WALK,
    CONF_MIN_WALK,
    CONF_NOTIFY,
    CONF_PHONE,
    CONF_RETURN_DELAY,
    CONF_SSID_SENSOR,
    CONF_ZONE,
    DEFAULTS,
    DOMAIN,
    EVENT_TYPES,
)


def _num(low: int, high: int, unit: str) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=low, max=high, step=1, unit_of_measurement=unit, mode=NumberSelectorMode.BOX
        )
    )


def _opt(key: str, values: dict[str, Any]):
    """Optional entity field that keeps its previous value as the default."""
    if values.get(key):
        return vol.Optional(key, description={"suggested_value": values[key]})
    return vol.Optional(key)


def _entities_schema(values: dict[str, Any], *, with_name: bool) -> vol.Schema:
    schema: dict[Any, Any] = {}
    if with_name:
        schema[vol.Required(CONF_NAME, default=values.get(CONF_NAME, "Dog"))] = TextSelector()
    schema[vol.Required(CONF_PHONE, default=values.get(CONF_PHONE, vol.UNDEFINED))] = (
        EntitySelector(EntitySelectorConfig(domain=["device_tracker", "person"]))
    )
    schema[vol.Required(CONF_SSID_SENSOR, default=values.get(CONF_SSID_SENSOR, vol.UNDEFINED))] = (
        EntitySelector(EntitySelectorConfig(domain="sensor"))
    )
    schema[_opt(CONF_DOOR, values)] = EntitySelector(EntitySelectorConfig(domain="binary_sensor"))
    schema[_opt(CONF_ZONE, values)] = EntitySelector(EntitySelectorConfig(domain="zone"))
    schema[_opt(CONF_NOTIFY, values)] = EntitySelector(EntitySelectorConfig(domain="notify"))
    return vol.Schema(schema)


def _details_schema(values: dict[str, Any], suggested_ssids: list[str]) -> vol.Schema:
    d = {**DEFAULTS, **values}
    ssids = values.get(CONF_HOME_SSIDS) or suggested_ssids
    return vol.Schema(
        {
            vol.Required(CONF_HOME_SSIDS, default=ssids): SelectSelector(
                SelectSelectorConfig(options=list(ssids), multiple=True, custom_value=True)
            ),
            vol.Optional(CONF_EVENT_TYPES, default=d[CONF_EVENT_TYPES]): SelectSelector(
                SelectSelectorConfig(
                    options=EVENT_TYPES, multiple=True, translation_key=CONF_EVENT_TYPES
                )
            ),
            vol.Required(CONF_DEPARTURE_DELAY, default=d[CONF_DEPARTURE_DELAY]): _num(0, 600, "s"),
            vol.Required(CONF_RETURN_DELAY, default=d[CONF_RETURN_DELAY]): _num(0, 600, "s"),
            vol.Required(CONF_DOOR_WINDOW, default=d[CONF_DOOR_WINDOW]): _num(1, 120, "min"),
            vol.Required(CONF_MIN_WALK, default=d[CONF_MIN_WALK]): _num(0, 120, "min"),
            vol.Required(CONF_MAX_WALK, default=d[CONF_MAX_WALK]): _num(5, 1440, "min"),
        }
    )


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    """Drop blank optional values and coerce numbers selectors return as floats."""
    out = {k: v for k, v in data.items() if v not in (None, "", [])}
    # An empty selection is meaningful here ("walks only"), so keep it.
    if CONF_EVENT_TYPES in data:
        out[CONF_EVENT_TYPES] = list(data[CONF_EVENT_TYPES] or [])
    for key in (CONF_DEPARTURE_DELAY, CONF_RETURN_DELAY, CONF_DOOR_WINDOW, CONF_MIN_WALK, CONF_MAX_WALK):
        if key in out:
            out[key] = int(out[key])
    return out


class _FlowMixin:
    """Steps shared by the config flow and the options flow."""

    hass: Any
    _data: dict[str, Any]

    def _current_ssid(self) -> list[str]:
        state = self.hass.states.get(self._data.get(CONF_SSID_SENSOR, ""))
        if state and state.state.lower() not in ("unknown", "unavailable", "not connected", "<not connected>", ""):
            return [state.state]
        return []

    def _validate_details(self, user_input: dict[str, Any]) -> dict[str, str]:
        errors: dict[str, str] = {}
        if not user_input.get(CONF_HOME_SSIDS):
            errors[CONF_HOME_SSIDS] = "no_home_ssid"
        elif user_input[CONF_MIN_WALK] * 60 >= user_input[CONF_MAX_WALK] * 60:
            errors[CONF_MIN_WALK] = "min_ge_max"
        return errors


class WalkLogbookConfigFlow(_FlowMixin, ConfigFlow, domain=DOMAIN):
    """Two steps: which entities, then Wi-Fi names and timings."""

    VERSION = 1

    def __init__(self) -> None:
        self._data = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Pick the name and the source entities."""
        if user_input is not None:
            await self.async_set_unique_id(slugify(user_input[CONF_NAME]))
            self._abort_if_unique_id_configured()
            self._data = _clean(user_input)
            return await self.async_step_details()
        return self.async_show_form(
            step_id="user", data_schema=_entities_schema(self._data, with_name=True)
        )

    async def async_step_details(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Pick home Wi-Fi names and thresholds."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._validate_details(user_input)
            if not errors:
                data = {**self._data, **_clean(user_input)}
                return self.async_create_entry(title=data[CONF_NAME], data=data)
        return self.async_show_form(
            step_id="details",
            data_schema=_details_schema(user_input or {}, self._current_ssid()),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> WalkLogbookOptionsFlow:
        """Return the options flow."""
        return WalkLogbookOptionsFlow()


def _local_time(timestamp: float) -> str:
    return dt_util.as_local(dt_util.utc_from_timestamp(timestamp)).strftime("%Y-%m-%d %H:%M:%S")


class WalkLogbookOptionsFlow(_FlowMixin, OptionsFlowWithReload):
    """Re-edit everything except the name."""

    _data: dict[str, Any]

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="init", menu_options=["pick_walk", "entities"])

    async def async_step_pick_walk(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            self._walk = self._choices[user_input["walk"]]
            self._original = (self._walk.start, self._walk.end)
            return await self.async_step_edit_walk()
        history = self.config_entry.runtime_data.engine.state.history
        if not history:
            return self.async_abort(reason="no_walks")
        self._choices = {str(i): walk for i, walk in enumerate(reversed(history))}
        options = []
        for key, walk in self._choices.items():
            start, end = (_local_time(ts) for ts in (walk.start, walk.end))
            options.append({"value": key, "label": f"{start} – {end} ({walk.source})"})
        return self.async_show_form(step_id="pick_walk", data_schema=vol.Schema({
            vol.Required("walk"): SelectSelector(SelectSelectorConfig(options=options))
        }))

    async def async_step_edit_walk(self, user_input=None) -> ConfigFlowResult:
        manager = self.config_entry.runtime_data
        if not any(item is self._walk for item in manager.engine.state.history) or (
            self._walk.start, self._walk.end
        ) != self._original:
            return self.async_abort(reason="walk_changed")
        defaults = {key: _local_time(ts) for key, ts in zip(("start", "end"), self._original)}
        errors = {}
        if user_input is not None:
            start, end = (
                original if user_input[key] == defaults[key]
                else dt_util.as_utc(cv_datetime(user_input[key])).timestamp()
                for key, original in zip(("start", "end"), self._original)
            )
            if end > start:
                manager.edit_walk(self._walk, start, end)
                return self.async_abort(reason="walk_saved")
            errors["end"] = "end_before_start"
        return self.async_show_form(step_id="edit_walk", errors=errors, data_schema=vol.Schema({
            vol.Required(key, default=(user_input or defaults)[key]): DateTimeSelector()
            for key in ("start", "end")
        }))

    async def async_step_entities(self, user_input=None) -> ConfigFlowResult:
        """Entities."""
        merged = {**self.config_entry.data, **self.config_entry.options}
        if user_input is not None:
            self._data = _clean(user_input)
            return await self.async_step_details()
        self._data = merged
        return self.async_show_form(
            step_id="entities", data_schema=_entities_schema(merged, with_name=False)
        )

    async def async_step_details(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Wi-Fi names and thresholds."""
        merged = {**self.config_entry.data, **self.config_entry.options}
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._validate_details(user_input)
            if not errors:
                return self.async_create_entry(data={**self._data, **_clean(user_input)})
        return self.async_show_form(
            step_id="details",
            data_schema=_details_schema(user_input or merged, self._current_ssid()),
            errors=errors,
        )
