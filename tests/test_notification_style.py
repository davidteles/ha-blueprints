"""Notification style dropdown on the EV charging and robot vacuum Live Activities.

"Live" keeps the Live Activity, "Normal" sends an ordinary notification updated
in place (quiet except when the job finishes), "All off" sends nothing.
Changing the dropdown closes the card and shows the next update in the new style.
"""
from __future__ import annotations

import pytest

from homeassistant.core import HomeAssistant

LIVE, NORMAL, OFF = "Live notifications", "Normal notifications", "All off"

# Robot vacuum
VAC, AREA, RPHASE, HIDE, RSTYLE = (
    "vacuum.robot", "sensor.robot_area", "input_text.robot_phase", "input_boolean.robot_hide", "input_select.robot_style")
TAG = "live_robot"

# EV charging
STATE, PLUG, CHARGER, CAR = "sensor.car_charging_state", "binary_sensor.car_plug", "sensor.wallbox_status", "device_tracker.car"
BATTERY, LIMIT, CPHASE, CSTYLE = "sensor.car_battery", "sensor.car_limit", "input_text.car_phase", "input_select.car_style"


def _cards(calls):
    return [c for c in calls if c.data.get("message") != "clear_notification"]


def _cleared(calls):
    return [c.data["data"]["tag"] for c in calls if c.data.get("message") == "clear_notification"]


def _level(call):
    return call.data["data"].get("push", {}).get("interruption-level")


@pytest.fixture
def style():
    return LIVE


@pytest.fixture
async def robot(hass: HomeAssistant, load_blueprint, helpers, notify, style):
    await helpers(texts=["robot_phase"], booleans=["robot_hide"])
    hass.states.async_set(VAC, "docked", {"battery_level": 100})
    hass.states.async_set(AREA, "0", {"unit_of_measurement": "m²"})
    hass.states.async_set(RSTYLE, style)
    await load_blueprint("cleaning/robot_vacuum_live_activity.yaml", {
        "vacuum": VAC, "area": AREA, "phase_helper": RPHASE, "hide_switch": HIDE,
        "notification_style": RSTYLE, "name": "Robot", "notify_action": "notify.phone"})
    return notify


@pytest.fixture
async def ev(hass: HomeAssistant, load_blueprint, helpers, notify, style):
    await helpers(texts=["car_phase"])
    hass.states.async_set(STATE, "ready_for_charging")
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(CHARGER, "Ready")
    hass.states.async_set(CAR, "not_home")
    hass.states.async_set(BATTERY, "55", {"device_class": "battery", "unit_of_measurement": "%"})
    hass.states.async_set(LIMIT, "80")
    hass.states.async_set(CSTYLE, style)
    await load_blueprint("car/ev_charging_live_activity.yaml", {
        "charging_state": STATE, "plug": PLUG, "charger_status": CHARGER, "car_location": CAR,
        "battery": BATTERY, "limit": LIMIT, "phase_helper": CPHASE, "notification_style": CSTYLE,
        # Never quiet, so the "charged" alert level doesn't depend on the test's clock.
        "quiet_start": "00:00:00", "quiet_end": "00:00:00", "notify_action": "notify.phone"})
    return notify


@pytest.mark.parametrize("style", [NORMAL])
async def test_vacuum_normal_style_sends_plain_notifications(hass, robot, later):
    hass.states.async_set(VAC, "cleaning", {"battery_level": 90})
    await later(seconds=20)
    hass.states.async_set(VAC, "docked", {"battery_level": 85})
    await later(seconds=20)
    cards = _cards(robot)
    assert [c.data["title"] for c in cards] == ["🧹 Robot is cleaning", "✅ Robot finished"]
    assert all("live_update" not in c.data["data"] for c in cards), "no Live Activity fields"
    assert all(c.data["data"]["tag"] == TAG for c in cards), "updated in place"
    assert [_level(c) for c in cards] == ["passive", "active"], "quiet updates, the finish alerts"


