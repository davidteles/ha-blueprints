"""Alarm intruder response: lights flash then stay on, voice, camera clips, lights back on disarm."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.core import HomeAssistant

from .conftest import settle

BP = "safety/alarm_intruder_response.yaml"
ALARM = "alarm_control_panel.house"
LIGHTS = ["light.hall", "light.living_room"]
SCENE = "scene.alarm_lights_before_test_alarm_intruder_response"


@pytest.fixture
def calls(hass: HomeAssistant):
    services = {}
    for domain, name in [("light", "turn_on"), ("light", "turn_off"), ("scene", "create"), ("scene", "turn_on"),
                         ("scene", "delete"), ("tts", "speak"), ("media_player", "volume_set"),
                         ("camera", "record"), ("notify", "phone")]:
        services[f"{domain}.{name}"] = async_mock_service(hass, domain, name)
    return services


async def setup(hass, load_blueprint, **overrides):
    hass.states.async_set(ALARM, "armed_away", {"friendly_name": "House alarm"})
    for light in LIGHTS:
        hass.states.async_set(light, "off")
    inputs = {"alarm": ALARM, "lights": LIGHTS, "tts": "tts.voice", "speaker": "media_player.tablet",
              "volume": 80, "cameras": ["camera.garage"], "follow_up_message": "Help is on the way.",
              "follow_up_delay": 60, "notify_action": "notify.phone"}
    inputs.update(overrides)
    await load_blueprint(BP, inputs)


async def trigger_alarm(hass, later):
    hass.states.async_set(ALARM, "triggered", {"friendly_name": "House alarm"})
    await settle(hass)
    for _ in range(15):  # 3 flashes of 2.2 s each; one tick per delay step
        await later(seconds=1)


async def test_triggered_flashes_speaks_records_and_notifies(hass, load_blueprint, calls, later):
    await setup(hass, load_blueprint)
    await trigger_alarm(hass, later)

    create = calls["scene.create"]
    assert len(create) == 1
    assert create[0].data["scene_id"] == SCENE.split(".")[1]
    assert create[0].data["snapshot_entities"] == LIGHTS

    assert len(calls["light.turn_off"]) == 3
    on = calls["light.turn_on"]
    assert len(on) == 4 and on[-1].data["brightness_pct"] == 100 and "transition" not in on[-1].data

    assert calls["media_player.volume_set"][0].data["volume_level"] == 0.8
    speak = calls["tts.speak"]
    assert len(speak) == 1
    assert speak[0].data["media_player_entity_id"] == "media_player.tablet"
    assert speak[0].data["message"] == "Warning! The alarm has been triggered. Leave the house now. Cameras are recording."

    rec = calls["camera.record"]
    assert len(rec) == 1
    assert rec[0].data["filename"].startswith("/media/alarm/") and rec[0].data["filename"].endswith("_garage.mp4")
    assert rec[0].data["duration"] == 30

    assert "House alarm went off" in calls["notify.phone"][0].data["message"]


async def test_second_message_after_the_delay(hass, load_blueprint, calls, later):
    await setup(hass, load_blueprint)
    await trigger_alarm(hass, later)
    assert len(calls["tts.speak"]) == 1
    await later(seconds=50)
    assert [c.data["message"] for c in calls["tts.speak"]][-1] == "Help is on the way."


async def test_disarm_puts_the_lights_back_and_deletes_the_snapshot(hass, load_blueprint, calls, later):
    await setup(hass, load_blueprint)
    await trigger_alarm(hass, later)
    hass.states.async_set(SCENE, "unknown")  # what scene.create leaves behind
    hass.states.async_set(ALARM, "disarmed", {"friendly_name": "House alarm"})
    await later(seconds=3)
    assert calls["scene.turn_on"][0].data["entity_id"] == [SCENE]
    assert calls["scene.delete"][0].data["entity_id"] == [SCENE]


async def test_disarm_stops_the_second_message(hass, load_blueprint, calls, later):
    await setup(hass, load_blueprint)
    await trigger_alarm(hass, later)
    hass.states.async_set(SCENE, "unknown")
    hass.states.async_set(ALARM, "disarmed", {"friendly_name": "House alarm"})
    await later(seconds=120)
    assert len(calls["tts.speak"]) == 1


async def test_disarm_without_a_trigger_does_nothing(hass, load_blueprint, calls, later):
    await setup(hass, load_blueprint)
    hass.states.async_set(ALARM, "disarmed", {"friendly_name": "House alarm"})
    await later(seconds=3)
    assert not calls["scene.turn_on"] and not calls["scene.delete"]


async def test_a_second_trigger_keeps_the_first_snapshot(hass, load_blueprint, calls, later):
    await setup(hass, load_blueprint)
    hass.states.async_set(SCENE, "unknown")  # saved by the first trigger
    await trigger_alarm(hass, later)
    assert not calls["scene.create"]


async def test_lights_only_no_voice_no_cameras(hass, load_blueprint, calls, later):
    await setup(hass, load_blueprint, tts=[], speaker=[], cameras=[], notify_action="", flashes=0)
    await trigger_alarm(hass, later)
    assert not calls["tts.speak"] and not calls["camera.record"] and not calls["notify.phone"]
    assert not calls["light.turn_off"]
    assert len(calls["light.turn_on"]) == 1 and calls["light.turn_on"][0].data["brightness_pct"] == 100


async def test_no_recording_words_without_cameras(hass, load_blueprint, calls, later):
    await setup(hass, load_blueprint, cameras=[])
    await trigger_alarm(hass, later)
    assert calls["tts.speak"][0].data["message"] == "Warning! The alarm has been triggered. Leave the house now."
