"""EV charging Live Activity: unplugging, the wall charger starting first, and the time left."""
from __future__ import annotations

import pytest

from homeassistant.core import HomeAssistant

from .conftest import owned_by, settle

STATE, PLUG, CHARGER, CAR = "sensor.car_charging_state", "binary_sensor.car_plug", "sensor.wallbox_status", "device_tracker.car"
BATTERY, LIMIT, POWER, LEFT, PHASE = "sensor.car_battery", "sensor.car_limit", "sensor.car_power", "sensor.car_time_left", "input_text.car_phase"


@pytest.fixture
def start():
    """Starting states; tests override what they need."""
    return {STATE: "ready_for_charging", PLUG: "on", CHARGER: "Ready", CAR: "not_home", LEFT: ("unknown", "min")}


@pytest.fixture
async def ev(hass: HomeAssistant, load_blueprint, helpers, notify, start):
    await helpers(texts=["car_phase"])
    for entity, value in start.items():
        if entity == LEFT:
            hass.states.async_set(LEFT, value[0], {"unit_of_measurement": value[1], "device_class": "duration"})
        else:
            hass.states.async_set(entity, value)
    hass.states.async_set(BATTERY, "55", {"device_class": "battery", "unit_of_measurement": "%"})
    hass.states.async_set(LIMIT, "80")
    hass.states.async_set(POWER, "123.9")
    await load_blueprint("car/ev_charging_live_activity.yaml", {
        "charging_state": STATE, "plug": PLUG, "charger_status": CHARGER, "car_location": CAR,
        "battery": BATTERY, "limit": LIMIT, "power": POWER, "remaining_time": LEFT,
        "phase_helper": PHASE, "notify_action": "notify.phone"})
    return notify


def _cards(calls):
    return [(c.data.get("title"), c.data.get("message")) for c in calls if c.data.get("message") != "clear_notification"]


async def test_charging_card_shows_time_left_not_the_percentage_twice(hass, ev, later):
    hass.states.async_set(LEFT, "15", {"unit_of_measurement": "min", "device_class": "duration"})
    hass.states.async_set(STATE, "charging")
    await later(seconds=1)
    title, message = _cards(ev)[-1]
    assert title == "⚡ Car charging"
    assert message.startswith("15 min left · 80% at "), message
    assert "124 kW" in message, "DC power is rounded"
    assert "55% →" not in message, "the percentage is already on the card"
    assert hass.states.get(PHASE).state == "charging"


@pytest.mark.parametrize("start", [{STATE: "ready_for_charging", PLUG: "on", CHARGER: "Ready", CAR: "not_home", LEFT: ("1.5", "h")}])
async def test_time_left_in_hours(hass, ev, later):
    hass.states.async_set(STATE, "charging")
    await later(seconds=1)
    assert _cards(ev)[-1][1].startswith("1 h 30 min left"), _cards(ev)[-1][1]


async def test_no_estimate_says_charging_to_the_limit(hass, ev, later):
    hass.states.async_set(STATE, "charging")
    await later(seconds=1)
    assert _cards(ev)[-1][1].startswith("Charging to 80%")


async def test_unplugging_never_flashes_a_plugged_in_card(hass, ev, later):
    hass.states.async_set(STATE, "charging")
    await later(seconds=20)
    before = len(_cards(ev))
    # The car says "connect cable" a few seconds before its plug sensor turns off.
    hass.states.async_set(STATE, "connect_cable")
    await later(seconds=5)
    assert len(_cards(ev)) == before, f"no new card after unplugging: {_cards(ev)[before:]}"
    assert hass.states.get(PHASE).state == "none"
    assert any(c.data.get("message") == "clear_notification" for c in ev), "the charging card is closed"


@pytest.mark.parametrize("start", [{STATE: "connect_cable", PLUG: "off", CHARGER: "Ready", CAR: "unknown", LEFT: ("unknown", "min")}])
async def test_wall_charger_starts_the_card_before_the_car_reports(hass, ev, later):
    hass.states.async_set(CHARGER, "Charging")
    await later(seconds=1)
    assert _cards(ev) and _cards(ev)[-1][0] == "⚡ Car charging", _cards(ev)
    assert hass.states.get(PHASE).state == "charging"


