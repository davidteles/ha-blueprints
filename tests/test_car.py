"""Car blueprints: reminders, lock alerts and the cost of a charging session."""
from __future__ import annotations

from datetime import datetime

import pytest

from homeassistant.core import CoreState
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM

from .conftest import settle

# --- Appointment reminders ------------------------------------------------------

BOOKING = "input_datetime.booked"
FLAG = "input_boolean.is_booked"


@pytest.fixture
async def appointment(hass, helpers, notify, load_blueprint, freezer):
    freezer.move_to(datetime(2027, 1, 4, 10, 0, tzinfo=dt_util.get_default_time_zone()))
    await helpers(booleans=["is_booked"], datetimes=["booked"])

    async def _book(**inputs) -> None:
        await load_blueprint("car/appointment_reminders.yaml", {
            "booking": BOOKING, "booked_flag": FLAG, "notify_action": "notify.phone", **inputs})
        await hass.services.async_call(
            "input_datetime", "set_datetime", {"entity_id": BOOKING, "datetime": "2027-01-12 15:00:00"}, blocking=True)
        await settle(hass)
    return _book


async def test_reminder_a_week_before_says_in_7_days(hass, appointment, notify, later):
    await appointment(first_offset="-168:00:00")
    assert hass.states.get(FLAG).state == "on"
    await later(days=1, hours=5)  # 5 January, 15:00
    assert [n.data["title"] for n in notify] == ["🔧 Car inspection in 7 days"]
    assert notify[0].data["message"] == "Booked for Tuesday 12 January at 15:00."


async def test_reminders_the_day_before_and_the_same_day(appointment, notify, later):
    await appointment()
    await later(days=7, hours=5)
    await later(hours=22)
    assert [n.data["title"] for n in notify] == ["🔧 Car inspection tomorrow", "🔧 Car inspection today"]


async def test_booked_toggle_goes_off_after_the_appointment(hass, appointment, later):
    await appointment()
    await later(days=8, hours=8)
    assert hass.states.get(FLAG).state == "off"


@pytest.mark.parametrize(("now", "flag"), [
    (datetime(2027, 1, 13, 9, 0), "off"),  # the appointment passed while Home Assistant was off
    (datetime(2027, 1, 12, 14, 0), "on"),  # still to come
])
async def test_booked_toggle_is_checked_at_start(hass, helpers, notify, load_blueprint, freezer, now, flag):
    freezer.move_to(now.replace(tzinfo=dt_util.get_default_time_zone()))
    await helpers(booleans=["is_booked"], datetimes=["booked"])
    await hass.services.async_call("input_boolean", "turn_on", {"entity_id": FLAG}, blocking=True)
    await hass.services.async_call(
        "input_datetime", "set_datetime", {"entity_id": BOOKING, "datetime": "2027-01-12 15:00:00"}, blocking=True)
    hass.set_state(CoreState.not_running)
    await load_blueprint("car/appointment_reminders.yaml", {
        "booking": BOOKING, "booked_flag": FLAG, "notify_action": "notify.phone"})
    await hass.async_start()
    await settle(hass)
    assert hass.states.get(FLAG).state == flag


# --- Car left unlocked ----------------------------------------------------------

@pytest.mark.parametrize("units", [METRIC_SYSTEM, US_CUSTOMARY_SYSTEM])
@pytest.mark.parametrize(("degrees", "alerts"), [(0.0008, 0), (0.0012, 1)])  # 89 m and 133 m
async def test_unlocked_distance_is_in_meters_everywhere(hass, load_blueprint, notify, later, units, degrees, alerts):
    hass.config.units = units
    hass.states.async_set("lock.car", "locked")
    hass.states.async_set("device_tracker.car", "not_home", {"latitude": 10.0, "longitude": 10.0})
    hass.states.async_set("person.driver", "not_home", {"latitude": 10.0 + degrees, "longitude": 10.0})
    await load_blueprint("car/car_unlocked_while_away.yaml", {
        "car_lock": "lock.car", "car_tracker": "device_tracker.car", "person": "person.driver",
        "notify_action": "notify.phone"})
    hass.states.async_set("lock.car", "unlocked")
    await later(minutes=6)
    assert len(notify) == alerts


# --- Charger locked -------------------------------------------------------------

@pytest.fixture
async def charger(hass, load_blueprint, notify):
    hass.states.async_set("lock.charger", "locked")
    hass.states.async_set("binary_sensor.plugged", "off")
    await load_blueprint("car/ev_charger_locked_car_plugged.yaml", {
        "charger_lock": "lock.charger", "plugged": "binary_sensor.plugged", "notify_action": "notify.phone"})

    async def _set(entity: str, state: str) -> None:
        hass.states.async_set(entity, state)
        await settle(hass)

    await _set("binary_sensor.plugged", "on")
    assert [n.data["title"] for n in notify] == ["🔒 Charger is locked"]
    notify.clear()
    return _set


async def test_locked_alert_clears_when_unlocked(charger, notify):
    await charger("lock.charger", "unlocked")
    assert {n.data["message"] for n in notify} == {"clear_notification"}


