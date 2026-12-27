"""Short blueprints: the normal run of each one, plus the case it must stay quiet in."""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from homeassistant.core import CoreState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .conftest import REPO, settle


def local(*args) -> datetime:
    return datetime(*args, tzinfo=dt_util.get_default_time_zone())


def titles(calls) -> list[str | None]:
    return [c.data.get("title") for c in calls]


# --- Car charging outside the cheap hours ----------------------------------------

@pytest.fixture
async def normal_price(hass, notify, load_blueprint):
    hass.states.async_set("sensor.charger", "Ready")
    hass.states.async_set("binary_sensor.cheap", "off")
    hass.states.async_set("sensor.price", "0.21", {"unit_of_measurement": "EUR/kWh"})
    await load_blueprint("car/ev_charging_outside_cheap_hours.yaml", {
        "charging": "sensor.charger", "charging_state": "Charging", "cheap": "binary_sensor.cheap",
        "price": "sensor.price", "notify_action": "notify.phone"})
    return notify


async def test_charging_at_the_normal_price_is_told_after_the_grace_time(hass, normal_price, later):
    hass.states.async_set("sensor.charger", "Charging")
    await later(minutes=9)
    assert not normal_price
    await later(minutes=2)
    assert titles(normal_price) == ["🔌 Car charging at the normal price"]
    assert "(0.21 EUR/kWh now)" in normal_price[0].data["message"]


async def test_a_charge_that_runs_past_the_cheap_hours_is_told(hass, normal_price, later):
    hass.states.async_set("binary_sensor.cheap", "on")
    hass.states.async_set("sensor.charger", "Charging")
    await later(hours=3)
    assert not normal_price, "cheap hours"
    hass.states.async_set("binary_sensor.cheap", "off")
    await later(minutes=11)
    assert len(normal_price) == 1


async def test_a_short_charge_at_the_normal_price_is_not_told(hass, normal_price, later):
    hass.states.async_set("sensor.charger", "Charging")
    await later(minutes=5)
    hass.states.async_set("sensor.charger", "Ready")
    await later(minutes=30)
    assert not normal_price


# --- Car not plugged in -----------------------------------------------------------

@pytest.fixture
async def plug_reminder(hass, notify, load_blueprint, freezer):
    freezer.move_to(local(2027, 1, 4, 21, 59))
    hass.states.async_set("person.driver", "home")
    hass.states.async_set("sensor.car_battery", "30", {"device_class": "battery"})
    hass.states.async_set("input_number.remind_below", "40")
    hass.states.async_set("binary_sensor.car_plug", "off")
    await load_blueprint("car/ev_not_plugged_in.yaml", {
        "person": "person.driver", "battery": "sensor.car_battery", "threshold": "input_number.remind_below",
        "plugged": "binary_sensor.car_plug", "notify_action": "notify.phone"})
    return notify


async def test_not_plugged_in_reminds_then_thanks_and_clears(hass, plug_reminder, later):
    await later(minutes=2)
    assert titles(plug_reminder) == ["🔌 Plug in the car"]
    assert "30%" in plug_reminder[0].data["message"] and "40%" in plug_reminder[0].data["message"]
    hass.states.async_set("binary_sensor.car_plug", "on")
    await later(seconds=1)
    assert titles(plug_reminder)[-1] == "✅ Car plugged in"
    await later(minutes=11)
    assert plug_reminder[-1].data["message"] == "clear_notification"


@pytest.mark.parametrize(("entity", "state"), [
    ("person.driver", "not_home"), ("binary_sensor.car_plug", "on"), ("sensor.car_battery", "80")])
async def test_not_plugged_in_stays_quiet_when_there_is_nothing_to_do(hass, plug_reminder, later, entity, state):
    hass.states.async_set(entity, state)
    await later(minutes=2)
    assert not plug_reminder


# --- Gas meter pulses -------------------------------------------------------------

@pytest.fixture
async def gas(hass, load_blueprint, later):
    assert await async_setup_component(hass, "counter", {"counter": {"total": {}, "heating": {}, "other": {}}})
    hass.states.async_set("binary_sensor.pulse", "off")
    hass.states.async_set("climate.home", "heat", {"hvac_action": "idle"})
    await load_blueprint("energy/gas_meter_pulses.yaml", {
        # seconds, not the default 500 ms: the test clock runs timers up to half a second early
        "debounce": {"seconds": 3}, "pulse": "binary_sensor.pulse", "total": "counter.total", "heating_counter": "counter.heating",
        "other_counter": "counter.other", "heating_active": "climate.home"})

    async def _pulse() -> None:
        hass.states.async_set("binary_sensor.pulse", "on")
        await later(seconds=5)
        for bounce in ("off", "on", "off"):
            hass.states.async_set("binary_sensor.pulse", bounce)
            await later(seconds=1)
        await later(seconds=5)

    def _counts() -> tuple[int, int, int]:
        return tuple(int(hass.states.get(f"counter.{c}").state) for c in ("total", "heating", "other"))
    return _pulse, _counts