@pytest.mark.parametrize("style", [OFF])
async def test_vacuum_all_off_sends_nothing(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    await hass.services.async_call("input_boolean", "turn_on", {"entity_id": HIDE}, blocking=True)
    await later(seconds=1)
    hass.states.async_set(VAC, "docked")
    await later(seconds=20)
    assert _cards(robot) == [], "no card, and no 'finished' note for the hidden switch either"
    assert hass.states.get(RPHASE).state == "done", "the phase is still tracked"


async def test_vacuum_switching_to_normal_mid_clean_replaces_the_card(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    assert "live_update" in _cards(robot)[-1].data["data"], "starts as a Live Activity"
    before = len(_cards(robot))
    hass.states.async_set(RSTYLE, NORMAL)
    await later(seconds=1)
    assert TAG in _cleared(robot), "the Live Activity is closed"
    new = _cards(robot)[before:]
    assert len(new) == 1 and "live_update" not in new[0].data["data"], "shown again as a normal notification"


@pytest.mark.parametrize("style", [NORMAL])
async def test_ev_normal_style_sends_plain_notifications(hass, ev, later):
    hass.states.async_set(STATE, "charging")
    await later(seconds=20)
    hass.states.async_set(BATTERY, "80", {"device_class": "battery", "unit_of_measurement": "%"})
    hass.states.async_set(STATE, "ready_for_charging")
    await later(seconds=20)
    cards = _cards(ev)
    assert cards[0].data["title"] == "⚡ Car charging"
    assert cards[-1].data["title"] == "✅ Car charged"
    assert all("live_update" not in c.data["data"] for c in cards), "no Live Activity fields"
    assert _level(cards[0]) == "passive"
    assert _level(cards[-1]) == "active", "charged alerts once"


@pytest.mark.parametrize("style", [OFF])
async def test_ev_all_off_sends_nothing(hass, ev, later):
    hass.states.async_set(STATE, "charging")
    await later(seconds=20)
    assert _cards(ev) == []
    assert hass.states.get(CPHASE).state == "charging", "the phase is still tracked"


async def test_ev_switching_to_all_off_closes_the_card(hass, ev, later):
    hass.states.async_set(STATE, "charging")
    await later(seconds=20)
    before = len(_cards(ev))
    assert before >= 1
    hass.states.async_set(CSTYLE, OFF)
    await later(seconds=1)
    assert "live_car_charging" in _cleared(ev)
    assert len(_cards(ev)) == before, "nothing new is shown"


@pytest.mark.parametrize("style", [NORMAL])
async def test_ev_normal_style_sends_each_phase_once(hass, ev, later):
    """Normal: no repeat for every battery/power update or 10-min refresh, so a dismissed one stays gone."""
    hass.states.async_set(STATE, "charging")
    await later(seconds=20)
    for soc in ("60", "65", "70"):
        hass.states.async_set(BATTERY, soc, {"device_class": "battery", "unit_of_measurement": "%"})
        await later(seconds=20)
    await later(minutes=11)
    titles = [c.data["title"] for c in _cards(ev)]
    assert titles == ["⚡ Car charging"], titles
    hass.states.async_set(BATTERY, "80", {"device_class": "battery", "unit_of_measurement": "%"})
    hass.states.async_set(STATE, "ready_for_charging")
    await later(seconds=20)
    assert [c.data["title"] for c in _cards(ev)][-1] == "✅ Car charged", "the next phase still arrives"


@pytest.mark.parametrize("style", [NORMAL])
async def test_vacuum_normal_style_sends_each_status_once(hass, robot, later):
    """Normal: area and battery updates don't resend; a new status (heading home) does."""
    hass.states.async_set(VAC, "cleaning", {"battery_level": 90})
    await later(seconds=20)
    for m2, batt in ((2, 88), (4, 86), (6, 84)):
        hass.states.async_set(AREA, str(m2), {"unit_of_measurement": "m²"})
        hass.states.async_set(VAC, "cleaning", {"battery_level": batt})
        await later(seconds=20)
    titles = [c.data["title"] for c in _cards(robot)]
    assert titles == ["🧹 Robot is cleaning"], titles
    hass.states.async_set(VAC, "returning", {"battery_level": 80})
    await later(seconds=20)
    assert [c.data["title"] for c in _cards(robot)][-1] == "🏠 Robot is heading home"


async def test_live_style_still_updates_every_step(hass, robot, later):
    """Live Activities keep updating as before."""
    hass.states.async_set(VAC, "cleaning", {"battery_level": 90})
    await later(seconds=20)
    for m2 in (2, 4):
        hass.states.async_set(AREA, str(m2), {"unit_of_measurement": "m²"})
        await later(seconds=20)
    assert len(_cards(robot)) >= 3


@pytest.mark.parametrize("style", [NORMAL])
async def test_vacuum_normal_style_stays_quiet_through_a_dropout(hass, robot, later):
    """Back online with the same status is not a new status."""
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    sent = len(_cards(robot))
    hass.states.async_set(VAC, "unavailable")
    await later(minutes=3)
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=1)
    assert sent == 1 and len(_cards(robot)) == sent
