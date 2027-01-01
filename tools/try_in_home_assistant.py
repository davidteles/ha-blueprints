#!/usr/bin/env python3
"""Try the blueprints in a real Home Assistant, on your own computer. Takes about a minute.

    python3 tools/try_in_home_assistant.py                 the newest Home Assistant
    python3 tools/try_in_home_assistant.py --ha 2026.11.2  another version
    python3 tools/try_in_home_assistant.py --links         also import every blueprint from its README link
    python3 tools/try_in_home_assistant.py --evening       also how the away simulation ends the evening (18 minutes)

It starts a throw-away Home Assistant that only this computer can reach. Its devices are stand-ins:
helpers and template entities. It saves every blueprint of this folder there, makes automations from the
ones under "The tries", changes what the devices say and checks what Home Assistant does. It never
touches your own Home Assistant.

It needs uv (https://docs.astral.sh/uv/), on macOS or Linux. The first run downloads Home Assistant.

A new blueprint: add its devices to `stand_in_home()` and a function under "The tries".
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from hashlib import md5
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BLUEPRINTS = sorted((REPO / "blueprints").rglob("*.yaml"))
CACHE = Path.home() / ".cache" / "try-in-home-assistant"

# The stand-in home is wherever it is 8 in the evening now, so lights and evenings can be tried at any time.
OFFSET = (20 - datetime.now(timezone.utc).hour + 12) % 24 - 12
ZONE = timezone(timedelta(hours=OFFSET))


# --- Home Assistant, installed once per version ---------------------------------------------------

# What the parts used here need, besides Home Assistant itself (read from its own manifests).
REQUIREMENTS = """
import json, pathlib, homeassistant
components = pathlib.Path(homeassistant.__file__).parent / "components"
seen, needs = set(), set()
def add(name):
    if name in seen or not (components / name / "manifest.json").exists(): return
    seen.add(name)
    manifest = json.loads((components / name / "manifest.json").read_text())
    needs.update(manifest.get("requirements", []))
    for other in manifest.get("dependencies", []) + manifest.get("after_dependencies", []): add(other)
