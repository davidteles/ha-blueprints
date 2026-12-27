"""Presence light where your hand wins."""
from __future__ import annotations

import pytest

from homeassistant.core import Context

from .conftest import settle

SENSOR, LAMP, SPOT, NOTE, LUX = (
    "binary_sensor.living_presence", "light.living_lamp", "light.living_spot", "input_text.living_light", "sensor.living_lux")


@pytest.fixture
async def room(hass, load_blueprint, helpers, freezer):
    """`calls` is what the blueprint did; the stand-in lights follow with the same context, like real ones."""
    calls: list[str] = []

    async def _turn_on(call):
        calls.append(f"on {call.data['brightness_pct']}")
        for entity_id in call.data["entity_id"]:
            hass.states.async_set(entity_id, "on", {"brightness": round(call.data["brightness_pct"] * 2.55)}, context=call.context)

    async def _turn_off(call):
        calls.append("off")
        for entity_id in call.data["entity_id"]:
            hass.states.async_set(entity_id, "off", context=call.context)

    hass.services.async_register("light", "turn_on", _turn_on)
    hass.services.async_register("light", "turn_off", _turn_off)

    async def _load(sun="below_horizon", lights=(LAMP,), **inputs):
        freezer.move_to("2026-11-03 20:00:00-08:00")
        await helpers(texts=["living_light"])
        hass.states.async_set("sun.sun", sun)
        hass.states.async_set(SENSOR, "off")
        for entity_id in lights:
            hass.states.async_set(entity_id, "off")
        await load_blueprint("lights/presence_light_hand_wins.yaml", {
            "presence": [SENSOR], "lights": list(lights), "memory": NOTE, **inputs})
        return calls
    return _load


async def sensor(hass, *states) -> None:
    for state in states:
        hass.states.async_set(SENSOR, state)
        await settle(hass)


async def by_hand(hass, state, brightness=None, light=LAMP) -> None:
    hass.states.async_set(light, state, {"brightness": brightness} if brightness else {}, context=Context())
    await settle(hass)


def mode(hass) -> str:
    return hass.states.get(NOTE).state.split("|")[0]


async def minutes(later, count) -> None:
    for _ in range(count):
        await later(minutes=1)


async def test_comes_in_and_leaves(hass, room, later):
    calls = await room()
    await sensor(hass, "on")
    assert calls == ["on 70"] and mode(hass) == "presence"
    await minutes(later, 60)
    await sensor(hass, "off")
    await minutes(later, 1)
    assert calls == ["on 70"]
    await minutes(later, 2)
    assert calls == ["on 70", "off"] and mode(hass) == "automatic"


async def test_a_short_gap_of_the_sensor(hass, room, later):
    calls = await room()
    for _ in range(10):
        await sensor(hass, "on")
        await minutes(later, 3)
        await sensor(hass, "off")
        await minutes(later, 1)
    assert calls == ["on 70"]


async def test_daylight(hass, room, later):
    calls = await room(sun="above_horizon")
    await sensor(hass, "on")
    assert not calls


@pytest.mark.parametrize(("lux", "expected"), [("12", ["on 70"]), ("200", []), ("unavailable", ["on 70"])])
async def test_light_sensor(hass, room, lux, expected):
    hass.states.async_set(LUX, lux)
    calls = await room(lux=LUX)
    await sensor(hass, "on")
    assert calls == expected, "offline light sensor: the sun decides"


@pytest.mark.parametrize(("time", "expected"), [("23:45", "on 15"), ("06:30", "on 15"), ("08:00", "on 70")])
async def test_night_brightness(hass, room, freezer, time, expected):
    calls = await room()
    freezer.move_to(f"2026-11-04 {time}:00-08:00")
    await sensor(hass, "on")
    assert calls == [expected]


async def test_switched_off_by_hand_stays_off(hass, room, later):
    calls = await room()
    await sensor(hass, "on")
    await minutes(later, 5)
    await by_hand(hass, "off")
    assert mode(hass) == "off by hand"
    for _ in range(4):
        await minutes(later, 2)
        await sensor(hass, "off")
        await minutes(later, 5)
        await sensor(hass, "on")
    assert calls == ["on 70"], "sitting still in the dark is not coming in"
    await sensor(hass, "off")
    await minutes(later, 11)
    await sensor(hass, "on")
    assert calls == ["on 70", "on 70"]


async def test_switched_off_on_the_way_out(hass, room, later):
    calls = await room()
    await sensor(hass, "on")
    await minutes(later, 5)
    await by_hand(hass, "off")
    await later(seconds=20)
    await sensor(hass, "off")
    await minutes(later, 3)
    await sensor(hass, "on")
    assert calls == ["on 70", "on 70"]


async def test_not_wanted_right_after_it_went_on(hass, room, later):
    calls = await room()
    await sensor(hass, "on")
    await later(seconds=5)
    await by_hand(hass, "off")
    await sensor(hass, "off", "on")
    assert calls == ["on 70"] and mode(hass) == "off by hand"