async def test_gas_pulses_count_once_and_are_split(hass, gas):
    pulse, counts = gas
    await pulse()
    assert counts() == (1, 0, 1), "a bouncing contact is one pulse"
    hass.states.async_set("climate.home", "heat", {"hvac_action": "heating"})
    await pulse()
    await pulse()
    assert counts() == (3, 2, 1)


async def test_gas_a_sensor_that_drops_out_is_not_a_pulse(hass, gas, later):
    _, counts = gas
    hass.states.async_set("binary_sensor.pulse", "on")
    await later(seconds=2)
    hass.states.async_set("binary_sensor.pulse", "unavailable")
    await later(minutes=5)
    hass.states.async_set("binary_sensor.pulse", "on")
    await later(seconds=2)
    assert counts() == (0, 0, 0)


# --- Shower light -----------------------------------------------------------------

@pytest.fixture
async def shower(hass, load_blueprint):
    hass.states.async_set("sensor.humidity_rate", "0.1")
    hass.states.async_set("light.mirror", "on")
    hass.states.async_set("light.bathroom", "off")
    await load_blueprint("lights/shower_light.yaml", {
        "humidity_rate": "sensor.humidity_rate", "while_on": "light.mirror", "turn_on": "light.bathroom"})
    return async_mock_service(hass, "homeassistant", "turn_on")


async def test_shower_turns_the_main_light_on(hass, shower, later):
    hass.states.async_set("sensor.humidity_rate", "1.9")
    await later(seconds=1)
    assert not shower
    hass.states.async_set("sensor.humidity_rate", "4.2")
    await later(seconds=1)
    assert [c.data["entity_id"] for c in shower] == [["light.bathroom"]]


@pytest.mark.parametrize(("entity", "state"), [("light.mirror", "off"), ("light.bathroom", "on")])
async def test_shower_leaves_the_light_alone(hass, shower, later, entity, state):
    hass.states.async_set(entity, state)
    hass.states.async_set("sensor.humidity_rate", "4.2")
    await later(seconds=1)
    assert not shower


# --- Weekly safety check ----------------------------------------------------------

@pytest.fixture
async def weekly(hass, notify, load_blueprint, freezer):
    """Saturday morning; three sensors, one of them with a battery."""
    freezer.move_to(local(2027, 1, 2, 9, 59))
    entry = MockConfigEntry(domain="zha", title="Zigbee")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("zha", "leak")}, name="Kitchen leak")
    reg = er.async_get(hass)
    for platform, key in (("binary_sensor", "kitchen_leak"), ("sensor", "kitchen_leak_battery")):
        reg.async_get_or_create(platform, "zha", key, suggested_object_id=key, config_entry=entry, device_id=device.id)
    hass.states.async_set("binary_sensor.kitchen_leak", "off", {"friendly_name": "Kitchen leak Moisture"})
    hass.states.async_set("sensor.kitchen_leak_battery", "80", {"device_class": "battery"})
    hass.states.async_set("binary_sensor.smoke", "off", {"friendly_name": "Hall smoke"})
    hass.states.async_set("binary_sensor.door", "off", {"friendly_name": "Front door"})
    report = async_mock_service(hass, "persistent_notification", "create")
    await load_blueprint("safety/weekly_safety_check.yaml", {
        "sensors": ["binary_sensor.kitchen_leak", "binary_sensor.smoke", "binary_sensor.door"],
        "tap_url": "/lovelace/safety", "notify_action": "notify.phone"})
    return notify, report


async def test_weekly_check_runs_on_its_day_only(hass, weekly, later):
    notify, report = weekly
    await later(minutes=2)
    assert not notify and not report, "Saturday"
    await later(days=1)
    assert notify[-1].data["message"] == "✅ All 3 safety sensors are online. Tap for the full report."
    assert notify[-1].data["data"] == {"tag": "weekly-safety-check", "url": "/lovelace/safety"}
    assert "**Lowest battery:** Kitchen leak 80%" in report[-1].data["message"]


async def test_weekly_check_lists_what_needs_attention(hass, weekly, later):
    notify, report = weekly
    hass.states.async_set("sensor.kitchen_leak_battery", "12", {"device_class": "battery"})
    hass.states.async_set("binary_sensor.smoke", "unavailable", {"friendly_name": "Hall smoke"})
    await later(days=1, minutes=2)
    assert notify[-1].data["message"].startswith(
        "⚠️ 2 things need attention: Kitchen leak battery 12%, Hall smoke is offline.")
    text = report[-1].data["message"]
    assert "**Sensors (1 of 3 OK)**" in text and "- ⚠️ **Hall smoke**: offline" in text


# --- Team Tracker match memory ----------------------------------------------------

TEAM = "sensor.my_team"


@pytest.fixture
async def match(hass, helpers, load_blueprint, freezer):
    freezer.move_to(local(2027, 1, 9, 20, 30))
    await helpers(texts=["goal_by"], datetimes=["ended", "goal_at"])

    async def _set(state: str, ours=None, theirs=None) -> None:
        hass.states.async_set(TEAM, state, {
            "team_name": "Home Team", "opponent_name": "Visitors", "team_score": ours, "opponent_score": theirs})
        await settle(hass)
    await _set("PRE")
    await load_blueprint("sports/team_tracker_match_memory.yaml", {
        "team": [TEAM], "ended_at": "input_datetime.ended", "goal_by": "input_text.goal_by",
        "goal_at": "input_datetime.goal_at"})
    return _set


