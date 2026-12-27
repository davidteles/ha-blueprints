"""System blueprints: iPhone widgets, reloading an integration that is down, restarting a bulb."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from homeassistant.helpers import entity_registry as er

from .conftest import settle

# --- Refresh iPhone widgets ----------------------------------------------------------------

BATTERY = "sensor.car_battery"


@pytest.fixture
async def widget(hass, load_blueprint, notify):
    hass.states.async_set(BATTERY, "50")
    await load_blueprint("system/refresh_iphone_widgets.yaml", {
        "entities": [BATTERY], "notify_actions": "notify.phone"})
    return notify


async def test_widget_first_change_at_once_and_the_last_one_after_the_gap(hass, widget, later):
    for value in ("51", "52", "53"):
        hass.states.async_set(BATTERY, value)
        await later(minutes=1)
    assert len(widget) == 1, "at most one refresh every 5 minutes"
    await later(minutes=3)
    assert len(widget) == 2, "the widget must not keep showing 51"
    await later(minutes=30)
    assert len(widget) == 2 and widget[-1].data["message"] == "update_widgets"


async def test_widget_single_change_is_one_refresh(hass, widget, later):
    hass.states.async_set(BATTERY, "51")
    await later(minutes=30)
    assert len(widget) == 1


async def test_widget_new_value_after_a_dropout(hass, widget, later):
    hass.states.async_set(BATTERY, "unavailable")
    await later(minutes=10)
    assert not widget
    hass.states.async_set(BATTERY, "80")
    await later(minutes=1)
    assert len(widget) == 1


# --- Reload a cloud integration that has gone mostly offline ----------------------------------

@pytest.fixture
async def cloud(hass, load_blueprint, notify, freezer):
    """Two integrations with four entities each; returns a function that sets the state of one."""
    freezer.move_to("2026-12-01 10:10:00+00:00")
    registry, entities = er.async_get(hass), {}
    for name in ("tado", "netatmo"):
        entry = MockConfigEntry(domain=name, title=name, entry_id=f"{name}_entry")
        entry.add_to_hass(hass)
        entities[name] = [
            registry.async_get_or_create("sensor", name, f"{name}{n}", config_entry=entry).entity_id for n in range(4)]
        # Switched off in the settings: it has no state and must not count.
        for n in range(6):
            registry.async_get_or_create("sensor", name, f"{name}_off{n}", config_entry=entry,
                                         disabled_by=er.RegistryEntryDisabler.USER)

    def _set(name: str, state: str) -> None:
        for entity in entities[name]:
            hass.states.async_set(entity, state)

    _set("tado", "20")
    _set("netatmo", "20")
    await load_blueprint("system/reload_unavailable_integration.yaml", {
        "integrations": "tado, netatmo", "notify_action": "notify.phone"})
    reloads = async_mock_service(hass, "homeassistant", "reload_config_entry")
    return _set, reloads, notify


async def _hours(later, hours: float) -> None:
    for _ in range(int(hours * 12)):
        await later(minutes=5)


def _titles(notify) -> list[str]:
    return [c.data["title"] for c in notify]


async def test_reload_helps(hass, cloud, later):
    set_state, reloads, sent = cloud
    set_state("tado", "unavailable")
    await _hours(later, 0.3)
    assert not reloads
    await _hours(later, 0.6)
    assert len(reloads) == 1
    set_state("tado", "21")
    await _hours(later, 3)
    assert len(reloads) == 1 and _titles(sent) == ["🔄 Reloading tado", "✅ tado is back"]


async def test_only_the_account_that_is_down_is_reloaded(hass, cloud, later):
    """By entry: reloading by entity stops working in Home Assistant 2027.4."""
    set_state, reloads, _ = cloud
    other = MockConfigEntry(domain="tado", title="Holiday home", entry_id="tado_other_account")
    other.add_to_hass(hass)
    extra = er.async_get(hass).async_get_or_create("sensor", "tado", "other", config_entry=other)
    hass.states.async_set(extra.entity_id, "18")
    set_state("tado", "unavailable")
    await _hours(later, 1)
    assert [c.data for c in reloads] == [{"entry_id": "tado_entry"}]


async def test_a_long_outage_is_not_a_reload_every_hour(hass, cloud, later):
    set_state, reloads, sent = cloud
    set_state("tado", "unavailable")
    await _hours(later, 9)
    assert 2 <= len(reloads) <= 4, "it keeps trying, with hours in between"
    assert _titles(sent) == ["🔄 Reloading tado", "⚠️ tado is still down"], "told once"
    set_state("tado", "21")
    await _hours(later, 1)
    assert _titles(sent)[2:] == ["✅ tado is back"], "also when it recovers by itself"


async def test_another_integration_that_fails_meanwhile_does_not_wait(hass, cloud, later):
    set_state, reloads, sent = cloud
    set_state("tado", "unavailable")
    await _hours(later, 1)
    set_state("netatmo", "unavailable")
    await _hours(later, 1.1)
    assert _titles(sent)[2:] == ["🔄 Reloading netatmo", "⚠️ netatmo is still down"]
    assert len(reloads) == 2


async def test_half_of_the_entities_is_not_enough(hass, cloud, later):
    _, reloads, sent = cloud
    hass.states.async_set("sensor.tado_tado0", "unavailable")
    hass.states.async_set("sensor.tado_tado1", "unavailable")
    await _hours(later, 2)
    assert not reloads and not sent


# --- Restart a bulb -----------------------------------------------------------------------------

BULB, RELAY = "light.desk_bulb", "switch.desk_relay"


@pytest.fixture
async def desk(hass, load_blueprint):
    hass.states.async_set(BULB, "on")
    hass.states.async_set(RELAY, "on")
    calls = {f"{domain}.{name}": async_mock_service(hass, domain, name)
             for domain in ("switch", "light") for name in ("turn_on", "turn_off")}
    await load_blueprint("system/restart_offline_bulb.yaml", {"bulb": BULB, "relay": RELAY})
    return calls


async def test_bulb_dropped_offline_is_power_cycled(hass, desk, later):
    hass.states.async_set(BULB, "unavailable")
    await later(seconds=31)
    assert len(desk["switch.turn_off"]) == 1
    await later(seconds=3)
    assert len(desk["switch.turn_on"]) == 1
    hass.states.async_set(BULB, "on")
    await settle(hass)
    assert len(desk["light.turn_off"]) == 1, "it comes back on after a power cut"


async def test_relay_switched_off_on_purpose_stays_off(hass, desk, later):
    hass.states.async_set(RELAY, "off")
    hass.states.async_set(BULB, "unavailable")
    await later(minutes=2)
    assert not desk["switch.turn_off"] and not desk["switch.turn_on"]
