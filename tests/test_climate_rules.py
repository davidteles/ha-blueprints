"""Dehumidifier in the cheap hours, and heating to Away when everyone is far."""
from __future__ import annotations

import pytest

from homeassistant.core import CoreState

from .conftest import settle


async def put(hass, entity_id, *states, **attributes) -> None:
    for state in states:
        hass.states.async_set(entity_id, str(state), attributes or None)
        await settle(hass)


# --- Dehumidifier ---------------------------------------------------------------------------------

DEHUM, RH, CHEAP, WINDOW = "switch.dehumidifier", "sensor.garage_humidity", "binary_sensor.cheap_power", "binary_sensor.window"


@pytest.fixture
async def garage(hass, load_blueprint):
    calls: list[str] = []

    def _make(state):
        async def _switch(call):
            calls.append(state)
            if not hass.states.is_state(DEHUM, "unavailable"):
                hass.states.async_set(DEHUM, state)
        return _switch

    for name, state in (("turn_on", "on"), ("turn_off", "off")):
        hass.services.async_register("switch", name, _make(state))

    async def _load(humidity="52", price="off", device="off", window="off", **inputs):
        for entity_id, state in ((DEHUM, device), (RH, humidity), (CHEAP, price), (WINDOW, window)):
            hass.states.async_set(entity_id, state)
        await load_blueprint("comfort/dehumidifier_cheap_hours.yaml", {
            "dehumidifier": DEHUM, "humidity": RH, "cheap": CHEAP, "cheap_limit": 55, "any_limit": 65,
            "not_while": [WINDOW], **inputs})
        return calls
    return _load


async def test_cheap_hours_dry_and_stop(hass, garage):
    calls = await garage("58")
    assert not calls
    await put(hass, CHEAP, "on")
    assert calls == ["on"]
    await put(hass, RH, 55, 52, 51)
    assert calls == ["on"], "off only 5 % below the limit"
    await put(hass, RH, 50)
    assert calls == ["on", "off"]
    await put(hass, RH, 54, 55)
    assert calls == ["on", "off"]
    await put(hass, RH, 56)
    assert calls == ["on", "off", "on"]


async def test_cheap_hours_end(hass, garage):
    calls = await garage("62", price="on", device="on")
    await put(hass, CHEAP, "off")
    assert calls == ["off"]
    await put(hass, RH, 64, 65)
    assert calls == ["off"]


async def test_expensive_hours_only_when_too_humid(hass, garage):
    calls = await garage("64")
    await put(hass, RH, 66)
    assert calls == ["on"]
    await put(hass, RH, 65, 63, 61)
    assert calls == ["on"], "it doesn't switch on and off around the limit"
    await put(hass, RH, 60)
    assert calls == ["on", "off"]


async def test_too_humid_when_the_cheap_hours_end_keeps_running(hass, garage):
    calls = await garage("70", price="on", device="on")
    await put(hass, CHEAP, "off")
    assert not calls


async def test_window(hass, garage):
    calls = await garage("70", price="on", device="on")
    await put(hass, WINDOW, "on")
    assert calls == ["off"]
    await put(hass, RH, 80)
    await put(hass, CHEAP, "off", "on")
    assert calls == ["off"]
    await put(hass, WINDOW, "off")
    assert calls == ["off", "on"]


async def test_your_own_choice_stays(hass, garage, later):
    calls = await garage("60", price="on", device="on")
    await put(hass, DEHUM, "off")
    await put(hass, RH, 61, 63, 58)
    await later(hours=2)
    assert not calls


async def test_sensor_offline(hass, garage, later):
    calls = await garage("60", price="on", device="on")
    await put(hass, RH, "unavailable")
    await later(minutes=20)
    await put(hass, RH, 60)
    await later(minutes=20)
    assert not calls, "a short dropout"
    await put(hass, RH, "unavailable")
    await later(minutes=31)
    assert calls == ["off"]
    await put(hass, RH, 60)
    assert calls == ["off", "on"]


async def test_price_sensor_offline_changes_nothing(hass, garage, later):
    calls = await garage("58", price="on", device="on")
    await put(hass, CHEAP, "unavailable")
    await later(minutes=10)
    await put(hass, CHEAP, "on")
    assert not calls


