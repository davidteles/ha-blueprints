"""Close the windows: one reminder that says why, only while a window is open and someone is home."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er

from .conftest import settle

BP = "comfort/close_windows_reminder.yaml"
OUT, IN, BED, KITCHEN = "sensor.outdoor", "sensor.indoor", "binary_sensor.bedroom_window", "binary_sensor.kitchen_window"
RAIN, SOON, HOUT, HIN = "sensor.rain_gauge", "binary_sensor.rain_soon", "sensor.outdoor_humidity", "sensor.indoor_humidity"


def window(hass, entity_id, state, name):
    hass.states.async_set(entity_id, state, {"device_class": "window", "friendly_name": name})


def temps(hass, outdoor, indoor):
    hass.states.async_set(OUT, str(outdoor), {"device_class": "temperature"})
    hass.states.async_set(IN, str(indoor), {"device_class": "temperature"})


@pytest.fixture
async def house(hass: HomeAssistant, load_blueprint, notify):
    hass.states.async_set("zone.home", "1")
    temps(hass, 15, 21)                         # mild: no reason
    window(hass, BED, "off", "Bedroom Window")
    window(hass, KITCHEN, "off", "Kitchen Window")
    hass.states.async_set(RAIN, "0")
    hass.states.async_set(SOON, "off")
    hass.states.async_set(HOUT, "50", {"device_class": "humidity"})
    hass.states.async_set(HIN, "50", {"device_class": "humidity"})

    async def load(**extra):
        await load_blueprint(BP, {"outdoor": OUT, "indoor": IN, "windows": [BED, KITCHEN], "rain_now": RAIN,
                                  "rain_soon": SOON, "outdoor_humidity": HOUT, "indoor_humidity": HIN,
                                  "notify_action": "notify.phone", **extra})
    return load


def sent(notify):
    return [c.data for c in notify if c.data.get("message") != "clear_notification"]


async def test_nothing_while_every_window_is_closed(hass, house, notify, later):
    await house()
    temps(hass, 30, 25)                         # hot day, but nothing open
    await later(minutes=20)
    assert notify == []


async def test_hotter_outside_after_the_wait_names_the_window(hass, house, notify, later):
    await house()
    temps(hass, 28, 24)
    window(hass, BED, "on", "Bedroom Window")
    await later(minutes=3)
    assert sent(notify) == [], "the temperature reasons wait until the window has been open 5 min"
    await later(minutes=5)
    [msg] = sent(notify)
    assert msg["title"] == "🪟 Close the window"
    assert msg["message"] == "It is warmer outside (28.0 °C) than inside (24.0 °C). Open: Bedroom Window."
    assert msg["data"] == {"tag": "close-windows"}


async def test_rain_comes_first_and_at_once(hass, house, notify, later):
    await house()
    temps(hass, 28, 24)
    window(hass, BED, "on", "Bedroom Window")
    window(hass, KITCHEN, "on", "Kitchen Window")
    await settle(hass)
    hass.states.async_set(RAIN, "0.4")
    await settle(hass)
    [msg] = sent(notify)
    assert msg["title"] == "🪟 Close the windows"
    assert msg["message"] == "It is raining. Open: Bedroom Window and Kitchen Window."


async def test_rain_soon_sensor(hass, house, notify, later):
    await house()
    window(hass, BED, "on", "Bedroom Window")
    hass.states.async_set(SOON, "on")
    await later(minutes=5)
    assert sent(notify)[0]["message"].startswith("Rain is on the way.")


async def test_cold_outside_says_a_short_airing_is_enough(hass, house, notify, later):
    await house()
    temps(hass, 4, 20)
    window(hass, BED, "on", "Bedroom Window")
    await later(minutes=6)
    assert sent(notify)[0]["message"] == "It is cold outside (4.0 °C), a 5–10 minute airing is enough. Open: Bedroom Window."


async def test_house_cooling_down(hass, house, notify, later):
    await house()
    temps(hass, 14, 18.5)
    window(hass, BED, "on", "Bedroom Window")
    await later(minutes=6)
    assert sent(notify)[0]["message"].startswith("The house is cooling down (18.5 °C inside, 14.0 °C outside)")


async def test_damp_air_only_after_the_longer_wait(hass, house, notify, later):
    await house()
    temps(hass, 14, 21)                          # no temperature reason
    hass.states.async_set(HOUT, "98", {"device_class": "humidity"})
    hass.states.async_set(HIN, "57", {"device_class": "humidity"})
    window(hass, BED, "on", "Bedroom Window")
    await later(minutes=20)
    assert sent(notify) == []
    await later(minutes=15)
    [msg] = sent(notify)
    assert msg["message"].startswith("Damp air is coming in (11.8 g/m³ outside, 10.4 inside)")


async def test_mild_dry_weather_never_reminds(hass, house, notify, later):
    await house()
    window(hass, BED, "on", "Bedroom Window")
    for _ in range(8):
        await later(minutes=10)
    assert sent(notify) == []


async def test_not_again_until_the_quiet_time_is_over(hass, house, notify, later):
    await house()
    temps(hass, 4, 20)
    window(hass, BED, "on", "Bedroom Window")
    await later(minutes=6)
    assert len(sent(notify)) == 1
    for _ in range(5):
        await later(minutes=30)
    assert len(sent(notify)) == 1, "no repeat within 3 h"
    await later(minutes=40)
    assert len(sent(notify)) == 2


async def test_closing_every_window_takes_the_reminder_away(hass, house, notify, later):
    await house(clear_when_closed=True)
    temps(hass, 4, 20)
    window(hass, BED, "on", "Bedroom Window")
    await later(minutes=6)
    window(hass, BED, "off", "Bedroom Window")
    await settle(hass)
    assert notify[-1].data == {"message": "clear_notification", "data": {"tag": "close-windows"}}


async def test_clearing_is_off_by_default(hass, house, notify, later):
    await house()
    window(hass, BED, "on", "Bedroom Window")
    await settle(hass)
    window(hass, BED, "off", "Bedroom Window")
    await settle(hass)
    assert notify == []


async def test_nobody_home(hass, house, notify, later):
    await house()
    hass.states.async_set("zone.home", "0")
    temps(hass, 4, 20)
    window(hass, BED, "on", "Bedroom Window")
    await later(minutes=10)
    assert sent(notify) == []


async def test_default_watches_window_sensors_with_a_room_only(hass, load_blueprint, notify, later):
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    room = ar.async_get(hass).async_create("Bedroom")
    reg = er.async_get(hass)
    for object_id in ("bedroom_window", "thermostat_window", "car_window"):
        reg.async_get_or_create("binary_sensor", "test", object_id, suggested_object_id=object_id, config_entry=entry)
    reg.async_update_entity("binary_sensor.bedroom_window", area_id=room.id)
    reg.async_update_entity("binary_sensor.thermostat_window", area_id=room.id)
    hass.states.async_set("zone.home", "1")
    temps(hass, 4, 20)
    window(hass, "binary_sensor.car_window", "on", "Car Window")          # no room: not a house window
    window(hass, "binary_sensor.thermostat_window", "on", "Hall Guess")  # excluded
    window(hass, "binary_sensor.bedroom_window", "off", "Bedroom Window")
    await load_blueprint(BP, {"outdoor": OUT, "indoor": IN, "exclude": ["binary_sensor.thermostat_window"],
                              "notify_action": "notify.phone"})
    await later(minutes=10)
    assert sent(notify) == [], "only the car and the excluded guess are open"
    window(hass, "binary_sensor.bedroom_window", "on", "Bedroom Window")
    await later(minutes=10)
    assert sent(notify)[0]["message"].endswith("Open: Bedroom Window.")


async def test_without_any_window_sensor_it_still_reminds(hass, load_blueprint, notify, later):
    hass.states.async_set("zone.home", "1")
    temps(hass, 28, 24)
    await load_blueprint(BP, {"outdoor": OUT, "indoor": IN, "notify_action": "notify.phone"})
    await later(minutes=6)
    [msg] = sent(notify)
    assert msg["message"] == "It is warmer outside (28.0 °C) than inside (24.0 °C)."


# --- Taking the reminder away -------------------------------------------------------

def cleared(notify):
    return [c for c in notify if c.data.get("message") == "clear_notification"]


async def test_taking_the_reminder_away_does_not_delay_the_next_one(hass, house, notify, later):
    """The quiet time counts from the last reminder, not from closing the window."""
    await house(clear_when_closed=True)
    temps(hass, 4, 20)
    window(hass, BED, "on", "Bedroom Window")
    await later(minutes=6)
    assert len(sent(notify)) == 1
    await later(hours=2, minutes=50)
    window(hass, BED, "off", "Bedroom Window")
    await settle(hass)
    assert len(cleared(notify)) == 1
    await later(minutes=15)
    window(hass, BED, "on", "Bedroom Window")
    for _ in range(3):
        await later(minutes=5)
    assert len(sent(notify)) == 2


async def test_closing_windows_without_a_reminder_sends_nothing(hass, house, notify, later):
    await house(clear_when_closed=True)
    window(hass, BED, "on", "Bedroom Window")
    await later(minutes=3)
    window(hass, BED, "off", "Bedroom Window")
    await settle(hass)
    assert notify == []


async def test_a_window_that_goes_offline_is_not_closed(hass, house, notify, later):
    await house(clear_when_closed=True)
    temps(hass, 4, 20)
    window(hass, BED, "on", "Bedroom Window")
    await later(minutes=6)
    window(hass, BED, "unavailable", "Bedroom Window")
    await settle(hass)
    assert not cleared(notify)
    window(hass, BED, "off", "Bedroom Window")
    await settle(hass)
    assert len(cleared(notify)) == 1


async def test_a_balcony_door_picked_by_hand(hass, load_blueprint, notify, later):
    door = "binary_sensor.balcony_door"
    hass.states.async_set("zone.home", "1")
    temps(hass, 4, 20)
    hass.states.async_set(door, "off", {"device_class": "door", "friendly_name": "Balcony Door"})
    await load_blueprint(BP, {"outdoor": OUT, "indoor": IN, "windows": [door], "clear_when_closed": True,
                              "notify_action": "notify.phone"})
    hass.states.async_set(door, "on", {"device_class": "door", "friendly_name": "Balcony Door"})
    await later(minutes=10)
    assert sent(notify)[0]["message"].endswith("Open: Balcony Door.")
    hass.states.async_set(door, "off", {"device_class": "door", "friendly_name": "Balcony Door"})
    await settle(hass)
    assert len(cleared(notify)) == 1