@pytest.mark.parametrize("start", [{STATE: "charging", PLUG: "on", CHARGER: "Charging", CAR: "home", LEFT: ("30", "min")}])
async def test_charger_waiting_for_the_car_after_charging_means_charged(hass, ev, later):
    hass.states.async_set(POWER, "7.2")  # any trigger: the card starts as charging
    await later(seconds=20)
    assert hass.states.get(PHASE).state == "charging"
    hass.states.async_set(STATE, "ready_for_charging")
    hass.states.async_set(CHARGER, "Waiting for car demand")
    await later(seconds=20)
    assert hass.states.get(PHASE).state == "charged", "the car is full even before its battery % arrives"
    assert _cards(ev)[-1][0] == "✅ Car charged"


@pytest.mark.parametrize("start", [{STATE: "connect_cable", PLUG: "off", CHARGER: "Ready", CAR: "not_home", LEFT: ("unknown", "min")}])
async def test_charger_status_is_ignored_while_the_car_is_away(hass, ev, later):
    hass.states.async_set(CHARGER, "Charging")  # someone else's car on our charger, ours is away
    await settle(hass)
    await later(seconds=1)
    assert not _cards(ev)


def _cleared(calls):
    return [c.data["data"]["tag"] for c in calls if c.data.get("message") == "clear_notification"]


async def test_closes_are_sent_again_but_never_for_the_card_showing(hass, ev, later):
    hass.states.async_set(STATE, "charging")
    await later(seconds=20)
    assert hass.states.get(PHASE).state == "charging"
    hass.states.async_set(STATE, "connect_cable")
    await later(seconds=30)
    assert hass.states.get(PHASE).state == "none"
    assert _cleared(ev).count("live_car_charging") == 1, "closed when unplugged"
    await later(minutes=2)
    assert _cleared(ev).count("live_car_charging") == 2, "sent again 2 min later"
    await later(minutes=8)
    assert _cleared(ev).count("live_car_charging") == 3, "and 10 min later"
    await later(minutes=30)
    assert _cleared(ev).count("live_car_charging") == 3, "then it stops"


async def test_resend_keeps_the_charging_card(hass, ev, later):
    hass.states.async_set(STATE, "charging")
    await later(minutes=11)
    assert "live_car_charging" not in _cleared(ev)
    assert {"live_car_plugged", "live_car_charged"} <= set(_cleared(ev))


async def test_resend_is_best_effort_a_reload_drops_it(hass, ev, later):
    """A reload or restart before the 2-min resend drops both resends (best effort)."""
    hass.states.async_set(STATE, "charging")
    await later(seconds=20)
    hass.states.async_set(STATE, "connect_cable")
    await later(seconds=30)
    assert _cleared(ev).count("live_car_charging") == 1
    for svc in ("turn_off", "turn_on"):
        await hass.services.async_call("automation", svc, {"entity_id": "automation.test_ev_charging_live_activity"}, blocking=True)
    await later(minutes=2)
    await later(minutes=8)
    assert _cleared(ev).count("live_car_charging") == 1, "no resend after a reload"


# --- Wall charger names, offline car data, units ----------------------------------

@pytest.mark.parametrize("start", [{STATE: "connect_cable", PLUG: "off", CHARGER: "Ready", CAR: "home", LEFT: ("unknown", "min")}])
async def test_locked_charger_without_a_car_shows_nothing(hass, ev, later):
    hass.states.async_set(CHARGER, "Locked")
    await later(minutes=10)
    assert not _cards(ev)


@pytest.mark.parametrize("start", [{STATE: "connect_cable", PLUG: "off", CHARGER: "Ready", CAR: "home", LEFT: ("unknown", "min")}])
async def test_locked_charger_with_a_car_shows_plugged_in(hass, ev, later):
    """Wallbox says "Locked, car connected": that comma is not a separator."""
    hass.states.async_set(CHARGER, "Locked, car connected")
    await later(seconds=1)
    assert _cards(ev)[-1][0] == "🔌 Car plugged in"


async def test_card_stays_as_it_is_while_the_car_is_offline(hass, ev, later):
    hass.states.async_set(STATE, "charging")
    await later(minutes=11)
    cards, cleared = len(_cards(ev)), _cleared(ev).count("live_car_charging")
    for entity in (STATE, PLUG, BATTERY, POWER, LEFT):
        hass.states.async_set(entity, "unavailable")
    await later(minutes=30)
    assert hass.states.get(PHASE).state == "charging"
    assert len(_cards(ev)) == cards, f"nothing sent without data: {_cards(ev)[cards:]}"
    assert _cleared(ev).count("live_car_charging") == cleared, "the card is not closed"


