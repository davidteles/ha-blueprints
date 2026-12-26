"""Drying-rack reminder: indoors (dehumidifier on) or outside (rain warning to the phones at home)."""
from __future__ import annotations

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .conftest import settle

WAITING, ON_RACK, ALERT = "input_boolean.laundry_waiting", "input_boolean.on_rack", "input_boolean.rain_alert"
PLACE, DEHUM, RAIN, WEATHER = "input_select.drying_place", "humidifier.dehumidifier", "sensor.rain_gauge", "weather.home"


def _phone(hass, entry, name, tracker_state):
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mobile_app", name)}, name=name)
    ent = er.async_get(hass).async_get_or_create("device_tracker", "mobile_app", name, device_id=dev.id, config_entry=entry)
    hass.states.async_set(ent.entity_id, tracker_state)
    return dev.id, ent.entity_id


@pytest.fixture
def rack_inputs():
    return {}


@pytest.fixture
async def rack(hass: HomeAssistant, load_blueprint, helpers, notify, rack_inputs, freezer):
    # A fixed morning start: hung before the 12:00 cutoff, so the 20:00 reminder is the same day.
    # With the real clock, runs started after noon (test time zone) put it 32 h away and failed.
    freezer.move_to("2026-11-30 09:00:00-08:00")
    await helpers(booleans=["laundry_waiting", "on_rack", "rain_alert"], datetimes=["reminder_at", "hung_at"])
    assert await async_setup_component(hass, "input_select", {"input_select": {
        "drying_place": {"options": ["Not set", "Indoors", "Outside", "Not hung"]}}})
    await hass.services.async_call("input_boolean", "turn_on", {"entity_id": WAITING}, blocking=True)
    hass.states.async_set(DEHUM, "off")
    hass.states.async_set(RAIN, "0")
    hass.states.async_set(WEATHER, "cloudy")
    entry = MockConfigEntry(domain="mobile_app")
    entry.add_to_hass(hass)
    alex, alex_tracker = _phone(hass, entry, "Alex Phone", "home")
    sam, sam_tracker = _phone(hass, entry, "Sam Phone", "not_home")
    calls = {
        "alex": async_mock_service(hass, "notify", "mobile_app_alex_phone"),
        "sam": async_mock_service(hass, "notify", "mobile_app_sam_phone"),
        "dehum_on": async_mock_service(hass, "humidifier", "turn_on"),
        "forecast": [],
        "rack_notify": notify,
        "trackers": [alex_tracker, sam_tracker],
    }
    forecast = {"items": []}

    def _resp(call):
        calls["forecast"].append(call)
        return {WEATHER: {"forecast": forecast["items"]}}

    hass.services.async_register("weather", "get_forecasts", _resp, supports_response=SupportsResponse.ONLY)
    calls["set_forecast"] = lambda items: forecast.__setitem__("items", items)
    await load_blueprint("laundry/drying_rack_reminder.yaml", {
        "waiting": WAITING, "on_rack": ON_RACK, "reminder_at": "input_datetime.reminder_at",
        "hung_at": "input_datetime.hung_at", "notify_action": "notify.phone",
        "place": PLACE, "dehumidifier": DEHUM, "rain_alert": ALERT, "rain_sensor": RAIN,
        "weather": WEATHER, "phones": [alex, sam], **rack_inputs})
    return calls


async def _hang(hass, place=None):
    if place:
        await hass.services.async_call("input_select", "select_option", {"entity_id": PLACE, "option": place}, blocking=True)
    await hass.services.async_call("input_boolean", "turn_off", {"entity_id": WAITING}, blocking=True)
    for _ in range(4):
        await hass.async_block_till_done()


def _btn(calls, prefix):
    """The id of the last button starting with prefix that was really sent (ids carry the load)."""
    ids = [a["action"] for c in calls for a in (c.data.get("data") or {}).get("actions", []) if a["action"].startswith(prefix)]
    assert ids, f"no {prefix} button was sent"
    return ids[-1]


def _titles(calls):
    return [c.data.get("title", c.data.get("message")) for c in calls]


async def test_hung_indoors_switches_the_dehumidifier_on(hass, rack):
    await _hang(hass, "Indoors")
    assert hass.states.get(ON_RACK).state == "on"
    assert len(rack["dehum_on"]) == 1
    assert not rack["alex"] and not rack["sam"], "an explicit choice asks nothing"


