"""Freezer watch, a room that lost its power, and a number out of range."""
from __future__ import annotations

import pytest

from homeassistant.core import CoreState

from .conftest import settle


def titles(notify) -> list[str]:
    return [c.data.get("title") or c.data["message"] for c in notify]


async def put(hass, entity_id, *states, **attributes) -> None:
    for state in states:
        hass.states.async_set(entity_id, state, attributes or None)
        await settle(hass)


async def start(hass) -> None:
    await hass.async_start()
    await settle(hass)


# --- Freezer watch ------------------------------------------------------------------------------

PLUG, POWER = "switch.freezer_plug", "sensor.freezer_plug_power"


@pytest.fixture
async def freezer_plug(hass, load_blueprint, notify):
    """The blueprint with a plug that obeys, unless `plug_works` is False."""
    hass.data["plug_works"] = True
    switched = []

    async def _turn_on(call):
        switched.append(call)
        if hass.data["plug_works"]:
            hass.states.async_set(PLUG, "on")

    hass.services.async_register("switch", "turn_on", _turn_on)

    async def _load(plug="on", watts="80", **inputs):
        hass.states.async_set(PLUG, plug)
        hass.states.async_set(POWER, watts)
        await load_blueprint("safety/freezer_watch.yaml", {
            "plug": PLUG, "power": POWER, "max_rest": {"hours": 1}, "max_run": {"hours": 2},
            "notify_action": "notify.phone", **inputs})
        return switched
    return _load


async def test_freezer_normal_day_is_quiet(hass, freezer_plug, notify, later):
    await freezer_plug()
    for _ in range(30):
        await put(hass, POWER, "85")
        await later(minutes=14)
        await put(hass, POWER, "0.4")
        await later(minutes=25)
    assert not notify


async def test_freezer_switched_off_by_mistake(hass, freezer_plug, notify, later):
    switched = await freezer_plug()
    await put(hass, PLUG, "off")
    assert len(switched) == 1 and hass.states.is_state(PLUG, "on")
    assert titles(notify) == ["🧊 Freezer was off"]
    assert "critical" not in str(notify[0].data)


async def test_freezer_does_not_switch_on_again(hass, freezer_plug, notify, later):
    switched = await freezer_plug()
    hass.data["plug_works"] = False
    await put(hass, PLUG, "off")
    await later(seconds=16)
    assert titles(notify) == ["🚨 Freezer is OFF"]
    assert notify[0].data["data"]["push"]["sound"]["critical"] == 1
    for _ in range(5):
        await later(minutes=2, seconds=1)
    assert titles(notify) == ["🚨 Freezer is OFF"] * 2, "again after 10 minutes"
    assert len(switched) == 7
    hass.data["plug_works"] = True
    await later(minutes=2, seconds=1)
    assert titles(notify)[-1] == "✅ Freezer is on again"
    assert {c.data["data"]["tag"] for c in notify} == {"watch-switch-freezer_plug-off"}


async def test_freezer_stopped_cooling_and_starts_again(hass, freezer_plug, notify, later):
    await freezer_plug()
    await put(hass, POWER, "0.4")
    await later(minutes=59)
    assert not notify
    await later(minutes=2)
    assert titles(notify) == ["🧊 Freezer is not running"]
    assert "hasn't cooled for 1 h." in notify[0].data["message"]
    await put(hass, POWER, "unavailable")
    assert len(notify) == 1, "offline is not running again"
    await put(hass, POWER, "90")
    assert titles(notify)[1:] == ["✅ Freezer is running again"]


async def test_freezer_runs_without_a_break(hass, freezer_plug, notify, later):
    await freezer_plug(watts="0.4")
    await put(hass, POWER, "90")
    for _ in range(12):
        await later(minutes=10)
        await put(hass, POWER, "91", "90")
    assert titles(notify) == ["🧊 Freezer runs without a break"]
    assert "running for 2 h." in notify[0].data["message"]
    await put(hass, POWER, "0.4")
    assert titles(notify)[1:] == ["✅ Freezer rests again"]


async def test_freezer_no_warning_when_it_always_runs(hass, freezer_plug, notify, later):
    await freezer_plug(watts="0.4", warn_nonstop=False)
    await put(hass, POWER, "90")
    await later(hours=5)
    assert not notify


async def test_freezer_plug_offline(hass, freezer_plug, notify, later):
    await freezer_plug()
    await put(hass, PLUG, "unavailable")
    await put(hass, POWER, "unavailable")
    await later(minutes=14)
    await put(hass, PLUG, "on")
    await later(minutes=5)
    assert not notify, "a short dropout"
    await put(hass, PLUG, "unavailable")
    await later(minutes=16)
    assert titles(notify) == ["🧊 Freezer: plug offline"]
    await later(hours=3)
    assert len(notify) == 1, "not also 'not running'"
    await put(hass, PLUG, "off")
    assert "✅ Freezer: plug online again" in titles(notify) and hass.states.is_state(PLUG, "on")


