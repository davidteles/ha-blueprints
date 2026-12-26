"""Keep rooms cool: lower only what is higher, open again only what it lowered."""
from __future__ import annotations

from datetime import datetime

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.util import dt as dt_util

from .conftest import settle

OUT, ZONE, FLAG = "sensor.outdoor", "zone.home", "input_boolean.lowered"
SOFA, DESK = "cover.sofa", "cover.desk"


def blind(hass, entity: str, position: int, state: str | None = None) -> None:
    hass.states.async_set(entity, state or ("open" if position else "closed"), {"current_position": position})


@pytest.fixture
async def room(hass, helpers, load_blueprint, freezer):
    freezer.move_to(datetime(2027, 7, 5, 12, 0, tzinfo=dt_util.get_default_time_zone()))
    await helpers(booleans=["lowered"])
    lower = async_mock_service(hass, "cover", "set_cover_position")
    raise_ = async_mock_service(hass, "cover", "open_cover")
    hass.states.async_set("sun.sun", "above_horizon")
    hass.states.async_set(ZONE, "1")
    hass.states.async_set(OUT, "31", {"device_class": "temperature"})
    blind(hass, SOFA, 100)
    blind(hass, DESK, 100)
    await load_blueprint("comfort/keep_rooms_cool.yaml", {
        "outdoor": OUT, "covers": [SOFA, DESK], "position": 30, "flag": FLAG})
    return lower, raise_


async def test_a_closed_blind_is_not_raised(hass, room, later):
    lower, _ = room
    blind(hass, DESK, 0)
    hass.states.async_set(ZONE, "0")
    await later(minutes=11)
    assert [c.data["entity_id"] for c in lower] == [[SOFA]]
    assert hass.states.get(FLAG).state == "on"


async def test_only_the_blinds_it_lowered_are_opened_again(hass, room, later):
    lower, raise_ = room
    blind(hass, DESK, 0)
    hass.states.async_set(ZONE, "0")
    await later(minutes=11)
    blind(hass, SOFA, 29)  # blinds rarely stop exactly on the number
    hass.states.async_set(ZONE, "1")
    await settle(hass)
    assert [c.data["entity_id"] for c in raise_] == [[SOFA]]
    assert hass.states.get(FLAG).state == "off"


async def test_a_blind_moved_by_hand_meanwhile_is_left_alone(hass, room, later):
    _, raise_ = room
    hass.states.async_set(ZONE, "0")
    await later(minutes=11)
    blind(hass, SOFA, 30)
    blind(hass, DESK, 60)
    hass.states.async_set(ZONE, "1")
    await settle(hass)
    assert [c.data["entity_id"] for c in raise_] == [[SOFA]]


async def test_someone_arrives_while_the_blinds_are_still_going_down(hass, room, later):
    _, raise_ = room
    hass.states.async_set(ZONE, "0")
    await later(minutes=11)
    blind(hass, SOFA, 80, "closing")
    blind(hass, DESK, 75, "closing")
    hass.states.async_set(ZONE, "1")
    await settle(hass)
    assert [c.data["entity_id"] for c in raise_] == [[SOFA, DESK]]


async def test_every_blind_already_low_does_nothing(hass, room, later):
    lower, raise_ = room
    blind(hass, SOFA, 20)
    blind(hass, DESK, 0)
    hass.states.async_set(ZONE, "0")
    await later(minutes=11)
    hass.states.async_set(ZONE, "1")
    await settle(hass)
    assert not lower and not raise_