def stamp(hass, helper: str) -> datetime:
    return dt_util.as_local(dt_util.utc_from_timestamp(hass.states.get(f"input_datetime.{helper}").attributes["timestamp"]))


async def test_match_goals_and_final_whistle(hass, match, later):
    await match("IN", 0, 0)
    assert hass.states.get("input_text.goal_by").state in ("", "unknown"), "kick-off is not a goal"
    await later(minutes=20)
    await match("IN", 1, 0)
    assert hass.states.get("input_text.goal_by").state == "Home Team"
    assert stamp(hass, "goal_at") == local(2027, 1, 9, 20, 50)
    await match("IN", 0, 0)
    assert hass.states.get("input_text.goal_by").state == "", "the goal was taken back"
    await later(minutes=10)
    await match("IN", 0, 1)
    assert hass.states.get("input_text.goal_by").state == "Visitors"
    await later(minutes=60)
    await match("POST", 0, 1)
    assert stamp(hass, "ended") == local(2027, 1, 9, 22, 0)


async def test_match_a_dropout_or_the_next_match_is_never_a_goal(hass, match):
    await match("IN", 2, 1)
    before = hass.states.get("input_text.goal_by").state
    hass.states.async_set(TEAM, "unavailable")
    await settle(hass)
    await match("IN", 2, 1)
    await match("POST", 2, 1)
    await match("PRE", 0, 0)
    await match("IN", 3, 0)
    assert hass.states.get("input_text.goal_by").state == before


# --- Pause apps during backups ----------------------------------------------------

NEXT, MANAGER = "sensor.next_backup", "sensor.backup_manager"


@pytest.fixture
def apps(hass):
    return [(name, async_mock_service(hass, "hassio", name)) for name in ("app_stop", "app_start")]


@pytest.fixture
async def backups(hass, apps, load_blueprint, freezer):
    freezer.move_to(local(2027, 1, 5, 4, 0))
    hass.states.async_set(NEXT, local(2027, 1, 5, 4, 45).isoformat(), {"device_class": "timestamp"})
    hass.states.async_set(MANAGER, "idle")

    async def _load() -> None:
        await load_blueprint("system/pause_apps_during_backups.yaml", {
            "apps": "core_whisper, other_app", "next_backup": NEXT, "manager_state": MANAGER})
    return _load


def done(apps) -> dict[str, list[str]]:
    return {name: [c.data["app"] for c in calls] for name, calls in apps}


async def test_apps_stop_before_the_backup_and_start_after_it(hass, backups, apps, later):
    await backups()
    await later(minutes=39)
    assert done(apps) == {"app_stop": [], "app_start": []}
    await later(minutes=2)
    assert done(apps)["app_stop"] == ["core_whisper", "other_app"]
    await later(minutes=5)
    hass.states.async_set(MANAGER, "create_backup")
    await later(minutes=20)
    assert done(apps)["app_start"] == []
    hass.states.async_set(MANAGER, "idle")
    await later(seconds=1)
    await later(minutes=2)
    assert done(apps)["app_start"] == ["core_whisper", "other_app"]


async def test_apps_start_again_when_the_backup_never_starts(hass, backups, apps, later):
    await backups()
    await later(minutes=41)
    assert done(apps)["app_stop"] and not done(apps)["app_start"]
    await later(minutes=31)
    await later(minutes=2)
    assert done(apps)["app_start"] == ["core_whisper", "other_app"]


async def test_apps_start_again_after_a_restart(hass, backups, apps, later):
    """Home Assistant restarted in the middle: nobody else would start them."""
    hass.set_state(CoreState.not_running)
    await backups()
    await hass.async_start()
    await later(minutes=3)
    assert done(apps) == {"app_stop": [], "app_start": ["core_whisper", "other_app"]}


# --- Robot vacuum: pause or continue ----------------------------------------------

@pytest.mark.parametrize(("state", "action"), [
    ("cleaning", "pause"), ("returning", "pause"), ("paused", "start"), ("error", "start"),
    ("docked", None), ("unavailable", None)])
async def test_vacuum_pause_or_continue(hass, load_blueprint, state, action):
    calls = {name: async_mock_service(hass, "vacuum", name) for name in ("pause", "start")}
    hass.states.async_set("vacuum.robot", state)
    folder = Path(hass.config.path("blueprints", "script", "test"))
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "blueprints" / "script" / "cleaning" / "vacuum_pause_or_continue.yaml", folder)
    assert await async_setup_component(hass, "script", {"script": {"toggle_robot": {
        "use_blueprint": {"path": "test/vacuum_pause_or_continue.yaml", "input": {"vacuum": "vacuum.robot"}}}}})
    await hass.services.async_call("script", "toggle_robot", blocking=True)
    assert [name for name, c in calls.items() if c] == ([action] if action else [])