@pytest.mark.parametrize(("plug", "watts", "title", "after"), [
    ("off", "0", "🧊 Freezer was off", 0),
    ("unavailable", "unavailable", "🧊 Freezer: plug offline", 16),
    ("on", "0.4", "🧊 Freezer is not running", 61),
    ("on", "90", "🧊 Freezer runs without a break", 121),
])
async def test_freezer_trouble_from_before_a_restart(hass, freezer_plug, notify, later, plug, watts, title, after):
    hass.set_state(CoreState.not_running)
    await freezer_plug(plug, watts)
    await start(hass)
    if after:
        await later(minutes=after - 2)
        assert title not in titles(notify)
        await later(minutes=2)
    assert [t for t in titles(notify) if t != "clear_notification"] == [title]


async def test_freezer_plug_back_a_minute_after_the_restart_alerts_once(hass, freezer_plug, notify, later):
    hass.set_state(CoreState.not_running)
    await freezer_plug("unavailable", "unavailable")
    await start(hass)
    await later(minutes=1)
    await put(hass, PLUG, "on")
    await put(hass, POWER, "0.4")
    await later(minutes=59, seconds=30)
    await later(minutes=5)
    assert [t for t in titles(notify) if t != "clear_notification"] == ["🧊 Freezer is not running"]


async def test_freezer_all_fine_after_a_restart_clears_old_alerts(hass, freezer_plug, notify, later):
    hass.set_state(CoreState.not_running)
    await freezer_plug("on", "80")
    await start(hass)
    await later(minutes=10)
    await put(hass, POWER, "0.4")
    await later(minutes=30)
    await put(hass, POWER, "80")
    await later(minutes=30)
    assert {c.data["message"] for c in notify} == {"clear_notification"}
    assert {c.data["data"]["tag"].rsplit("-", 1)[1] for c in notify} == {"offline", "stopped", "nonstop"}


# --- A room lost its power ------------------------------------------------------------------------

LIGHT, WIFI, ZIGBEE = "light.storage", "light.living_room", "sensor.kitchen_temperature"


@pytest.fixture
async def storage(hass, load_blueprint, notify):
    async def _load(state="on", **inputs):
        for entity_id in (PLUG, LIGHT):
            hass.states.async_set(entity_id, state)
        hass.states.async_set(WIFI, "off")
        hass.states.async_set(ZIGBEE, "21")
        await load_blueprint("safety/room_lost_power.yaml", {
            "devices": [PLUG, LIGHT], "elsewhere": [WIFI, ZIGBEE], "notify_action": "notify.phone", **inputs})
        return notify
    return _load


async def test_breaker_tripped(hass, storage, later):
    notify = await storage()
    await put(hass, PLUG, "unavailable")
    await later(minutes=1)
    await put(hass, LIGHT, "unavailable")
    await later(minutes=9, seconds=30)
    assert not notify, "one of them for 10 minutes is not enough"
    await later(minutes=1)
    assert titles(notify) == ["🚨 Storage room has no power"]
    assert notify[0].data["data"]["push"]["sound"]["critical"] == 1
    assert "Check the breaker." in notify[0].data["message"]
    for _ in range(3):
        await later(minutes=30, seconds=1)
    assert len(notify) == 4, "again every 30 minutes"
    await put(hass, PLUG, "off")
    assert titles(notify)[-1] == "✅ Storage room: power is back"
    assert "after 1.7 h" in notify[-1].data["message"]
    assert len({c.data["data"]["tag"] for c in notify}) == 1


async def test_one_plug_that_dropped_out_is_not_a_power_cut(hass, storage, later):
    notify = await storage()
    await put(hass, PLUG, "unavailable")
    await later(hours=5)
    assert not notify


async def test_network_down_everywhere(hass, storage, later):
    notify = await storage()
    for entity_id in (PLUG, LIGHT, WIFI):
        await put(hass, entity_id, "unavailable")
    await later(minutes=40)
    assert not notify
    await put(hass, WIFI, "off")
    assert titles(notify) == ["🚨 Storage room has no power"], "the network is back, the room is not"


async def test_network_down_for_long_is_told_once_quietly(hass, storage, later):
    notify = await storage()
    for entity_id in (PLUG, LIGHT, ZIGBEE):
        await put(hass, entity_id, "unavailable")
    await later(minutes=11)
    await later(minutes=61)
    assert titles(notify) == ["⚠️ Storage room: devices offline"] and "critical" not in str(notify[0].data)
    await later(hours=4)
    assert len(notify) == 1
    await put(hass, LIGHT, "on")
    assert titles(notify)[-1] == "✅ Storage room: power is back"