async def test_dehumidifier_already_on_is_left_alone(hass, rack):
    hass.states.async_set(DEHUM, "on", {"mode": "laundry"})
    await _hang(hass, "Indoors")
    assert not rack["dehum_on"]


async def test_hung_without_a_choice_waits_for_a_person(hass, rack):
    await _hang(hass)
    assert hass.states.get(ON_RACK).state == "on"
    assert hass.states.get(PLACE).state == "Not set", "a recommendation or a timeout never chooses"
    assert not rack["dehum_on"], "nothing is switched on until someone confirms"
    assert _titles(rack["alex"]) == ["👕 Laundry hung — where is it drying?"]
    assert not rack["sam"], "Sam is away"
    hass.bus.async_fire("mobile_app_notification_action", {"action": _btn(rack["alex"], "LAUNDRY_INDOORS")})
    for _ in range(6):
        await hass.async_block_till_done()
    assert hass.states.get(PLACE).state == "Indoors"
    assert len(rack["dehum_on"]) == 1, "confirmed indoors -> dehumidifier on"


async def test_answer_outside_after_waiting(hass, rack):
    await _hang(hass)
    hass.bus.async_fire("mobile_app_notification_action", {"action": _btn(rack["alex"], "LAUNDRY_OUTSIDE")})
    for _ in range(4):
        await hass.async_block_till_done()
    assert hass.states.get(PLACE).state == "Outside" and not rack["dehum_on"]


@pytest.mark.parametrize("rack_inputs", [{"no_choice": "indoors"}])
async def test_v19_behaviour_counts_it_as_indoors(hass, rack):
    await _hang(hass)
    assert hass.states.get(PLACE).state == "Indoors"
    assert len(rack["dehum_on"]) == 1
    assert _titles(rack["alex"]) == ["👕 Laundry hung — where is it drying?"]


async def test_not_hung_puts_nothing_on_the_rack(hass, rack):
    await _hang(hass, "Not hung")
    assert hass.states.get(ON_RACK).state == "off"
    assert hass.states.get(PLACE).state == "Not set"
    assert not rack["dehum_on"] and not rack["alex"]


async def test_new_wash_resets_the_place_when_the_rack_is_empty(hass, rack):
    await _hang(hass, "Outside")
    assert hass.states.get(ON_RACK).state == "on"
    await hass.services.async_call("input_boolean", "turn_off", {"entity_id": ON_RACK}, blocking=True)  # put away
    for _ in range(4):
        await hass.async_block_till_done()
    await hass.services.async_call("input_select", "select_option", {"entity_id": PLACE, "option": "Outside"}, blocking=True)
    await hass.services.async_call("input_boolean", "turn_on", {"entity_id": WAITING}, blocking=True)
    for _ in range(4):
        await hass.async_block_till_done()
    assert hass.states.get(PLACE).state == "Not set"


async def test_outside_rain_soon_warns_once_then_brought_in(hass, rack, later):
    await _hang(hass, "Outside")
    assert not rack["dehum_on"] and hass.states.get(ALERT).state == "off"
    soon = dt_util.now() + timedelta(minutes=20)
    rack["set_forecast"]([{"datetime": soon.isoformat(), "condition": "rainy", "precipitation_probability": 80}])
    await later(minutes=5)
    await hass.async_block_till_done()
    assert hass.states.get(ALERT).state == "on"
    assert len(rack["alex"]) == 1 and rack["alex"][0].data["title"].startswith("☔ Rain around")
    assert rack["alex"][0].data["data"]["push"] == {"interruption-level": "time-sensitive"}
    assert not rack["sam"]
    await later(minutes=5)
    await hass.async_block_till_done()
    assert len(rack["alex"]) == 1, "warned once, not every 5 minutes"
    hass.bus.async_fire("mobile_app_notification_action", {"action": _btn(rack["alex"], "LAUNDRY_BROUGHT_IN")})
    for _ in range(6):
        await hass.async_block_till_done()
    assert hass.states.get(PLACE).state == "Indoors"
    assert hass.states.get(ALERT).state == "off"
    assert len(rack["dehum_on"]) == 1
    assert "clear_notification" in _titles(rack["alex"])


async def test_rain_gauge_warns_everyone_when_nobody_is_home(hass, rack):
    for tracker in rack["trackers"]:
        hass.states.async_set(tracker, "not_home")
    await _hang(hass, "Outside")
    hass.states.async_set(RAIN, "0.4")
    for _ in range(4):
        await hass.async_block_till_done()
    assert hass.states.get(ALERT).state == "on"
    assert rack["alex"][0].data["title"] == "☔ Rain now — the laundry is outside"
    assert len(rack["sam"]) == 1


