"""Smoke / CO / gas / heat alarm response, and the weather warning push."""
from __future__ import annotations

import asyncio

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.core import CoreState

from .conftest import settle

# --- Alarm response ----------------------------------------------------------------------

SMOKE, CO, GAS, TEST = ("binary_sensor.kitchen_smoke", "binary_sensor.hall_co", "binary_sensor.kitchen_gas",
                        "binary_sensor.self_test")
CLASSES = {SMOKE: ("smoke", "Kitchen Smoke"), CO: ("carbon_monoxide", "Hall CO"), GAS: ("gas", "Kitchen Gas")}
BLIND, SHUTTER = "cover.bedroom_blind", "cover.old_shutter"


def alarm(hass, entity: str, state: str) -> None:
    device_class, name = CLASSES[entity]
    hass.states.async_set(entity, state, {"device_class": device_class, "friendly_name": name})


@pytest.fixture
async def house(hass, load_blueprint, notify):
    calls = {f"{domain}.{name}": async_mock_service(hass, domain, name) for domain, name in (
        ("light", "turn_on"), ("cover", "set_cover_position"), ("cover", "open_cover"), ("tts", "speak"))}
    for entity in CLASSES:
        alarm(hass, entity, "off")
    hass.states.async_set(TEST, "off")
    hass.states.async_set(BLIND, "closed", {"current_position": 0})
    hass.states.async_set(SHUTTER, "closed")  # a simple one that doesn't know its position
    await load_blueprint("safety/smoke_co_heat_response.yaml", {
        "alarms": [SMOKE, CO, GAS], "ignore_while": [TEST], "escape_lights": {"entity_id": "light.hall"},
        "red_lights": {"entity_id": "light.bedroom"}, "covers": [BLIND, SHUTTER], "tts": "tts.voice",
        "speakers": ["media_player.home"], "notify_action": "notify.phone"})
    return calls


async def test_smoke(hass, house, notify, later):
    alarm(hass, SMOKE, "on")
    await later(seconds=6)
    [push] = notify
    assert push.data["title"] == "🔥 Smoke alarm"
    assert push.data["data"]["push"]["sound"]["critical"] == 1, "rings on a silent iPhone"
    assert push.data["data"]["channel"] == "alarm_stream", "rings on a silent Android phone"
    assert [c.data["entity_id"] for c in house["light.turn_on"]] == [["light.hall"], ["light.bedroom"]]
    assert [c.data["entity_id"] for c in house["cover.set_cover_position"]] == [[BLIND]]
    assert [c.data["entity_id"] for c in house["cover.open_cover"]] == [[SHUTTER]]
    assert "Smoke detected" in house["tts.speak"][0].data["message"]


async def test_gas_switches_nothing(hass, house, notify, later):
    """A light switch or a motor can make a spark."""
    alarm(hass, GAS, "on")
    await later(seconds=6)
    assert notify[0].data["title"] == "🔥 Gas alarm"
    assert "monoxide" not in str(notify[0].data) + house["tts.speak"][0].data["message"]
    assert "Gas detected" in house["tts.speak"][0].data["message"]
    assert not house["light.turn_on"] and not house["cover.set_cover_position"] and not house["cover.open_cover"]


async def test_second_alarm_while_the_first_response_is_running(hass, house, notify, later):
    release = asyncio.Event()

    async def _slow_lights(call) -> None:
        await release.wait()

    hass.services.async_register("light", "turn_on", _slow_lights)
    alarm(hass, SMOKE, "on")
    await later(seconds=6)
    alarm(hass, CO, "on")
    await later(seconds=6)
    release.set()
    await settle(hass)
    assert [c.data["title"] for c in notify] == ["🔥 Smoke alarm", "🔥 Carbon monoxide alarm"]
    assert len({c.data["data"]["tag"] for c in notify}) == 2, "one doesn't replace the other on the phone"


async def test_self_test_and_reconnecting_alarm_do_nothing(hass, house, notify, later):
    hass.states.async_set(TEST, "on")
    alarm(hass, SMOKE, "on")
    await later(seconds=6)
    hass.states.async_set(TEST, "off")
    alarm(hass, CO, "unavailable")
    alarm(hass, CO, "on")
    await later(seconds=6)
    assert not notify and not house["light.turn_on"]


# --- Weather warning ------------------------------------------------------------------------

WARNING = "sensor.weather_warning"


@pytest.fixture
async def weather(hass, load_blueprint, notify):
    async def _load(level: str, start: bool = False, **inputs):
        hass.states.async_set(WARNING, level)
        if start:
            hass.set_state(CoreState.not_running)
        await load_blueprint("safety/weather_warning_push.yaml", {
            "warning_sensor": WARNING, "notify_action": "notify.phone", **inputs})
        if start:
            await hass.async_start()
            await settle(hass)
        return notify
    return _load


async def _level(hass, *levels: str) -> None:
    for level in levels:
        hass.states.async_set(WARNING, level)
        await settle(hass)


def _pushes(notify) -> list[str]:
    return [c.data.get("title") or c.data["message"] for c in notify]


async def test_warning_rises_and_ends(hass, weather):
    sent = await weather("green")
    await _level(hass, "yellow", "orange", "red", "green")
    assert _pushes(sent) == ["🟠 Orange weather warning", "🔴 Red weather warning", "clear_notification"]


async def test_orange_that_drops_to_yellow_leaves_the_phone(hass, weather):
    sent = await weather("green")
    await _level(hass, "orange", "yellow")
    assert _pushes(sent) == ["🟠 Orange weather warning", "clear_notification"]
    await _level(hass, "green", "yellow")
    assert len(sent) == 2, "nothing more to remove"


async def test_settings_from_an_older_version_still_load(hass, weather):
    """This input existed until 2026-12; automations made with it keep working."""
    sent = await weather("green", clear_levels=["green"])
    await _level(hass, "orange")
    assert len(sent) == 1


async def test_level_that_starts_while_the_sensor_is_offline(hass, weather):
    sent = await weather("green")
    await _level(hass, "unavailable", "unknown", "orange")
    assert _pushes(sent) == ["🟠 Orange weather warning"]


async def test_a_dropout_does_not_repeat_the_warning(hass, weather):
    sent = await weather("green")
    await _level(hass, "orange", "unavailable", "orange", "unknown", "orange")
    assert _pushes(sent) == ["🟠 Orange weather warning"]


async def test_warning_that_ends_while_the_sensor_is_offline(hass, weather):
    sent = await weather("green")
    await _level(hass, "orange", "unavailable", "green")
    assert _pushes(sent) == ["🟠 Orange weather warning", "clear_notification"]


async def test_active_warning_when_home_assistant_starts(hass, weather):
    sent = await weather("unavailable", start=True)
    assert not sent
    await _level(hass, "orange")
    assert _pushes(sent) == ["🟠 Orange weather warning"]
    assert sent[0].data["data"]["push"]["interruption-level"] == "passive", "you may know it already"


async def test_no_warning_when_home_assistant_starts(hass, weather):
    assert _pushes(await weather("green", start=True)) == ["clear_notification"]