async def test_locked_alert_clears_when_unlocked_while_offline(charger, notify):
    await charger("lock.charger", "unavailable")
    assert not notify
    await charger("lock.charger", "unlocked")
    assert {n.data["message"] for n in notify} == {"clear_notification"}


async def test_locked_alert_clears_when_the_car_is_unplugged(charger, notify):
    await charger("binary_sensor.plugged", "off")
    assert {n.data["message"] for n in notify} == {"clear_notification"}


async def test_locked_alert_stays_through_a_short_dropout(charger, notify):
    await charger("lock.charger", "unavailable")
    await charger("lock.charger", "locked")
    assert not notify


# --- Cost of a charging session ---------------------------------------------------

ENERGY = "sensor.session_energy"
PRICE = "sensor.price"
COST = "input_number.session_cost"
LAST = "input_text.last_session"


@pytest.fixture
async def session(hass, helpers, load_blueprint):
    await helpers(texts=["last_session"])
    assert await async_setup_component(hass, "input_number", {"input_number": {
        "session_cost": {"min": 0, "max": 1000, "step": 0.001, "mode": "box", "initial": 0}}})
    hass.states.async_set(ENERGY, "0.0")
    hass.states.async_set(PRICE, "0.20")
    hass.states.async_set("sensor.charger", "Connected")
    await load_blueprint("car/ev_charging_session_cost.yaml", {
        "session_energy": ENERGY, "price": PRICE, "cost": COST, "charging": "sensor.charger",
        "charging_state": "Charging", "last_session": LAST})

    async def _set(entity: str, state: str) -> None:
        hass.states.async_set(entity, state)
        await settle(hass)
    return _set


def cost(hass) -> float:
    return float(hass.states.get(COST).state)


async def test_cost_follows_the_price_and_a_new_session_starts_again(hass, session):
    await session(ENERGY, "2.0")
    await session(PRICE, "0.10")
    await session(ENERGY, "5.0")
    assert cost(hass) == pytest.approx(0.70)
    await session(ENERGY, "0.0")
    assert cost(hass) == 0
    await session(ENERGY, "1.0")
    assert cost(hass) == pytest.approx(0.10)


async def test_cost_counts_energy_added_while_the_charger_was_offline(hass, session):
    await session(ENERGY, "2.0")
    await session(ENERGY, "unavailable")
    await session(ENERGY, "unknown")
    await session(ENERGY, "6.0")
    assert cost(hass) == pytest.approx(1.20)
    await session(ENERGY, "7.0")
    assert cost(hass) == pytest.approx(1.40)


async def test_cost_new_session_that_started_while_offline(hass, session):
    await session(ENERGY, "10.0")
    await session(ENERGY, "unavailable")
    await session(ENERGY, "0.0")
    assert cost(hass) == 0
    await session(ENERGY, "1.0")
    assert cost(hass) == pytest.approx(0.20)


async def test_cost_waits_for_a_missing_price(hass, session, later):
    await session(ENERGY, "2.0")
    await session(PRICE, "unavailable")
    await session(ENERGY, "3.0")
    await session(ENERGY, "4.0")
    assert cost(hass) == pytest.approx(0.40)
    await later(minutes=2)
    await session(PRICE, "0.30")
    assert cost(hass) == pytest.approx(1.00)


async def test_last_session_is_remembered(hass, session, later):
    await session("sensor.charger", "Charging")
    await session(ENERGY, "12.5")
    await session("sensor.charger", "Connected")
    await later(seconds=31)
    assert hass.states.get(LAST).state.startswith("12.5||")


async def test_last_session_never_stores_unavailable(hass, session, later):
    await session("sensor.charger", "Charging")
    await session(ENERGY, "12.5")
    await session("sensor.charger", "Connected")
    await later(seconds=31)
    await session("sensor.charger", "Charging")
    await session("sensor.charger", "Connected")
    await session(ENERGY, "unavailable")
    await later(seconds=31)
    assert hass.states.get(LAST).state.startswith("12.5||")


async def test_last_session_that_ended_while_offline(hass, session, later):
    await session("sensor.charger", "Charging")
    await session(ENERGY, "12.5")
    await session("sensor.charger", "unavailable")
    await session("sensor.charger", "Connected")
    await later(seconds=31)
    stored = hass.states.get(LAST).state
    assert stored.startswith("12.5||")
    # A later dropout must not move the time of that session.
    await later(hours=3)
    await session("sensor.charger", "unavailable")
    await session("sensor.charger", "Connected")
    await later(seconds=31)
    assert hass.states.get(LAST).state == stored


async def test_last_session_a_late_reading_does_not_move_its_time(hass, session, later):
    """The charger's final reading often arrives after the session was stored (12.5, then 12.57)."""
    await session("sensor.charger", "Charging")
    await session(ENERGY, "12.5")
    await session("sensor.charger", "Connected")
    await later(seconds=31)
    stored = hass.states.get(LAST).state
    assert stored.startswith("12.5||")
    await session(ENERGY, "12.57")
    await later(hours=3)
    await session("sensor.charger", "unavailable")
    await session("sensor.charger", "Connected")
    await later(seconds=31)
    assert hass.states.get(LAST).state == stored, "a dropout hours later is not the end of a session"