async def test_switched_on_by_hand_stays_longer(hass, room, later):
    calls = await room(sun="above_horizon")
    await sensor(hass, "on")
    await by_hand(hass, "on", 200)
    await sensor(hass, "off")
    await minutes(later, 28)
    assert not calls
    await minutes(later, 3)
    assert calls == ["off"]


async def test_dimmed_by_hand_stays_longer(hass, room, later):
    calls = await room()
    await sensor(hass, "on")
    await later(seconds=30)
    await by_hand(hass, "on", 60)
    assert mode(hass) == "on by hand"
    await sensor(hass, "off")
    await minutes(later, 10)
    assert calls == ["on 70"]


async def test_small_steps_and_its_own_fade_are_not_by_hand(hass, room, later):
    calls = await room()
    await sensor(hass, "on")
    for brightness in (40, 90, 178):  # reported late, without the context of the call
        await later(seconds=2)
        await by_hand(hass, "on", brightness)
    await later(minutes=1)
    for brightness in (170, 160, 150):
        await by_hand(hass, "on", brightness)
    assert mode(hass) == "presence"
    await sensor(hass, "off")
    await minutes(later, 3)
    assert calls == ["on 70", "off"]


async def test_never_off_when_you_choose_zero(hass, room, later):
    calls = await room(by_hand_off_after=0)
    await by_hand(hass, "on", 200)
    await minutes(later, 120)
    assert not calls


async def test_sensor_offline_is_not_an_empty_room(hass, room, later):
    calls = await room()
    await sensor(hass, "on", "unavailable")
    await minutes(later, 60)
    assert calls == ["on 70"]
    await sensor(hass, "on")
    assert calls == ["on 70"]
    await sensor(hass, "off")
    await minutes(later, 3)
    assert calls == ["on 70", "off"]


async def test_light_that_comes_back_online_is_not_by_hand(hass, room, later):
    await room()
    await sensor(hass, "on")
    await later(minutes=1)
    for state in ("unavailable", "on", "unavailable", "off"):
        await by_hand(hass, state)
    assert mode(hass) == "presence"


async def test_two_lights(hass, room, later):
    calls = await room(lights=(LAMP, SPOT))
    await sensor(hass, "on")
    await later(minutes=1)
    await by_hand(hass, "off", light=SPOT)
    assert mode(hass) == "presence", "the lamp is still on"
    await sensor(hass, "off")
    await minutes(later, 3)
    assert calls == ["on 70", "off"]


async def test_switched_on_from_far_away_goes_off_and_automatic_again(hass, room, later):
    calls = await room()
    await by_hand(hass, "on", 200)
    await minutes(later, 31)
    assert calls == ["off"]
    await sensor(hass, "on")
    assert calls == ["off", "on 70"]


async def test_switched_on_remotely_in_a_room_that_is_empty_for_hours(hass, room, later):
    calls = await room()
    await minutes(later, 180)
    await by_hand(hass, "on", 200)
    await minutes(later, 29)
    assert not calls, "the time counts from when you switched it on"
    await minutes(later, 2)
    assert calls == ["off"]


async def test_dimmed_in_an_empty_room_counts_from_then(hass, room, later):
    calls = await room()
    await by_hand(hass, "on", 200)
    await minutes(later, 25)
    await by_hand(hass, "on", 40)
    await minutes(later, 25)
    assert not calls
    await minutes(later, 6)
    assert calls == ["off"]


@pytest.mark.parametrize("with_lux", [True, False])
async def test_it_gets_dark_while_you_are_there(hass, room, later, with_lux):
    hass.states.async_set(LUX, "90")
    calls = await room(sun="above_horizon", **({"lux": LUX} if with_lux else {}))
    await sensor(hass, "on")
    await minutes(later, 10)
    assert not calls
    hass.states.async_set(*((LUX, "20") if with_lux else ("sun.sun", "below_horizon")))
    await minutes(later, 3)
    assert calls == ["on 70"]
    await by_hand(hass, "off")
    hass.states.async_set(LUX, "60")
    await minutes(later, 3)
    hass.states.async_set(LUX, "10")
    await minutes(later, 5)
    assert calls == ["on 70"], "switched off by hand stays off"


async def test_a_cloud_is_not_the_evening(hass, room, later):
    hass.states.async_set(LUX, "90")
    calls = await room(sun="above_horizon", lux=LUX)
    await sensor(hass, "on")
    hass.states.async_set(LUX, "20")
    await minutes(later, 1)
    hass.states.async_set(LUX, "90")
    await minutes(later, 5)
    assert not calls


async def test_restart_in_an_empty_room(hass, room, later):
    """The restart hit just after the room got empty: the light must still go off."""
    calls = await room()
    await sensor(hass, "on")
    await minutes(later, 5)
    hass.states.async_remove(SENSOR)
    await sensor(hass, "off")
    await minutes(later, 3)
    assert calls == ["on 70", "off"]
