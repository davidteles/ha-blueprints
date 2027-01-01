"""Alarm photo, and a second alarm that follows the main one. Stand-in alarms only."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.core import CoreState, SupportsResponse
from homeassistant.exceptions import HomeAssistantError

from .conftest import settle

MAIN, SECOND, HOME = "alarm_control_panel.house", "alarm_control_panel.garage_camera", "zone.home"


def titles(notify) -> list[str]:
    return [c.data.get("title") or c.data["message"] for c in notify]


async def put(hass, entity_id, *states) -> None:
    for state in states:
        hass.states.async_set(entity_id, state)
        await settle(hass)


# --- Photo -------------------------------------------------------------------------------------

@pytest.fixture
async def photos(hass, load_blueprint, notify):
    taken = async_mock_service(hass, "camera", "snapshot")

    async def _load(cameras=(("camera.garage", "idle"), ("camera.entrance", "recording")), **inputs):
        hass.states.async_set(MAIN, "armed_away")
        for entity_id, state in cameras:
            hass.states.async_set(entity_id, state)
        await load_blueprint("safety/alarm_photo.yaml", {
            "alarm": MAIN, "cameras": [c[0] for c in cameras], "notify_action": "notify.phone", **inputs})
        return taken
    return _load


async def test_photo_from_each_camera_in_your_order(hass, photos, notify):
    taken = await photos()
    await put(hass, MAIN, "pending")
    assert not taken
    await put(hass, MAIN, "triggered")
    assert [c.data["entity_id"] for c in taken] == [["camera.garage"], ["camera.entrance"]]
    assert titles(notify) == ["📷 Alarm: garage", "📷 Alarm: entrance"]
    for shot, message in zip(taken, notify, strict=True):
        filename = getattr(shot.data["filename"], "template", shot.data["filename"])
        assert filename.startswith("/media/alarm_photos/") and filename.endswith(".jpg")
        assert message.data["data"]["image"] == filename.replace("/media/", "/media/local/")


async def test_offline_camera_is_skipped(hass, photos, notify):
    taken = await photos((("camera.garage", "unavailable"), ("camera.entrance", "idle")))
    await put(hass, MAIN, "triggered")
    assert len(taken) == 1 and titles(notify) == ["📷 Alarm: entrance"]


async def test_no_camera_online_is_told(hass, photos, notify):
    taken = await photos((("camera.garage", "unavailable"),))
    await put(hass, MAIN, "triggered")
    assert not taken and titles(notify) == ["📷 Alarm, but no photo"]


async def test_problems_do_not_stop_the_other_photo(hass, photos, notify):
    async def _fails(call):
        raise HomeAssistantError("asleep")

    await photos(before=[{"action": "button.press", "target": {"entity_id": "button.wake"}}])
    hass.services.async_register("button", "press", _fails)
    shots = []

    async def _first_fails(call):
        shots.append(call.data["entity_id"])
        if len(shots) == 1:
            raise HomeAssistantError("no image")

    hass.services.async_register("camera", "snapshot", _first_fails)
    await put(hass, MAIN, "triggered")
    assert len(shots) == 2 and len(notify) == 2


@pytest.fixture
def ai(hass):
    """A stand-in AI: gives the answers in `says`, in turn (an exception is raised)."""
    asked, says = [], []

    async def _answer(call):
        asked.append(call.data)
        said = says.pop(0)
        if isinstance(said, Exception):
            raise said
        return {"conversation_id": "1", "data": said}

    hass.services.async_register("ai_task", "generate_data", _answer, supports_response=SupportsResponse.ONLY)
    return asked, says


async def test_without_an_ai_nothing_is_described(hass, photos, notify, ai):
    await photos()
    await put(hass, MAIN, "triggered")
    assert len(notify) == 2 and not ai[0]


async def test_the_ai_describes_after_every_photo_is_out(hass, photos, notify, ai):
    asked, says = ai
    says += ["Two people by the workbench.", "Nobody visible in this photo"]
    taken = await photos(describe_with="ai_task.home", always_there="a grey roof box")
    await put(hass, MAIN, "triggered")
    assert titles(notify) == ["📷 Alarm: garage", "📷 Alarm: entrance"] * 2
    for shot, first, described, question, words in zip(taken, notify[:2], notify[2:], asked, ("Two people", "Nobody"), strict=True):
        filename = getattr(shot.data["filename"], "template", shot.data["filename"])
        assert question["entity_id"] == "ai_task.home" and "a grey roof box" in question["instructions"]
        assert question["attachments"][0]["media_content_id"] == filename.replace("/media/", "media-source://media_source/local/")
        assert described.data["message"].startswith(words) and "can be wrong" in described.data["message"]
        assert described.data["data"]["image"] == first.data["data"]["image"] and described.data["data"]["tag"] == first.data["data"]["tag"]


async def test_an_ai_that_fails_or_says_nothing_changes_nothing(hass, photos, notify, ai):
    asked, says = ai
    says += [HomeAssistantError("no credit"), ""]
    await photos(describe_with="ai_task.home")
    await put(hass, MAIN, "triggered")
    assert len(asked) == 2 and len(notify) == 2
    says += [None, {"odd": "answer"}]
    await put(hass, MAIN, "disarmed", "triggered")
    assert len(asked) == 4 and all(len(n.data["message"]) < 400 for n in notify)


async def test_a_late_description_is_not_sent(hass, photos, notify, ai, freezer):
    async def _slow(call):
        freezer.tick(200)
        return {"conversation_id": "1", "data": "Somebody was here."}
    await photos((("camera.garage", "idle"),), describe_with="ai_task.home")
    hass.services.async_register("ai_task", "generate_data", _slow, supports_response=SupportsResponse.ONLY)
    await put(hass, MAIN, "triggered")
    assert len(notify) == 1


# --- Second alarm follows the main alarm ----------------------------------------------------------

@pytest.fixture
async def follow(hass, load_blueprint, notify):
    """Stand-in alarms. `hass.data["obeys"]` False: the second alarm ignores its commands."""
    calls: list[str] = []
    hass.data["obeys"] = True

    def _make(name, state):
        async def _service(call):
            assert call.data["entity_id"] == [SECOND], "it may never touch the main alarm"
            calls.append(name)
            if hass.data["obeys"] and not hass.states.is_state(SECOND, "unavailable"):
                hass.states.async_set(SECOND, state)
        return _service

    for name, state in (("alarm_disarm", "disarmed"), ("alarm_arm_away", "armed_away"),
                        ("alarm_arm_home", "armed_home"), ("alarm_arm_night", "armed_night")):
        hass.services.async_register("alarm_control_panel", name, _make(name, state))

    async def _load(main="disarmed", second="disarmed", people="2", **inputs):
        hass.states.async_set(MAIN, main)
        hass.states.async_set(SECOND, second)
        hass.states.async_set(HOME, people)
        await load_blueprint("safety/alarm_follows_alarm.yaml", {
            "main": MAIN, "second": SECOND, "notify_action": "notify.phone", **inputs})
        return calls
    return _load


async def test_night_and_off_by_hand(hass, follow, notify):
    calls = await follow()
    await put(hass, MAIN, "arming")
    assert not calls
    await put(hass, MAIN, "armed_night")
    await put(hass, MAIN, "disarmed")
    assert calls == ["alarm_arm_away", "alarm_disarm"] and not notify


@pytest.mark.parametrize(("at_home", "expected"), [("alarm_arm_home", ["alarm_arm_home"]), ("off", [])])
async def test_what_it_does_at_home_is_your_choice(hass, follow, at_home, expected):
    calls = await follow(at_home=at_home)
    await put(hass, MAIN, "armed_home")
    assert calls == expected


async def test_away_waits_until_you_have_left(hass, follow, later):
    calls = await follow()
    await put(hass, MAIN, "arming", "armed_away")
    await later(minutes=2)
    assert not calls, "you may be walking past the camera"
    await put(hass, HOME, "0")
    assert calls == ["alarm_arm_away"]


async def test_away_with_a_phone_left_at_home(hass, follow, later):
    calls = await follow()
    await put(hass, MAIN, "armed_away")
    await later(minutes=9)
    assert not calls
    await later(minutes=1, seconds=1)
    assert calls == ["alarm_arm_away"]


async def test_not_while_someone_is_near_it(hass, follow, later):
    hass.states.async_set("cover.garage", "open")
    calls = await follow(people="0", hold=["cover.garage"])
    await put(hass, MAIN, "armed_away")
    await later(minutes=5)
    assert not calls
    await put(hass, "cover.garage", "closing", "closed")
    assert calls == ["alarm_arm_away"]


async def test_disarmed_while_still_waiting(hass, follow, later):
    calls = await follow()
    await put(hass, MAIN, "armed_away")
    await later(minutes=3)
    await put(hass, MAIN, "disarmed")
    await later(minutes=30)
    assert not calls


async def test_does_not_follow_tries_three_times_and_tells(hass, follow, later, notify):
    calls = await follow(main="armed_night", second="armed_away")
    hass.data["obeys"] = False
    await put(hass, MAIN, "disarmed")
    for _ in range(4):
        await later(seconds=61)
    assert calls == ["alarm_disarm"] * 3
    assert titles(notify) == ["⚠️ garage camera is still on"]
    await put(hass, MAIN, "armed_night")
    assert len(calls) == 3, "it is on already"
    await put(hass, SECOND, "disarmed")
    await put(hass, MAIN, "armed_home")
    for _ in range(4):
        await later(seconds=61)
    assert calls[3:] == ["alarm_arm_away"] * 3
    assert titles(notify)[1:] == ["⚠️ garage camera is not on"]


@pytest.mark.parametrize(("people", "before", "expected"), [
    ("0", "arming", []),  # arming failed in an empty house: an alarm that is on stays on
    ("1", "arming", ["alarm_disarm"]),  # someone changed their mind
    ("0", "armed_away", ["alarm_disarm"]),  # disarmed from the app, for a neighbor
    ("0", "unavailable", []),
    ("1", "unavailable", ["alarm_disarm"]),
])
async def test_when_it_may_switch_off(hass, follow, people, before, expected):
    calls = await follow(main=before, second="armed_away", people=people)
    await put(hass, MAIN, "disarmed")
    assert calls == expected


async def test_second_alarm_was_offline(hass, follow, later):
    calls = await follow(second="unavailable")
    await put(hass, MAIN, "armed_night")
    for _ in range(4):
        await later(seconds=61)
    calls.clear()
    await put(hass, SECOND, "disarmed")
    assert calls == ["alarm_arm_away"], "it follows as soon as it is back"


@pytest.mark.parametrize(("main", "second", "people", "expected"), [
    ("armed_night", "disarmed", "2", ["alarm_arm_away"]),
    ("disarmed", "armed_away", "2", ["alarm_disarm"]),
    ("disarmed", "armed_away", "0", []),
    ("unavailable", "armed_away", "2", []),
])
async def test_after_a_restart(hass, follow, later, main, second, people, expected):
    hass.set_state(CoreState.not_running)
    calls = await follow(main, second, people)
    await hass.async_start()
    await later(minutes=1)
    assert not calls
    await later(minutes=1, seconds=1)
    assert calls == expected