async def test_price_sensor_offline_for_hours(hass, garage, later):
    calls = await garage("58", price="on", device="on")
    await put(hass, CHEAP, "unavailable")
    await put(hass, RH, 55, 51)
    assert not calls
    await put(hass, RH, 50)
    assert calls == ["off"], "dry is dry, whatever the price"
    await put(hass, RH, 60, 64)
    assert calls == ["off"], "could be an expensive hour"
    await put(hass, RH, 66)
    assert calls == ["off", "on"], "mold doesn't wait for the price"


async def test_plug_was_offline_when_the_cheap_hours_began(hass, garage):
    calls = await garage("60", device="unavailable")
    await put(hass, CHEAP, "on")
    calls.clear()
    await put(hass, DEHUM, "off")
    assert calls == ["on"]


@pytest.mark.parametrize(("humidity", "cheap", "device", "expected"), [
    ("60", "on", "off", ["on"]), ("70", "off", "off", ["on"]), ("60", "off", "on", ["off"]),
    ("48", "on", "on", ["off"]), ("53", "on", "on", []), ("60", "off", "off", [])])
async def test_after_a_restart(hass, garage, humidity, cheap, device, expected):
    hass.set_state(CoreState.not_running)
    calls = await garage(humidity, cheap, device)
    await hass.async_start()
    await settle(hass)
    assert calls == expected


async def test_without_a_price_and_without_a_window(hass, garage):
    calls = await garage("50", cheap=[], not_while=[], cheap_limit=60)
    await put(hass, RH, 59, 61, 56, 55)
    assert calls == ["on", "off"]


# --- Heating to Away ------------------------------------------------------------------------------

ANA, RUI, TADO, MEMORY, GUEST = (
    "sensor.home_ana_distance", "sensor.home_rui_distance", "climate.hall",
    "input_boolean.heating_back_to_home", "input_boolean.guest_at_home")


@pytest.fixture
async def heating(hass, helpers, load_blueprint, notify):
    """A thermostat that obeys, unless `hass.data["answers"]` is False: then the call ends with a raw error, like a real cloud."""
    calls: list[str] = []
    hass.data["answers"] = True

    async def _preset(call):
        assert call.data["entity_id"] == [TADO] and not hass.states.is_state(TADO, "unavailable")
        wanted = call.data["preset_mode"]
        calls.append(wanted)
        if not hass.data["answers"]:
            raise ValueError("429 Too Many Requests")
        hass.states.async_set(TADO, "auto", {"preset_mode": wanted})

    hass.services.async_register("climate", "set_preset_mode", _preset)
    await helpers(booleans=["heating_back_to_home", "guest_at_home"])

    async def _load(km=1, preset="home", unit="m", **inputs):
        await drive(hass, km, unit=unit)
        await tado(hass, preset)
        await load_blueprint("comfort/heating_away_when_far.yaml", {
            "thermostats": [TADO], "distances": [ANA, RUI], "memory": MEMORY, "guest_switch": GUEST,
            "notify_action": "notify.phone", **inputs})
        return calls
    return _load


async def drive(hass, *kilometers, who=(ANA, RUI), unit="m") -> None:
    for km in kilometers:
        for person in who:
            hass.states.async_set(person, str(km * 1000 if unit == "m" else km), {"unit_of_measurement": unit})
        await settle(hass)


async def tado(hass, preset) -> None:
    hass.states.async_set(TADO, "auto" if preset else "unavailable", {"preset_mode": preset} if preset else {})
    await settle(hass)


def told(notify) -> list[str]:
    return [c.data["title"] for c in notify if "title" in c.data]


async def test_trip(hass, heating, notify, later):
    calls = await heating()
    for _ in range(2):
        await drive(hass, 60, 120)
        await later(minutes=9)
        assert hass.states.get(TADO).attributes["preset_mode"] == "home"
        await later(minutes=2)
        await drive(hass, 300, 60)
        assert hass.states.get(TADO).attributes["preset_mode"] == "away"
        await drive(hass, 45, who=[ANA])
        assert hass.states.get(TADO).attributes["preset_mode"] == "home"
        await drive(hass, 1)
    assert calls == ["away", "home"] * 2 and not told(notify)
    assert hass.states.is_state(MEMORY, "off")