async def test_short_dropout_of_everything_is_quiet(hass, storage, later):
    notify = await storage()
    for _ in range(4):
        for entity_id in (PLUG, LIGHT):
            await put(hass, entity_id, "unavailable")
        await later(minutes=5)
        for entity_id in (PLUG, LIGHT):
            await put(hass, entity_id, "on")
        await later(minutes=5)
    assert not notify


async def test_no_power_since_before_a_restart(hass, storage, later):
    hass.set_state(CoreState.not_running)
    notify = await storage("unavailable")
    await start(hass)
    await later(minutes=9)
    assert not notify
    await later(minutes=1, seconds=1)
    await later(seconds=31)
    assert titles(notify) == ["🚨 Storage room has no power"]
    assert "since before Home Assistant started" in notify[0].data["message"]


async def test_a_deleted_entity_does_not_block_the_alert(hass, storage, later):
    notify = await storage()
    hass.states.async_remove(LIGHT)
    await put(hass, PLUG, "unavailable")
    await later(minutes=11)
    assert titles(notify) == ["🚨 Storage room has no power"]


# --- Number out of range ------------------------------------------------------------------------

VOLTAGE = "sensor.mains_voltage"


@pytest.fixture
async def voltage(hass, load_blueprint, notify):
    async def _load(value="231", **inputs):
        hass.states.async_set(VOLTAGE, value, {"unit_of_measurement": "V", "friendly_name": "Mains voltage"})
        await load_blueprint("system/number_out_of_range.yaml", {
            "sensor": VOLTAGE, "warn_when": "both", "high": 253, "low": 207, "ignore_below": 50,
            "notify_action": "notify.phone", **inputs})
        return notify
    return _load


async def volts(hass, *values) -> None:
    await put(hass, VOLTAGE, *values, unit_of_measurement="V", friendly_name="Mains voltage")


async def test_too_high_then_normal(hass, voltage, later):
    notify = await voltage()
    await volts(hass, "255")
    await later(minutes=4)
    assert not notify
    await later(minutes=2)
    assert titles(notify) == ["⚠️ Mains voltage too high: 255 V"]
    assert notify[0].data["message"] == "Above 253 V for 5 min."
    await later(minutes=10)
    await volts(hass, "240")
    await later(minutes=1)
    assert len(notify) == 1
    await later(minutes=2)
    assert titles(notify)[1:] == ["✅ Mains voltage normal again"]
    assert "240 V now. It was too high for about 1" in notify[1].data["message"]


async def test_at_once_and_critical(hass, voltage, later):
    notify = await voltage(wait={"minutes": 0}, critical=True, advice="Unplug the TV.")
    await volts(hass, "190")
    assert titles(notify) == ["🚨 Mains voltage too low: 190 V"]
    assert notify[0].data["message"] == "Below 207 V. Unplug the TV."
    assert notify[0].data["data"]["push"]["sound"]["critical"] == 1


async def test_hovering_around_the_limit_is_one_alert(hass, voltage, later):
    notify = await voltage(wait={"minutes": 0}, margin=3)
    for _ in range(20):
        await volts(hass, "254")
        await later(minutes=3)
        await volts(hass, "251")
        await later(minutes=3)
    assert len(notify) == 1, "251 is not 3 V inside the limit"
    await volts(hass, "249")
    await later(minutes=3)
    assert titles(notify)[-1] == "✅ Mains voltage normal again"


async def test_offline_or_impossible_is_no_alarm_and_does_not_end_one(hass, voltage, later):
    notify = await voltage(wait={"minutes": 0})
    await volts(hass, "0", "unavailable", "unknown", "0")
    await later(minutes=10)
    assert not notify
    await volts(hass, "256", "unavailable")
    await later(minutes=10)
    await volts(hass, "0")
    await later(minutes=10)
    await volts(hass, "257")
    await later(minutes=10)
    assert len(notify) == 1
    await volts(hass, "230")
    await later(minutes=3)
    assert len(notify) == 2


@pytest.mark.parametrize(("warn_when", "value", "alerts"), [
    ("too_high", "190", 0), ("too_high", "260", 1), ("too_low", "190", 1), ("too_low", "260", 0)])
async def test_only_the_side_you_chose(hass, voltage, later, warn_when, value, alerts):
    notify = await voltage(warn_when=warn_when)
    await volts(hass, value)
    await later(minutes=6)
    assert len(notify) == alerts


async def test_already_too_high_before_a_restart(hass, voltage, later):
    hass.set_state(CoreState.not_running)
    notify = await voltage("256")
    await start(hass)
    await later(minutes=5, seconds=1)
    assert titles(notify) == ["⚠️ Mains voltage too high: 256 V"]


async def test_normal_after_a_restart_takes_an_old_alert_away(hass, voltage, later):
    hass.set_state(CoreState.not_running)
    notify = await voltage()
    await start(hass)
    await later(minutes=5, seconds=1)
    assert titles(notify) == ["clear_notification"]
