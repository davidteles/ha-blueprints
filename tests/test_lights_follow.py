"""Lights that follow a door or another light, and lights that were forgotten."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.core import Context, CoreState
from homeassistant.setup import async_setup_component

from .conftest import settle


@pytest.fixture
def switched(hass) -> list[str]:
    """What the blueprint switches; the stand-in lights follow at once."""
    calls: list[str] = []

    def _make(state):
        async def _switch(call):
            ids = call.data["entity_id"]
            for entity_id in [ids] if isinstance(ids, str) else ids:
                calls.append(f"{entity_id} {state}")
                if not hass.states.is_state(entity_id, "unavailable"):
                    hass.states.async_set(entity_id, state, context=call.context)
        return _switch

    for domain in ("light", "switch"):
        for name, state in (("turn_on", "on"), ("turn_off", "off")):
            hass.services.async_register(domain, name, _make(state))
    return calls


async def put(hass, entity_id, *states, context=None) -> None:
    for state in states:
        hass.states.async_set(entity_id, state, context=context)
        await settle(hass)


# --- Light follows a door ---------------------------------------------------------------------

DOOR, LAMP = "binary_sensor.pantry_door", "light.pantry"


@pytest.fixture
async def pantry(hass, load_blueprint, switched):
    async def _load(door=DOOR, door_state="off", lamp="off", **inputs):
        hass.states.async_set(door, door_state)
        hass.states.async_set(LAMP, lamp)
        await load_blueprint("lights/light_follows_door.yaml", {"door": door, "light": LAMP, **inputs})
        return switched
    return _load


async def test_door_opens_and_closes(hass, pantry):
    calls = await pantry()
    await put(hass, DOOR, "on", "off")
    assert calls == [f"{LAMP} on", f"{LAMP} off"]


async def test_garage_door_light_on_as_soon_as_it_moves(hass, pantry):
    calls = await pantry("cover.garage", "closed")
    await put(hass, "cover.garage", "opening")
    assert calls == [f"{LAMP} on"]
    await put(hass, "cover.garage", "open", "closing")
    assert calls == [f"{LAMP} on"], "on while it is closing"
    await put(hass, "cover.garage", "closed")
    assert calls == [f"{LAMP} on", f"{LAMP} off"]


async def test_door_closed_while_its_sensor_was_offline(hass, pantry):
    calls = await pantry()
    await put(hass, DOOR, "on", "unavailable")
    assert calls == [f"{LAMP} on"], "offline is not closed"
    await put(hass, DOOR, "off")
    assert calls == [f"{LAMP} on", f"{LAMP} off"]


async def test_sensor_that_comes_back_open_switches_nothing_on(hass, pantry):
    calls = await pantry()
    await put(hass, DOOR, "on")
    await put(hass, LAMP, "off")  # by hand
    await put(hass, DOOR, "unavailable", "on", "unknown", "on")
    assert calls == [f"{LAMP} on"]


async def test_light_comes_back_on_after_a_power_cut(hass, pantry):
    calls = await pantry()
    await put(hass, LAMP, "unavailable", "on")
    assert calls == [f"{LAMP} off"]
    calls.clear()
    await put(hass, DOOR, "on")
    await put(hass, LAMP, "unavailable", "on")
    assert calls == [f"{LAMP} on"], "the door is open: the light may stay on"


async def test_switched_on_by_hand_behind_a_closed_door_stays_on(hass, pantry, later):
    calls = await pantry()
    await put(hass, LAMP, "on")
    await later(hours=1)
    assert not calls


async def test_off_delay_and_opened_again_in_time(hass, pantry, later):
    calls = await pantry(off_delay={"seconds": 30})
    await put(hass, DOOR, "on", "off")
    await later(seconds=20)
    await put(hass, DOOR, "on")
    await later(minutes=5)
    assert calls == [f"{LAMP} on", f"{LAMP} on"], "someone is still there"
    await put(hass, DOOR, "off")
    await later(seconds=31)
    assert calls[-1] == f"{LAMP} off"


@pytest.mark.parametrize(("door", "switched_off"), [("off", True), ("on", False), ("unavailable", False)])
async def test_door_closed_during_a_restart(hass, pantry, later, door, switched_off):
    hass.set_state(CoreState.not_running)
    calls = await pantry(door_state=door, lamp="on")
    await hass.async_start()
    await later(minutes=2)
    assert calls == ([f"{LAMP} off"] if switched_off else [])


# --- Light follows another light ----------------------------------------------------------------

CEILING, STRIP = "switch.kitchen_ceiling", "light.kitchen_strip"


@pytest.fixture
async def kitchen(hass, load_blueprint, switched):
    async def _load(**inputs):
        hass.states.async_set(CEILING, "off")
        hass.states.async_set(STRIP, "off")
        await load_blueprint("lights/light_follows_light.yaml", {"main": CEILING, "followers": [STRIP], **inputs})
        return switched
    return _load


async def test_strip_follows_the_ceiling(hass, kitchen):
    calls = await kitchen()
    await put(hass, CEILING, "on", "off")
    assert calls == [f"{STRIP} on", f"{STRIP} off"]


async def test_main_light_offline_switches_nothing(hass, kitchen):
    calls = await kitchen()
    await put(hass, CEILING, "on")
    calls.clear()
    await put(hass, CEILING, "unavailable", "on", "unknown", "off")
    assert not calls


@pytest.mark.parametrize(("skip", "expected"), [(True, []), (False, [f"{STRIP} off"])])
async def test_scene_keeps_its_own_mix(hass, kitchen, skip, expected):
    calls = await kitchen(skip_scenes=skip)
    await put(hass, CEILING, "on")
    calls.clear()
    assert await async_setup_component(hass, "scene", {
        "scene": [{"name": "Movie", "entities": {CEILING: "off"}}]})
    await settle(hass)
    await hass.services.async_call("scene", "turn_on", {"entity_id": "scene.movie"}, blocking=True)
    await settle(hass)
    assert hass.states.is_state(CEILING, "off")
    assert [c for c in calls if STRIP in c] == expected
    await put(hass, CEILING, "on", context=Context())
    assert calls[-1] == f"{STRIP} on", "by hand after the scene: it follows again"


async def test_two_lights_that_follow_each_other_do_not_loop(hass, load_blueprint, switched, kitchen):
    calls = await kitchen()
    await put(hass, CEILING, "on")
    await put(hass, STRIP, "off")
    assert calls == [f"{STRIP} on"], "the strip can be switched on its own"


# --- Light off if forgotten --------------------------------------------------------------------

STAIRS, GARDEN, PARTY = "light.stairs", "switch.garden", "input_boolean.keep_lights_on"


@pytest.fixture
async def forgotten(hass, load_blueprint, switched, helpers):
    async def _load(stairs="off", garden="off", **inputs):
        await helpers(booleans=["keep_lights_on"])
        hass.states.async_set(STAIRS, stairs)
        hass.states.async_set(GARDEN, garden)
        await load_blueprint("lights/light_off_if_forgotten.yaml", {
            "lights": [STAIRS, GARDEN], "max_on": {"hours": 2}, **inputs})
        return switched
    return _load


async def test_each_light_has_its_own_time(hass, forgotten, later):
    calls = await forgotten()
    await put(hass, STAIRS, "on")
    await later(hours=1)
    await put(hass, GARDEN, "on")
    await later(hours=1, seconds=1)
    assert calls == [f"{STAIRS} off"]
    await later(hours=1)
    assert calls == [f"{STAIRS} off", f"{GARDEN} off"]


async def test_switched_off_and_on_again_starts_over(hass, forgotten, later):
    calls = await forgotten()
    await put(hass, STAIRS, "on")
    await later(minutes=90)
    await put(hass, STAIRS, "off", "on")
    await later(minutes=60)
    assert not calls
    await later(minutes=61)
    assert calls == [f"{STAIRS} off"]


async def test_dimming_does_not_start_over(hass, forgotten, later):
    calls = await forgotten()
    await put(hass, STAIRS, "on")
    await later(minutes=90)
    hass.states.async_set(STAIRS, "on", {"brightness": 40})
    await later(minutes=31)
    assert calls == [f"{STAIRS} off"]


async def test_on_since_before_the_restart(hass, forgotten, later):
    hass.set_state(CoreState.not_running)
    calls = await forgotten(stairs="on")
    await hass.async_start()
    await later(hours=1)
    await put(hass, GARDEN, "on")
    assert not calls
    await later(hours=1, seconds=1)
    assert calls == [f"{STAIRS} off"], "the garden light went on only an hour ago"


async def test_keep_on_toggle(hass, forgotten, later):
    calls = await forgotten(keep_on=PARTY)
    await put(hass, PARTY, "on")
    await put(hass, STAIRS, "on")
    await later(hours=5)
    assert not calls
    await put(hass, PARTY, "off")
    await later(hours=1)
    assert not calls, "the time starts again"
    await later(hours=1, seconds=1)
    assert calls == [f"{STAIRS} off"]


@pytest.mark.parametrize("night_off", [True, False])
async def test_fixed_time_leaves_a_light_that_just_went_on(hass, forgotten, later, freezer, night_off):
    freezer.move_to("2026-06-01 07:30:00+00:00")  # 00:30 in the test's time zone
    calls = await forgotten(night_off=night_off)
    await put(hass, STAIRS, "on")
    await later(minutes=25)
    await put(hass, GARDEN, "on")
    await later(minutes=5, seconds=1)
    assert calls == ([f"{STAIRS} off"] if night_off else [])


@pytest.mark.parametrize("sunrise_off", [True, False])
async def test_after_sunrise(hass, forgotten, later, freezer, sunrise_off):
    freezer.move_to("2026-06-01 12:00:00+00:00")  # 05:00 in the test's time zone, the sun rises at about 05:40
    calls = await forgotten(sunrise_off=sunrise_off, max_on={"hours": 10})
    await put(hass, GARDEN, "on")
    await later(hours=1, minutes=5)
    assert not calls
    await put(hass, STAIRS, "on")
    await later(minutes=8)
    assert calls == ([f"{GARDEN} off"] if sunrise_off else []), "the stairs light went on just now"