for name in "frontend recorder logbook history sun demo template generic_thermostat manual automation script scene".split(): add(name)
print(" ".join(sorted(needs)))
"""

# The Home Assistant container has a /media folder; a computer usually doesn't. Only for the trial's own process.
MEDIA_FOLDER = '''
import builtins, os
_media = os.environ.get("TRIAL_MEDIA")
if _media:
    def _own(path):
        text = os.fspath(path) if isinstance(path, (str, os.PathLike)) else path
        return _media + text[6:] if isinstance(text, str) and (text == "/media" or text.startswith("/media/")) else path
    _open, _makedirs, _isdir = builtins.open, os.makedirs, os.path.isdir
    builtins.open = lambda file, *a, **k: _open(_own(file), *a, **k)
    os.makedirs = lambda name, *a, **k: _makedirs(_own(name), *a, **k)
    os.path.isdir = lambda s: _isdir(_own(s))
'''


def python_with_home_assistant(version: str) -> Path:
    uv = shutil.which("uv") or sys.exit("This needs uv: https://docs.astral.sh/uv/")
    if version == "latest":
        try:
            with urllib.request.urlopen("https://pypi.org/pypi/homeassistant/json", timeout=20) as page:
                version = json.load(page)["info"]["version"]
        except OSError:
            installed = sorted(CACHE.glob("*/ready"), key=lambda ready: ready.stat().st_mtime)
            version = installed[-1].parent.name if installed else sys.exit("No internet, and no Home Assistant installed yet.")
    env = CACHE / version
    python = env / "bin" / "python"
    if not (env / "ready").exists():
        print(f"Installing Home Assistant {version} (only once)…", flush=True)
        install = [uv, "pip", "install", "--quiet", "--compile-bytecode", "--python", python]
        subprocess.run([uv, "venv", "--quiet", "--clear", "--python", "3.14", env], check=True)
        subprocess.run([*install, f"homeassistant=={version}"], check=True)
        needs = subprocess.run([python, "-c", REQUIREMENTS], check=True, capture_output=True, text=True).stdout.split()
        subprocess.run([*install, *needs], check=True)
        next(env.glob("lib/python*/site-packages")).joinpath("sitecustomize.py").write_text(MEDIA_FOLDER)
        (env / "ready").touch()
    return python


# --- The stand-in home ----------------------------------------------------------------------------

def stand_in_home(port: int) -> dict:
    """The configuration. What a device says is in a helper: input_boolean.v_<device> and input_number.v_<device>."""
    toggles, numbers, template = {}, {}, {kind: [] for kind in ("binary_sensor", "sensor", "light", "switch", "alarm_control_panel")}

    def add(kind: str, name: str, **settings) -> None:
        template[kind].append({"name": name.replace("_", " ").capitalize(), "unique_id": name, "default_entity_id": f"{kind}.{name}", **settings})

    def switch(name: str, on: bool) -> list:
        return [{"action": f"input_boolean.turn_{'on' if on else 'off'}", "target": {"entity_id": f"input_boolean.v_{name}"}}]

    is_on = "{{ is_state('input_boolean.v_%s', 'on') }}"
    online = "{{ is_state('input_boolean.v_%s_offline', 'off') }}"
    for name in ("hall", "landing", "storage", "ceiling", "strip", "shelf", "cellar", "attic", "living", "kitchen", "lounge", "bedroom"):
        toggles[f"v_{name}"] = {}
        numbers[f"v_{name}"] = {"min": 0, "max": 255}
        add("light", name, state=is_on % name, level="{{ states('input_number.v_%s') | int(255) }}" % name,
            turn_on=switch(name, True), turn_off=switch(name, False),
            set_level=[{"action": "input_number.set_value", "target": {"entity_id": f"input_number.v_{name}"}, "data": {"value": "{{ brightness }}"}}, *switch(name, True)])
    for name, kind in (("hall_presence", "occupancy"), ("landing_presence", "occupancy"), ("storage_door", "door"), ("garage_window", "window")):
        toggles[f"v_{name}"] = {}
        add("binary_sensor", name, state=is_on % name, device_class=kind)
    for name, kind, unit, value in (
            ("hall_lux", "illuminance", "lx", 5), ("garage_humidity", "humidity", "%", 45), ("room_temperature", "temperature", "°C", 19),
            ("phone_a_distance", "distance", "km", 5), ("phone_b_distance", "distance", "mi", 3), ("freezer_power", "power", "W", 80),
            ("mains_voltage", "voltage", "V", 230), ("remote_battery", "battery", "%", 12), ("door_battery", "battery", "%", 80),
            ("leak_battery", "battery", "%", 60), ("shed_a", "temperature", "°C", 9), ("shed_b", "humidity", "%", 70), ("house_a", "temperature", "°C", 20)):
        numbers[f"v_{name}"] = {"min": -1000, "max": 100000, "step": 0.1, "initial": value}
        toggles[f"v_{name}_offline"] = {}
        add("sensor", name, state="{{ states('input_number.v_%s') }}" % name, availability=online % name, device_class=kind, unit_of_measurement=unit)
    for name in ("freezer_plug", "garage_dehumidifier", "christmas_lights"):
        toggles |= {f"v_{name}": {}, f"v_{name}_offline": {}}
        add("switch", name, state=is_on % name, availability=online % name, turn_on=switch(name, True), turn_off=switch(name, False))
    # An alarm that never does what it is asked.
    add("alarm_control_panel", "deaf_alarm", state="{{ 'disarmed' }}", code_arm_required=False, arm_away=[{"event": "deaf_alarm_asked"}], disarm=[])

    def alarm(name: str, **times) -> dict:
        return {"platform": "manual", "name": name, "unique_id": name, "code_arm_required": False, "delay_time": 0, "arming_time": 0, "trigger_time": 30, **times}

    for name in ("cheap_hours", "heating_memory", "party", "away", "v_heater", "christmas"):
        toggles[name] = {}
    return {
        "homeassistant": {"name": "Trial", "latitude": 0, "longitude": OFFSET * 15, "elevation": 0, "unit_system": "metric",
                          "currency": "EUR", "country": "NL", "time_zone": f"Etc/GMT{-OFFSET:+d}", "allowlist_external_dirs": ["/media"]},
        "http": {"server_host": "127.0.0.1", "server_port": port},
        "frontend": {}, "config": {}, "api": {}, "recorder": {"commit_interval": 1}, "logbook": {}, "history": {}, "sun": {}, "demo": {},
        "logger": {"default": "warning"},
        "input_boolean": toggles, "input_number": numbers, "input_text": {"hall_memory": {"max": 255}, "landing_memory": {"max": 255}},
        "template": [{kind: entities} for kind, entities in template.items()],
        "climate": [{"platform": "generic_thermostat", "name": "Heating", "unique_id": "heating", "heater": "input_boolean.v_heater",
                     "target_sensor": "sensor.room_temperature", "away_temp": 15, "home_temp": 20}],
        "alarm_control_panel": [alarm("House alarm", arming_time=2), alarm("Garage alarm"), alarm("Photo alarm"), alarm("Other alarm")],
        "scene": [{"name": "Movie", "id": "movie", "entities": {"light.ceiling": "on", "light.strip": "off"}}],
        "script": {"phone": {"mode": "queued", "max": 100, "sequence": [{"event": "phone", "event_data": {
            "title": "{{ title | default('') }}", "message": "{{ message | default('') }}", "data": "{{ data | default({}) }}"}}]}},
        "automation": [],
    }


class Home:
    """A running throw-away Home Assistant and what the tries can do with it."""

    def __init__(self, session, folder: Path) -> None:
        self.session, self.folder = session, folder
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]
        self.url, self.client = f"http://127.0.0.1:{self.port}", f"http://127.0.0.1:{self.port}/"
        self.messages: list[dict] = []
        self.asked = 0
        self.process = self.refresh_token = None
        (folder / "media").mkdir(parents=True)
        config = stand_in_home(self.port)
        del config["automation"]
        # JSON is valid YAML, except for the tag that includes the automations made over the API.
        lines = [f"{json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}" for key, value in config.items()]
        (folder / "configuration.yaml").write_text("\n".join([*lines, "automation: !include automations.yaml", ""]))
        (folder / "automations.yaml").write_text("[]\n")

    async def start(self) -> None:
        with (self.folder / "output.txt").open("a") as output:
            self.process = subprocess.Popen([sys.executable, "-m", "homeassistant", "-c", self.folder], stdout=output, stderr=output,
                                            env={**os.environ, "TRIAL_MEDIA": str(self.folder / "media")})
        for _ in range(480):
            try:
                async with self.session.get(f"{self.url}/api/onboarding") as answer:
                    if answer.status == 200:
                        break
            except OSError:
                pass
            if self.process.poll() is not None:
                break
            await asyncio.sleep(0.25)
        else:
            raise RuntimeError("Home Assistant did not start")
        if self.process.poll() is not None:
            raise RuntimeError("Home Assistant stopped while starting")
        login = {"client_id": self.client}
        if not self.refresh_token:
            user = {**login, "name": "Trial", "username": "trial", "password": secrets.token_urlsafe(18), "language": "en"}
            async with self.session.post(f"{self.url}/api/onboarding/users", json=user) as answer:
                login |= {"grant_type": "authorization_code", "code": (await answer.json())["auth_code"]}
        else:
            login |= {"grant_type": "refresh_token", "refresh_token": self.refresh_token}
        async with self.session.post(f"{self.url}/auth/token", data=login) as answer:
            tokens = await answer.json()
        self.refresh_token = tokens.get("refresh_token", self.refresh_token)
        self.headers = {"Authorization": f"Bearer {tokens['access_token']}"}
        self.socket, self.number, self.answers = await self.session.ws_connect(f"{self.url}/api/websocket", max_msg_size=0), 0, {}
        await self.socket.receive_json()
        await self.socket.send_json({"type": "auth", "access_token": tokens["access_token"]})
        assert (await self.socket.receive_json())["type"] == "auth_ok"
        self.reader = asyncio.create_task(self._read())
        for event in ("phone", "deaf_alarm_asked"):
            await self.ask("subscribe_events", event_type=event)
        try:  # since 2026.12, new web settings go back after five minutes unless someone confirms them
            await self.ask("http/config/promote")
        except RuntimeError:
            pass
        # It answers before everything is loaded: wait, or the first steps would come too early.
        while (await self.ask("get_config"))["state"] != "RUNNING" or not await self.becomes("sensor.house_a", "20", 0):
            await asyncio.sleep(0.1)

    async def stop(self) -> None:
        await self.socket.close()
        self.process.terminate()
        await asyncio.to_thread(self.process.wait, 60)

    async def _read(self) -> None:
        async for message in self.socket:
            answer = json.loads(message.data)
            if answer["type"] != "event":
                self.answers.pop(answer["id"]).set_result(answer)
            elif answer["event"]["event_type"] == "phone":
                self.messages.append({"at": time.time(), **answer["event"]["data"]})
            else:
                self.asked += 1

    async def ask(self, kind: str, **fields):
        self.number += 1
        answer = self.answers[self.number] = asyncio.get_running_loop().create_future()
        await self.socket.send_json({"id": self.number, "type": kind, **fields})
        result = await asyncio.wait_for(answer, 60)
        if not result["success"]:
            raise RuntimeError(f"{kind}: {result['error'].get('message')}")
        return result["result"]

    async def do(self, action: str, entity_id: str, **data) -> None:
        domain, service = action.split(".")
        await self.ask("call_service", domain=domain, service=service, service_data=data, target={"entity_id": entity_id})

    async def set(self, **values) -> None:
        """What the devices say from now on: set(garage_humidity=61, garage_window=True)."""
        for name, value in values.items():
            if isinstance(value, bool):
                name = name if name in ("cheap_hours", "heating_memory", "party", "away") else f"v_{name}"
                await self.do(f"input_boolean.turn_{'on' if value else 'off'}", f"input_boolean.{name}")
            else:
                await self.do("input_number.set_value", f"input_number.v_{name}", value=value)

    async def state(self, entity_id: str) -> dict:
        async with self.session.get(f"{self.url}/api/states/{entity_id}", headers=self.headers) as answer:
            if answer.status == 404:
                return {"state": None, "attributes": {}}
            answer.raise_for_status()  # such as 401: the sign-in lasts 30 minutes
            return await answer.json()

    async def becomes(self, entity_id: str, wanted: str, within: float = 6, attribute: str | None = None) -> bool:
        end = time.time() + within
        while True:
            state = await self.state(entity_id)
            if str(state["attributes"].get(attribute) if attribute else state["state"]).startswith(wanted):
                return True
            if time.time() >= end:
                return False
            await asyncio.sleep(0.2)

    async def still(self, entity_id: str, wanted: str, after: float, attribute: str | None = None) -> bool:
        await asyncio.sleep(after)
        return await self.becomes(entity_id, wanted, 0, attribute)

    def heard(self, text: str) -> list[dict]:
        return [message for message in self.messages if text in message["title"] or text in message["message"]]

    async def hears(self, text: str, within: float = 6) -> bool:
        end = time.time() + within
        while not self.heard(text) and time.time() < end:
            await asyncio.sleep(0.2)
        return bool(self.heard(text))

    async def save_blueprints(self) -> list[str]:
        """Every blueprint of this folder. Returns the ones Home Assistant refuses, and why."""
        refused = []
        for file in BLUEPRINTS:
            domain, path = file.relative_to(REPO / "blueprints").as_posix().split("/", 1)
            try:
                await self.ask("blueprint/save", domain=domain, path=f"trial/{path}", yaml=file.read_text(), allow_override=True)
            except RuntimeError as error:
                refused.append(f"{path}: {error}")
        return refused

    async def automation(self, path: str, called: str | None = None, **inputs) -> str:
        """Make an automation from a blueprint, the way the editor does."""
        called = called or Path(path).stem
        config = {"alias": called, "use_blueprint": {"path": f"trial/{path}", "input": inputs}}
        async with self.session.post(f"{self.url}/api/config/automation/config/{called}", headers=self.headers, json=config) as answer:
            if answer.status != 200:
                raise RuntimeError(f"{called}: {(await answer.text())[:300]}")
        if not await self.becomes(f"automation.{called}", "on", 10):
            raise RuntimeError(f"automation.{called} did not load")
        return f"automation.{called}"


# --- The tries: each checks one blueprint and returns [(what should happen, did it)] --------------

PHONE = {"notify_action": "script.phone"}


async def dehumidifier_cheap_hours(home: Home) -> list:
    device = "switch.garage_dehumidifier"
    await home.set(cheap_hours=True)
    await home.automation("comfort/dehumidifier_cheap_hours.yaml", dehumidifier=device, humidity="sensor.garage_humidity",
                          cheap="input_boolean.cheap_hours", cheap_limit=55, any_limit=65, not_while=["binary_sensor.garage_window"])
    await home.set(garage_humidity=61)
    steps = [("cheap hour, 61 %: on", await home.becomes(device, "on"))]
    await home.set(cheap_hours=False)
    steps.append(("the price goes up at 61 %: off", await home.becomes(device, "off")))
    await home.set(garage_humidity=70)
    steps.append(("expensive hour, 70 %: on", await home.becomes(device, "on")))
    await home.set(garage_humidity=62)
    steps.append(("62 %: still on", await home.still(device, "on", after=1.5)))
    await home.set(garage_humidity=60)
    steps.append(("60 %: off", await home.becomes(device, "off")))
    await home.set(garage_humidity=75)
    on = await home.becomes(device, "on")
    await home.set(garage_window=True)
    return [*steps, ("a window is opened: off", on and await home.becomes(device, "off"))]


async def heating_away_when_far(home: Home) -> list:
    heating = "climate.heating"
    await home.do("climate.set_preset_mode", heating, preset_mode="home")
    await home.automation("comfort/heating_away_when_far.yaml", thermostats=[heating], memory="input_boolean.heating_memory",
                          distances=["sensor.phone_a_distance", "sensor.phone_b_distance"], far_km=100, far_minutes=0.1, near_km=50, **PHONE)
    await home.set(phone_a_distance=150, phone_b_distance=80)
    steps = [("both far (150 km and 80 mi), but only just: still Home", await home.still(heating, "home", 2, "preset_mode")),
             ("far for long enough: Away", await home.becomes(heating, "away", 12, "preset_mode")),
             ("and it remembers that", await home.becomes("input_boolean.heating_memory", "on"))]
    await home.set(phone_b_distance=20)
    return [*steps, ("one of them comes near: Home", await home.becomes(heating, "home", 6, "preset_mode")),
            ("and it is done", await home.becomes("input_boolean.heating_memory", "off"))]


async def light_follows_door(home: Home) -> list:
    await home.automation("lights/light_follows_door.yaml", door="binary_sensor.storage_door", light="light.storage", off_delay={"seconds": 3})
    await home.set(storage_door=True)
    steps = [("door open: light on", await home.becomes("light.storage", "on"))]
    await home.set(storage_door=False)
    return [*steps, ("door closed: on until the delay is over", await home.still("light.storage", "on", 1.5)),
            ("then off", await home.becomes("light.storage", "off"))]


async def light_follows_light(home: Home) -> list:
    await home.automation("lights/light_follows_light.yaml", main="light.ceiling", followers=["light.strip", "light.shelf"])
    await home.do("light.turn_on", "light.ceiling")
    steps = [("on together", await home.becomes("light.strip", "on") and await home.becomes("light.shelf", "on"))]
    await home.do("light.turn_off", "light.ceiling")
    steps.append(("off together", await home.becomes("light.strip", "off") and await home.becomes("light.shelf", "off")))
    await home.do("scene.turn_on", "scene.movie")
    return [*steps, ("a scene keeps its own mix", await home.becomes("light.ceiling", "on") and await home.still("light.strip", "off", 2))]


async def light_off_if_forgotten(home: Home) -> list:
    await home.automation("lights/light_off_if_forgotten.yaml", lights=["light.cellar", "light.attic"], max_on={"seconds": 6}, keep_on="input_boolean.party")
    await home.do("light.turn_on", "light.cellar")
    steps = [("on for less than the longest time: stays on", await home.still("light.cellar", "on", 3)),
             ("longer: off", await home.becomes("light.cellar", "off", 8))]
    await home.set(party=True)
    await home.do("light.turn_on", "light.attic")
    steps.append(("the keep-on switch holds it", await home.still("light.attic", "on", 9)))
    await home.set(party=False)
    return [*steps, ("keep-on over: off after the time", await home.becomes("light.attic", "off", 10))]


async def presence_light_hand_wins(home: Home) -> list:
    async def make(room: str) -> None:
        await home.automation("lights/presence_light_hand_wins.yaml", f"presence_light_{room}", presence=[f"binary_sensor.{room}_presence"], lights=[f"light.{room}"],
                              memory=f"input_text.{room}_memory", lux="sensor.hall_lux", brightness=70, off_after=0.1, reset_after=0.1)

    async def by_hand() -> list:
        await make("hall")
        await home.set(hall_presence=True)
        on = await home.becomes("light.hall", "on")
        steps = [("someone comes in, it is dark: on at 70 %", on and await home.becomes("light.hall", "178", 3, "brightness"))]
        await home.do("light.turn_off", "light.hall")
        remembered = await home.becomes("input_text.hall_memory", "off by hand")
        await home.set(hall_presence=False)
        await home.set(hall_presence=True)
        steps.append(("switched off by hand: stays off", remembered and await home.still("light.hall", "off", 3)))
        await home.set(hall_presence=False)
        steps.append(("the room is empty: automatic again", await home.becomes("input_text.hall_memory", "automatic", 75)))
        await home.set(hall_presence=True)
        return [*steps, ("and on again", await home.becomes("light.hall", "on"))]

    async def by_itself() -> list:
        await make("landing")
        await home.set(landing_presence=True)
        on = await home.becomes("light.landing", "on")
        await home.set(landing_presence=False)
        return [("the room stays empty: off", on and await home.still("light.landing", "on", 1) and await home.becomes("light.landing", "off", 75))]

    return sum(await asyncio.gather(by_hand(), by_itself()), [])


async def alarm_follows_alarm(home: Home) -> list:
    main, second = "alarm_control_panel.house_alarm", "alarm_control_panel.garage_alarm"
    await home.automation("safety/alarm_follows_alarm.yaml", main=main, second=second, check_after=5, leave_wait={"seconds": 1}, **PHONE)
    await home.automation("safety/alarm_follows_alarm.yaml", "deaf", main="alarm_control_panel.other_alarm", second="alarm_control_panel.deaf_alarm",
                          check_after=5, leave_wait={"seconds": 1}, **PHONE)
    await home.do("alarm_control_panel.alarm_arm_away", "alarm_control_panel.other_alarm")
    await home.do("alarm_control_panel.alarm_arm_away", main)
    steps = [("the main alarm is still counting down: the second waits", await home.still(second, "disarmed", 1)),
             ("on: the second follows", await home.becomes(second, "armed_away", 10))]
    await home.do("alarm_control_panel.alarm_disarm", main)
    steps.append(("off: the second follows", await home.becomes(second, "disarmed")))
    await home.do("alarm_control_panel.alarm_arm_away", second)
    steps.append(("never the other way round", await home.still(main, "disarmed", 2)))
    return [*steps, ("one that doesn't answer: asked three times, then a message", await home.hears("Deaf alarm is not on", 30) and home.asked == 3)]


async def alarm_photo(home: Home) -> list:
    alarm = "alarm_control_panel.photo_alarm"
    await home.automation("safety/alarm_photo.yaml", alarm=alarm, cameras=["camera.demo_camera"], **PHONE)
    await home.do("alarm_control_panel.alarm_arm_away", alarm)
    await home.do("alarm_control_panel.alarm_trigger", alarm)
    if not await home.hears("📷 Alarm: ", 12):
        return [("a message with a photo", False)]
    photo = home.folder / "media" / home.heard("📷 Alarm: ")[0]["data"]["image"].removeprefix("/media/local/")
    return [("a message with a photo that exists", photo.exists() and photo.stat().st_size > 1000)]


async def freezer_watch(home: Home) -> list:
    await home.set(freezer_plug=True)
    await home.automation("safety/freezer_watch.yaml", plug="switch.freezer_plug", power="sensor.freezer_power", max_rest={"seconds": 6},
                          max_run={"seconds": 15}, offline_for={"seconds": 4}, **PHONE)
    await home.set(freezer_plug=False)
    steps = [("the plug goes off: on again at once, with a message", await home.becomes("switch.freezer_plug", "on") and await home.hears("Freezer was off"))]
    await home.set(freezer_power=2)
    steps.append(("it doesn't cool any more: message", await home.hears("is not running", 15)))
    await home.set(freezer_power=85)
    steps += [("it runs again", await home.hears("is running again")), ("without a break for too long: message", await home.hears("runs without a break", 25))]
    await home.set(freezer_power=1)
    steps.append(("it rests again", await home.hears("rests again")))
    await home.set(freezer_plug_offline=True)
    steps.append(("the plug is offline: message", await home.hears("plug offline", 12)))
    await home.set(freezer_plug_offline=False)
    return [*steps, ("and online again", await home.hears("plug online again"))]


async def room_lost_power(home: Home) -> list:
    await home.automation("safety/room_lost_power.yaml", name="Shed", devices=["sensor.shed_a", "sensor.shed_b"], elsewhere=["sensor.house_a"],
                          wait={"seconds": 5}, **PHONE)
    await home.set(shed_a_offline=True)
    await asyncio.sleep(8)
    steps = [("one device offline: quiet", not home.heard("Shed"))]
    await home.set(shed_b_offline=True)
    alert = await home.hears("Shed has no power", 12)
    steps.append(("both offline, the rest of the house online: critical alert", alert and home.heard("Shed has no power")[0]["data"]["push"]["sound"]["critical"] == 1))
    await home.set(shed_a_offline=False)
    return [*steps, ("the power is back", await home.hears("power is back"))]


async def low_battery_summary(home: Home) -> list:
    await home.set(leak_battery_offline=True)
    at = (datetime.now(ZONE) + timedelta(seconds=8)).strftime("%H:%M:%S")
    await home.automation("system/low_battery_summary.yaml", at=at, **PHONE)
    text = home.heard("Batteries to check")[0]["message"] if await home.hears("Batteries to check", 20) else ""
    return [("one list: the low one, then the offline one, not the good one", "Remote battery 12%, Leak battery: offline" in text and "Door" not in text)]


async def number_out_of_range(home: Home) -> list:
    await home.automation("system/number_out_of_range.yaml", sensor="sensor.mains_voltage", warn_when="both", high=253, low=207, wait={"seconds": 5},
                          margin=2, ignore_below=50, **PHONE)
    await home.set(mains_voltage=260)
    await asyncio.sleep(2)
    await home.set(mains_voltage=230)
    await asyncio.sleep(6)
    steps = [("a short peak: quiet", not home.heard("Mains voltage"))]
    await home.set(mains_voltage=258)
    return [*steps, ("too high for long enough: message", await home.hears("Mains voltage too high", 12))]


EVENING = False


async def away_simulation(home: Home) -> list:
    """The first lights come on when the evening starts. With --evening: also how another evening ends."""
    start = (datetime.now(ZONE) + timedelta(seconds=75)).replace(second=0, microsecond=0)
    evening = (start - timedelta(hours=6)).strftime("%Y-%m-%d")

    def minutes(name: str, key: str, below: int) -> int:
        return int(md5(f"{evening}automation.{name}{key}".encode()).hexdigest()[:8], 16) % below

    async def simulation(called: str, begins: datetime, **lights) -> None:
        # Its random minutes come from the date and its name. Take a name with no extra minutes and a short night light.
        name = next(name for name in (f"{called}_{i}" for i in range(100_000))
                    if not any(minutes(name, key, below) for key, below in (("m1", 6), ("n1", 6), ("e1", 4), ("f1", 21))) and minutes(name, "a1", 56) >= 6)
        await home.automation("presence/away_simulation.yaml", name, not_before=begins.strftime("%H:%M:00"), bedtime=(begins + timedelta(minutes=31)).strftime("%H:%M:00"),
                              spread=1, empty_for={"seconds": 0}, only_while="input_boolean.away", **lights)

    await home.set(away=True)
    await simulation("away_simulation", start, main_lights=["light.living"], other_lights=["light.kitchen"])
    if EVENING:  # this one began half an hour ago, with the lounge light on
        await simulation("away_simulation_end", start - timedelta(minutes=30), main_lights=["light.lounge"], bedtime_lights=["light.bedroom"])
        await home.do("light.turn_on", "light.lounge")
    dark = await home.still("light.living", "off", max((start - datetime.now(ZONE)).total_seconds() - 3, 0)) and await home.becomes("light.kitchen", "off", 0)
    steps = [("before the evening: dark", dark),
             ("the evening starts: the living room and the kitchen light come on", await home.becomes("light.living", "on", 12) and await home.becomes("light.kitchen", "on", 3))]
    if EVENING:
        lit = await home.becomes("light.lounge", "on", 0) and await home.becomes("light.bedroom", "off", 0)
        steps += [("bedtime: the lounge goes dark", lit and await home.becomes("light.lounge", "off", 75)),
                  ("a minute later the bedroom light comes on", await home.still("light.bedroom", "off", 1) and await home.becomes("light.bedroom", "on", 75)),
                  ("and goes off for the night", await home.still("light.bedroom", "on", 14 * 60) and await home.becomes("light.bedroom", "off", 90))]
    return steps


async def seasonal_decorations(home: Home) -> list:
    lights, season = "switch.christmas_lights", "input_boolean.christmas"
    label = (await home.ask("config/label_registry/create", name="Christmas"))["label_id"]
    await home.ask("config/entity_registry/update", entity_id=lights, labels=[label])
    look = await home.automation("system/seasonal_decorations.yaml", label=label, season=season, packed_after={"seconds": 4},
                                 put_away=[{"action": "script.phone", "data": {"message": "Christmas is packed away"}}])

    async def now() -> None:  # instead of waiting for the next full five minutes
        await home.do("automation.trigger", look, skip_condition=False)

    await now()
    steps = [("the lights are online, switched off: the season starts", await home.becomes(season, "on"))]
    await home.set(christmas_lights_offline=True)
    await home.becomes(lights, "unavailable")
    await now()
    steps.append(("just unplugged: still on", await home.still(season, "on", 1)))
    await asyncio.sleep(4)
    await now()
    steps.append(("unplugged for long enough: off, and your action runs", await home.becomes(season, "off") and await home.hears("packed away")))
    await home.set(christmas_lights_offline=False)
    await home.becomes(lights, "off")
    await now()
    return [*steps, ("plugged in again: back on", await home.becomes(season, "on"))]


TRIES = [dehumidifier_cheap_hours, heating_away_when_far, light_follows_door, light_follows_light, light_off_if_forgotten, presence_light_hand_wins,
         alarm_follows_alarm, alarm_photo, freezer_watch, room_lost_power, low_battery_summary, number_out_of_range, away_simulation,
         seasonal_decorations]


async def after_a_restart(home: Home) -> list:
    """Something changes while Home Assistant is off: the automations notice it after the start."""
    await home.save_blueprints()
    await home.set(freezer_plug=True)
    names = [await home.automation("safety/freezer_watch.yaml", plug="switch.freezer_plug", power="sensor.freezer_power", **PHONE),
             await home.automation("system/number_out_of_range.yaml", sensor="sensor.garage_humidity", warn_when="too_high", high=80, wait={"seconds": 4}, **PHONE)]
    for name in names:
        await home.do("automation.turn_off", name)
    (home.folder / "configuration.yaml").write_text((home.folder / "configuration.yaml").read_text().replace('"max": 100000, "step": 0.1, "initial": 45', '"max": 100000, "step": 0.1, "initial": 91'))
    await home.set(freezer_plug=False)
    for name in names:
        await home.do("automation.turn_on", name)
    off = await home.becomes("switch.freezer_plug", "off", 0)
    await home.stop()
    await home.start()
    return [("freezer plug off since before the start: on again", off and await home.becomes("switch.freezer_plug", "on", 30)),
            ("humidity too high since before the start: message", await home.hears("Garage humidity too high", 30)),
            ("all automations still on", all([await home.becomes(name, "on", 0) for name in names]))]


# --- Running them ---------------------------------------------------------------------------------

async def import_from_links(home: Home) -> list:
    links = sorted({urllib.parse.unquote(link) for link in re.findall(r'blueprint_url=([^)\s"]+)', (REPO / "README.md").read_text())})
    turns, bad = asyncio.Semaphore(8), []

    async def one(link: str) -> None:
        async with turns:
            try:
                errors = (await home.ask("blueprint/import", url=link)).get("validation_errors")
            except RuntimeError as error:
                errors = error
            if errors:
                bad.append(f"{link.rsplit('/', 1)[1]}: {errors}")

    await asyncio.gather(*(one(link) for link in links))
    return [(f"{len(links) - len(bad)} of {len(BLUEPRINTS)} blueprints import from their README link {bad or ''}", len(links) == len(BLUEPRINTS) and not bad)]


def errors_in_the_log(home: Home) -> list[str]:
    text = re.sub(r"\x1b\[[0-9;]*m", "", (home.folder / "output.txt").read_text())
    ours = r"homeassistant\.(components\.(automation|script|blueprint|template)|helpers\.(template|script|event|condition|trigger))"
    return [line[:300] for line in text.splitlines() if re.search(rf" (WARNING|ERROR) .*\[{ours}", line)]


async def main(only: list[str], links: bool) -> int:
    import aiohttp  # comes with Home Assistant

    began, results, failed = time.time(), {}, 0
    with tempfile.TemporaryDirectory(prefix="try-in-home-assistant-") as folder:
        async with aiohttp.ClientSession() as session:
            home, second = Home(session, Path(folder) / "one"), Home(session, Path(folder) / "two")
            try:
                await asyncio.gather(home.start(), second.start())
                version, refused = (await home.ask("get_config"))["version"], await home.save_blueprints()
                jobs = {job.__name__: job(home) for job in TRIES if not only or job.__name__ in only}
                print(f"Home Assistant {version} accepts {len(BLUEPRINTS) - len(refused)} of {len(BLUEPRINTS)} blueprints. Trying {len(jobs) or 'some'} of them…", flush=True)
                results["blueprints"] = [("\n        ".join(["Home Assistant accepts them all", *refused]), not refused)]
                if not only or "after_a_restart" in only:
                    jobs["after_a_restart"] = after_a_restart(second)
                if links:
                    jobs["import_from_links"] = import_from_links(home)
                for name, result in zip(jobs, await asyncio.gather(*jobs.values(), return_exceptions=True), strict=True):
                    results[name] = [(f"stopped: {result!r}"[:400], False)] if isinstance(result, BaseException) else result
                errors = errors_in_the_log(home) + errors_in_the_log(second)
                results["log"] = [("no errors or warnings from automations and templates" if not errors else "\n        ".join(errors[:12]), not errors)]
            finally:
                for one in (home, second):
                    if one.process and one.process.poll() is None:
                        one.process.terminate()
                        one.process.wait(60)
    for name, steps in results.items():
        good = sum(ok for _, ok in steps)
        failed += len(steps) - good
        print(f"{'✓' if good == len(steps) else '✗'} {name:<28} {good} of {len(steps)}")
        print("".join(f"      ✗ {what}\n" for what, ok in steps if not ok), end="")
    print(f"{sum(map(len, results.values()))} steps, {failed} failed, {time.time() - began:.0f} s")
    return 1 if failed else 0


if __name__ == "__main__":
    options = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    options.add_argument("only", nargs="*", metavar="NAME", help="only these tries, for example light_follows_door")
    options.add_argument("--ha", default="latest", metavar="VERSION")
    options.add_argument("--links", action="store_true")
    options.add_argument("--evening", action="store_true")
    chosen = options.parse_args()
    if unknown := set(chosen.only) - (names := {job.__name__ for job in (*TRIES, after_a_restart)}):
        options.error(f"unknown: {', '.join(unknown)}. There are: {', '.join(sorted(names))}")
    if "TRIAL" not in os.environ:
        python = python_with_home_assistant(chosen.ha)
        os.execve(python, [str(python), *sys.argv], {**os.environ, "TRIAL": "1"})
    EVENING = chosen.evening
    sys.exit(asyncio.run(main(chosen.only, chosen.links)))