async def test_charged_card_survives_a_dropout(hass, ev, later):
    hass.states.async_set(STATE, "charging")
    await later(seconds=20)
    hass.states.async_set(BATTERY, "80", {"device_class": "battery", "unit_of_measurement": "%"})
    hass.states.async_set(STATE, "ready_for_charging")
    await later(seconds=20)
    assert hass.states.get(PHASE).state == "charged"
    for entity in (STATE, PLUG, BATTERY):
        hass.states.async_set(entity, "unavailable")
    await later(minutes=30)
    hass.states.async_set(BATTERY, "80", {"device_class": "battery", "unit_of_measurement": "%"})
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(STATE, "ready_for_charging")
    await later(minutes=10)
    assert hass.states.get(PHASE).state == "charged"
    assert {title for title, _ in _cards(ev)[-2:]} == {"✅ Car charged"}


async def test_unplugged_while_offline_closes_the_card_when_it_is_back(hass, ev, later):
    hass.states.async_set(STATE, "charging")
    await later(seconds=20)
    hass.states.async_set(STATE, "unavailable")
    hass.states.async_set(PLUG, "unavailable")
    await later(minutes=5)
    hass.states.async_set(STATE, "connect_cable")
    await later(seconds=1)
    assert hass.states.get(PHASE).state == "none"
    assert _cleared(ev)[-1] == "live_car_charging"


@pytest.mark.parametrize("start", [{STATE: "unavailable", PLUG: "unavailable", CHARGER: "Ready", CAR: "home", LEFT: ("unavailable", "min")}])
async def test_charger_card_without_car_data_never_says_0_percent(hass, ev, later):
    hass.states.async_set(BATTERY, "unavailable")
    hass.states.async_set(CHARGER, "Scheduled")
    await later(seconds=20)
    hass.states.async_set(CHARGER, "Charging")
    await later(seconds=20)
    hass.states.async_set(CHARGER, "Waiting for car demand")
    await later(seconds=20)
    assert [title for title, _ in _cards(ev)] == ["🔌 Car plugged in", "⚡ Car charging", "✅ Car charged"]
    assert not any("0% →" in message or message.startswith("0%") for _, message in _cards(ev)), _cards(ev)
    assert "0%" not in {c.data["data"].get("critical_text") for c in ev}


async def test_power_in_watts_is_shown_in_kilowatts(hass, ev, later):
    hass.states.async_set(POWER, "7360", {"unit_of_measurement": "W", "device_class": "power"})
    hass.states.async_set(STATE, "charging")
    await later(seconds=20)
    assert " · 7.4 kW" in _cards(ev)[-1][1], _cards(ev)[-1][1]


@pytest.mark.parametrize("start", [{STATE: "charging", PLUG: "on", CHARGER: "Charging", CAR: "home", LEFT: ("30", "min")}])
@pytest.mark.parametrize(("domain", "phase"), [("wallbox", "charging"), ("another_brand", "none")])
async def test_disconnected_is_a_wallbox_without_internet_but_no_car_elsewhere(hass, ev, later, domain, phase):
    """Wallbox says "Disconnected" when the charger itself is offline; other brands when no car is plugged in."""
    owned_by(hass, CHARGER, domain)
    hass.states.async_set(POWER, "7.2")  # any trigger: the card starts as charging
    await later(seconds=20)
    assert hass.states.get(PHASE).state == "charging"
    cleared = _cleared(ev).count("live_car_charging")
    hass.states.async_set(CHARGER, "Disconnected")
    await later(seconds=90)
    assert hass.states.get(PHASE).state == phase
    assert (_cleared(ev).count("live_car_charging") > cleared) == (phase == "none")


@pytest.mark.parametrize("start", [{STATE: "unavailable", PLUG: "unavailable", CHARGER: "Charging", CAR: "home", LEFT: ("unavailable", "min")}])
async def test_unplugged_while_the_wallbox_was_offline_closes_the_card(hass, ev, later):
    owned_by(hass, CHARGER, "wallbox")
    hass.states.async_set(POWER, "7.2")
    await later(seconds=20)
    hass.states.async_set(CHARGER, "Disconnected")
    await later(minutes=20)
    assert hass.states.get(PHASE).state == "charging", "nobody can tell: the card stays as it is"
    hass.states.async_set(CHARGER, "Ready")
    await later(seconds=20)
    assert hass.states.get(PHASE).state == "none"
