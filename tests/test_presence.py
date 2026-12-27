"""Presence: the forgotten phone question and the arrival light."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.setup import async_setup_component

from .conftest import settle

# --- Forgotten phone -----------------------------------------------------------------

ALEX, SAM = "person.alex", "person.sam"
DOOR, HALL, ALARM = "binary_sensor.front_door", "binary_sensor.hall_motion", "alarm_control_panel.house"


@pytest.fixture
async def phones(hass, load_blueprint, notify):
    """Alex and Sam at home, somebody walking in the hall, the alarm off."""
    for person, name in ((ALEX, "Alex"), (SAM, "Sam")):
        hass.states.async_set(person, "home", {"friendly_name": name})
    hass.states.async_set(DOOR, "off")
    hass.states.async_set(HALL, "on")
    hass.states.async_set(ALARM, "disarmed")
    await load_blueprint("presence/forgotten_phone_ask_to_arm.yaml", {
        "people": [ALEX, SAM], "notify_map": "person.alex=notify.phone, person.sam=notify.other",
        "alarm": ALARM, "door": DOOR, "motion": [HALL]})
    return notify


async def leave_together(hass, later) -> None:
    """Both go out; only Sam took their phone, which leaves the zone before the door closes."""
    hass.states.async_set(DOOR, "on")
    hass.states.async_set(SAM, "not_home", {"friendly_name": "Sam"})
    await later(seconds=10)
    hass.states.async_set(DOOR, "off")
    await settle(hass)


async def test_asks_although_the_hall_sensor_still_sees_them_leaving(hass, phones, later):
    asked = async_mock_service(hass, "notify", "other")
    await leave_together(hass, later)
    await later(minutes=1)
    hass.states.async_set(HALL, "off")
    for _ in range(16):
        await later(minutes=1)
    assert not asked, "not before 3 minutes to walk out and 15 quiet ones"
    await later(minutes=2)
    assert len(asked) == 1 and not phones, "only the person who is away is asked"
    assert asked[0].data["message"].startswith("Alex's phone is at home, but nothing has moved for 15 min.")


async def test_someone_really_home_is_not_asked(hass, phones, later):
    asked = async_mock_service(hass, "notify", "other")
    await leave_together(hass, later)
    hass.states.async_set(HALL, "off")
    await later(minutes=8)
    hass.states.async_set(HALL, "on")
    await settle(hass)
    hass.states.async_set(HALL, "off")
    await later(minutes=30)
    assert not asked


async def test_alarm_armed_meanwhile_is_not_asked(hass, phones, later):
    asked = async_mock_service(hass, "notify", "other")
    await leave_together(hass, later)
    hass.states.async_set(HALL, "off")
    hass.states.async_set(ALARM, "armed_away")
    await later(minutes=30)
    assert not asked


# --- Arrival light -------------------------------------------------------------------

LIGHT, TIMER = "light.stairs", "timer.arrival_light"


@pytest.fixture
async def stairs(hass, load_blueprint):
    assert await async_setup_component(hass, "timer", {"timer": {"arrival_light": {"duration": "00:01:00"}}})
    hass.states.async_set("sun.sun", "below_horizon")
    hass.states.async_set(ALEX, "not_home")
    hass.states.async_set(SAM, "not_home")
    hass.states.async_set(LIGHT, "off")
    calls = [async_mock_service(hass, "light", name) for name in ("turn_on", "turn_off")]
    await load_blueprint("presence/arrival_light.yaml", {"people": [ALEX, SAM], "light": LIGHT, "timer": TIMER})
    return calls


async def test_light_for_an_arrival_and_longer_for_a_second_one(hass, stairs, later):
    on, off = stairs
    hass.states.async_set(ALEX, "home")
    await settle(hass)
    assert len(on) == 1
    hass.states.async_set(LIGHT, "on")
    await later(minutes=10)
    hass.states.async_set(SAM, "home")
    await later(minutes=10)
    assert not off, "the second arrival restarts the 15 minutes"
    await later(minutes=6)
    assert len(off) == 1


async def test_a_light_already_on_is_left_alone(hass, stairs, later):
    on, off = stairs
    hass.states.async_set(LIGHT, "on")
    hass.states.async_set(ALEX, "home")
    await later(minutes=20)
    assert not on and not off