async def test_forecast_clears_stands_down(hass, rack, later):
    await _hang(hass, "Outside")
    hass.states.async_set(RAIN, "0.4")
    for _ in range(4):
        await hass.async_block_till_done()
    rack["set_forecast"]([{"datetime": (dt_util.now() + timedelta(hours=1)).isoformat(), "condition": "sunny"}])
    hass.states.async_set(RAIN, "0")  # dry gauge AND a real dry forecast (an empty one is not an all-clear)
    for _ in range(4):
        await hass.async_block_till_done()
    assert hass.states.get(ALERT).state == "off"


async def test_indoors_never_checks_the_forecast(hass, rack, later):
    await _hang(hass, "Indoors")
    await later(minutes=15)
    assert not rack["forecast"]


async def test_put_away_resets_to_not_set(hass, rack, later):
    await _hang(hass, "Outside")
    await later(hours=30)  # the reminder (with its Put away button) is sent
    await hass.async_block_till_done()
    hass.bus.async_fire("mobile_app_notification_action", {"action": _btn(rack["rack_notify"], "LAUNDRY_RACK_DONE")})
    for _ in range(4):
        await hass.async_block_till_done()
    assert hass.states.get(ON_RACK).state == "off"
    assert hass.states.get(PLACE).state == "Not set"


async def test_without_the_new_inputs_nothing_changes(hass, load_blueprint, helpers, notify, later):
    await helpers(booleans=["laundry_waiting", "on_rack"], datetimes=["reminder_at"])
    await hass.services.async_call("input_boolean", "turn_on", {"entity_id": WAITING}, blocking=True)
    await load_blueprint("laundry/drying_rack_reminder.yaml", {
        "waiting": WAITING, "on_rack": ON_RACK, "reminder_at": "input_datetime.reminder_at", "notify_action": "notify.phone"})
    await _hang(hass)
    await later(minutes=10)
    assert hass.states.get(ON_RACK).state == "on"
    assert not notify


async def test_rain_later_today_does_not_warn_yet(hass, rack, later):
    await _hang(hass, "Outside")
    later_rain = dt_util.now() + timedelta(minutes=90)
    rack["set_forecast"]([{"datetime": later_rain.isoformat(), "condition": "rainy", "precipitation_probability": 90}])
    await later(minutes=5)
    await hass.async_block_till_done()
    assert hass.states.get(ALERT).state == "off" and not rack["alex"]


async def test_hung_after_the_cutoff_reminds_the_next_evening(hass, rack, later, freezer):
    freezer.move_to("2026-11-30 13:00:00-08:00")  # after the 12:00 cutoff
    await _hang(hass, "Outside")
    await later(hours=30)  # next day 19:00: not yet
    assert not [c for c in rack["rack_notify"] if c.data.get("title") == "👕 Laundry on the drying rack"]
    await later(hours=1, minutes=5)  # next day 20:05
    assert _btn(rack["rack_notify"], "LAUNDRY_RACK_DONE")


async def test_outside_rain_forecast_in_inches(hass, rack, later):
    hass.states.async_set(WEATHER, "cloudy", {"precipitation_unit": "in"})
    rack["set_forecast"]([{"datetime": dt_util.now().isoformat(), "condition": "cloudy", "precipitation": 0.1}])
    await _hang(hass, "Outside")
    assert _titles(rack["alex"]) == ["☔ Rain now — the laundry is outside"]


@pytest.mark.parametrize("answer", ["dashboard", "put away"])
async def test_the_question_leaves_the_phone_when_it_is_answered_elsewhere(hass, rack, answer):
    await _hang(hass)
    assert _titles(rack["alex"]) == ["👕 Laundry hung — where is it drying?"]
    if answer == "dashboard":
        await hass.services.async_call("input_select", "select_option", {"entity_id": PLACE, "option": "Outside"}, blocking=True)
    else:
        await hass.services.async_call("input_boolean", "turn_off", {"entity_id": ON_RACK}, blocking=True)
    for _ in range(4):
        await hass.async_block_till_done()
    assert {"message": "clear_notification", "data": {"tag": "laundry-place"}} in [c.data for c in rack["alex"]]