async def test_miles(hass, heating, later):
    calls = await heating(unit="mi")
    await drive(hass, 60, unit="mi")  # 97 km
    await later(minutes=11)
    assert not calls
    await drive(hass, 65, unit="mi")
    await later(minutes=11)
    await drive(hass, 32, unit="mi")
    assert calls == ["away"], "51 km is not near yet"
    await drive(hass, 30, unit="mi")
    assert calls == ["away", "home"]


async def test_only_one_is_far_or_a_distance_is_unknown(hass, heating, later):
    calls = await heating()
    await drive(hass, 200, who=[ANA])
    await later(hours=2)
    hass.states.async_set(RUI, "unknown")
    await later(hours=2)
    assert not calls


async def test_guest(hass, heating, later):
    calls = await heating()
    await put(hass, GUEST, "on")
    await drive(hass, 60, 200)
    await later(hours=2)
    assert not calls
    await put(hass, GUEST, "off")
    assert calls == ["away"]
    await put(hass, GUEST, "on")
    assert calls == ["away", "home"]


async def test_thermostat_offline_when_you_come_near(hass, heating, later, notify):
    calls = await heating()
    await drive(hass, 60, 120)
    await later(minutes=11)
    await tado(hass, None)
    await drive(hass, 60, 40)
    for _ in range(4):
        await later(minutes=8)
    assert told(notify) == ["🌡️ The heating is still on Away"]
    await tado(hass, "away")
    assert calls[-1] == "home" and hass.states.get(TADO).attributes["preset_mode"] == "home"
    assert notify[-1].data["message"] == "clear_notification" and hass.states.is_state(MEMORY, "off")


async def test_cloud_refuses_and_is_tried_again(hass, heating, later, notify):
    calls = await heating()
    await drive(hass, 60, 120)
    await later(minutes=11)
    hass.data["answers"] = False
    await drive(hass, 60, 40, who=[ANA])
    await later(minutes=4)
    assert calls == ["away", "home"]
    await later(minutes=1, seconds=5)
    assert calls == ["away", "home", "home"]
    hass.data["answers"] = True
    await later(minutes=10)
    assert calls == ["away", "home", "home", "home"]
    assert hass.states.get(TADO).attributes["preset_mode"] == "home" and not told(notify)
    assert hass.states.is_state(MEMORY, "off")


async def test_cloud_refuses_to_go_away_and_is_tried_again(hass, heating, later):
    calls = await heating()
    hass.data["answers"] = False
    await drive(hass, 60, 120)
    await later(minutes=11)
    assert calls == ["away"] and hass.states.is_state(MEMORY, "off")
    hass.data["answers"] = True
    await later(minutes=30)
    assert calls == ["away", "away"] and hass.states.is_state(MEMORY, "on")


async def test_position_unknown_while_crossing_the_line(hass, heating, later):
    calls = await heating()
    await drive(hass, 60, 120)
    await later(minutes=11)
    await drive(hass, 60)
    for person in (ANA, RUI):
        await put(hass, person, "unknown")
    await drive(hass, 40)
    assert calls == ["away", "home"]


async def test_your_own_preset_survives_dropouts(hass, heating, later):
    calls = await heating(km=10, preset="away")
    await tado(hass, None)
    await tado(hass, "away")
    await drive(hass, 10)
    for person in (ANA, RUI):
        await put(hass, person, "unavailable")
    await drive(hass, 10)
    await later(hours=1)
    assert not calls, "on Away by your own choice while someone is near"
    await drive(hass, 120)
    await tado(hass, "home")
    await later(minutes=11)
    assert calls == ["away"]
    await tado(hass, "home")
    await tado(hass, None)
    await tado(hass, "home")
    await later(hours=2)
    assert calls == ["away"], "back on Home by your own choice while far away"


@pytest.mark.parametrize(("km", "preset", "memory", "expected"), [
    (30, "away", "on", ["home"]),  # came near while Home Assistant was restarting
    (30, "away", "off", []),  # your own choice
    (300, "home", "off", ["away"]),
    (300, "home", "on", []),  # your own choice on this trip
])
async def test_heating_after_a_restart(hass, heating, later, km, preset, memory, expected):
    hass.set_state(CoreState.not_running)
    calls = await heating(km=km, preset=preset)
    hass.states.async_set(MEMORY, memory)
    await hass.async_start()
    await settle(hass)
    await later(minutes=11)
    assert calls == expected
