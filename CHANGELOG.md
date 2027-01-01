# Changelog

All notable changes to this project. Versions follow [semantic versioning](https://semver.org/); each entry links to its full release notes on GitHub, which also say how each change was tested.

## [1.24.0] — 2027-01-01

One new blueprint, *Seasonal decorations*, and three improvements from daily use ([#79](https://github.com/davidteles/ha-blueprints/pull/79)).

- **New, Seasonal decorations:** put one label on the Christmas lights (or any seasonal device) and use one toggle for your dashboard cards. It's on while any of them is online, off once all have been offline for two hours (you can change that), and on again within five minutes when one is plugged in next year. Optional actions both ways.
- **Robot vacuum Live Activity:** new optional *Current room* input. While the robot cleans, the card shows "📍 Kitchen" instead of the job's name and changes when it moves on.
- **Photos when the alarm goes off:** new optional *Describe the photos with* input, an AI Task entity. Every photo is sent first. Then each message is updated with what the photo shows, unless the AI fails or takes more than three minutes. It's empty by default. Unless your AI runs at home, the photos are sent to that company, and an AI can be wrong.
- **Leaving check:** it also leaves out the doors and windows of a device that has a GPS position, so a car without a climate entity is no longer listed as open at home. Wi-Fi door sensors that a router tracks stay on the list.

**Tests:** 539 scenario tests (530 before) on Home Assistant 2026.10.4 and 2026.12.3. `python tools/try_in_home_assistant.py` imports all 60 blueprints into a real, throw-away Home Assistant 2026.12.4 and also drives the new one. The public versions were not tried with a real robot, alarm, AI or phone.

_Upgrading:_ re-import the blueprints you use; the new inputs are optional. If you want a car's door or window on the leaving check's list again, add it to *Always list these*.

## [1.23.0] — 2026-12-27

13 new blueprints ([#74](https://github.com/davidteles/ha-blueprints/pull/74)), and a review of all the others: what happens after a restart, or when a device drops offline for a moment ([#71](https://github.com/davidteles/ha-blueprints/pull/71), [#72](https://github.com/davidteles/ha-blueprints/pull/72), [#73](https://github.com/davidteles/ha-blueprints/pull/73)).

**New**

- **Lights:** *Presence light where your hand wins* (on when someone comes in and it's dark, off when the room is empty, and what you switch or dim yourself stays), *Light that follows a door*, *Lights that follow another light* and *Light off if forgotten*.
- **Safety:** *Freezer watch* (plug off, not cooling, running without a break, or offline), *A room lost its power*, *Photos when the alarm goes off* and *A second alarm that follows the main one*.
- **Comfort:** *Dehumidifier in the cheap hours*, with a mold limit that counts at any price, and *Heating to Away when everyone is far*.
- **Leaving:** *Away simulation*, a different evening every day, with no helpers.
- **Housekeeping:** *Low battery list* (once a day, silent when all is well) and *A number is out of range*.

**Fixed: dropouts, restarts and units**

- **EV charging:** a Wallbox says *Disconnected* when the **charger** lost its internet connection, not when the car left. The load balancer forgot its own pause and never resumed the car, and the Live Activity closed. Both now treat it as offline. *Session cost* lost kWh while the charger or the price was offline. *Charger locked* stayed on the phone after unplugging.
- **Live Activities (EV, appliance, robot vacuum):** cards closed or were sent again after a short dropout. A clean that ended while the robot was offline never said "finished".
- **Notification style *Normal*:** sends once per status, not at every battery or power update ([#70](https://github.com/davidteles/ha-blueprints/pull/70)).
- **Laundry:** a wash that ended while the washer was offline was missed. Drying the same load cleared "laundry waiting". Rain in inches counted as millimeters.
- **Alerts that stayed, or never came:** weather warnings, sensors that were already offline at a restart, *Door left open*, and *Alert that clears itself*, which can now also wait until someone is home.
- **Gas alarm:** it got the carbon monoxide text and switched lights on. It now has its own text and switches nothing.
- **Reload a cloud integration:** it now notices an integration that failed to start, tells you when a new sign-in is needed instead of reloading, and tries again every 3 hours in a long outage. It names the integration entry, because Home Assistant drops reloading by entity in 2027.4.
- **Buttons, comfort, shopping and energy:** the button presses of more brands are known, and none runs twice. *Close the windows* no longer restarts its quiet time, and *Keep rooms cool* leaves blinds that someone closed further. *Buy again* learns what you buy most. The monthly summary and night standby work with any unit. The full list is in [#71](https://github.com/davidteles/ha-blueprints/pull/71).

**Tests**

- All 59 blueprints now have scenario tests: 530, up from 174, on Home Assistant 2026.10.4 and 2026.12.3.
- `python tools/try_in_home_assistant.py` ([#76](https://github.com/davidteles/ha-blueprints/pull/76)) imports all 59 into a real, throw-away Home Assistant 2026.12.3 and drives the 13 new ones with stand-in devices, also through a restart: 52 of 52 checks passed. All 59 import from their README link.
- Not tried with a real alarm, freezer, thermostat, charger or phone.

_Upgrading:_ re-import the blueprints you use. Three of them change how they work:

- **Add a buy-again item:** something ticked off before now gets a new line, so every purchase counts. Choose *Reopen the old line* to keep the old behavior.
- **Weather warning push:** the *clear levels* input is gone. Automations that still have it keep working.
- **Pause heavy apps during backups:** needs Home Assistant 2026.2 or later, and now says so.

## [1.22.0] — 2026-12-17

New: a notification style dropdown for the EV charging and robot vacuum Live Activities ([#68](https://github.com/davidteles/ha-blueprints/pull/68)).

- **Notification style (EV charging and robot vacuum Live Activities):** a new optional input takes a dropdown helper (input_select or select), so you can change how a job is shown from a dashboard. An option containing "off" sends nothing; closes still go out, so no card is left behind. An option containing "normal" sends an ordinary notification with the same tag, updated in place: quiet until the job finishes, then it alerts once (for the car, outside the quiet hours). Any other option keeps the Live Activity. Changing the dropdown closes the card, and the next update shows in the new style. With the style off, the "hide until done" finish note is skipped too.
- Tests: 174 scenario tests, 6 of them new: normal and off for each blueprint, and switching style in the middle of a job. Not yet tried with these blueprint files in a real Home Assistant; the same logic runs in the maintainer's home as its own automations.

_Upgrading:_ re-import the EV charging and robot vacuum Live Activity blueprints to get the new input. Without a dropdown, nothing changes. No other blueprint changes.

## [1.21.0] — 2026-12-13

New: alarm intruder response ([#65](https://github.com/davidteles/ha-blueprints/pull/65)), plus a 2FA warning on the reload blueprints ([#64](https://github.com/davidteles/ha-blueprints/pull/64)).

- **Alarm intruder response (new, Safety):** when any alarm panel goes to *triggered*, the lights you pick are saved, flash a few times and then stay on at full brightness. One speaker says your message, and an optional second message follows after a delay. Each camera records a clip, and an optional notification is sent. Disarming puts every light back as it was and stops the flashing and the second message. A second trigger before disarming keeps the first saved state. Voice, cameras and notification are optional.
- **Reload blueprints: not for logins with 2FA codes:** both *Reload a cloud integration that has gone mostly offline* and *Reload an integration when one entity freezes* now say not to use them with iCloud and similar accounts. Each reload is a new login, and the phone can get a new code every time. Only the description changes.
- **Tests no longer depend on the time of day:** the drying-rack tests start at a fixed morning time. Before, runs started after noon in the test time zone failed ([#66](https://github.com/davidteles/ha-blueprints/pull/66)). A new test covers a load hung after the cutoff.
- **Housekeeping:** SDLC rules and an AI-agent guide ([#59](https://github.com/davidteles/ha-blueprints/pull/59), [#63](https://github.com/davidteles/ha-blueprints/pull/63)). Dependabot keeps the GitHub Actions current ([#60](https://github.com/davidteles/ha-blueprints/pull/60)). The scenario tests run on Python 3.14 ([#62](https://github.com/davidteles/ha-blueprints/pull/62)).
- Tests: 160 scenario tests, 8 of them new for the intruder response. The intruder response also ran in a real Home Assistant with a fake alarm panel and fake lights (triggered and disarmed paths). Voice and cameras are covered by scenario tests only.

_Upgrading:_ import the new blueprint if you want it. Re-importing the two reload blueprints is optional and only updates their description. No other blueprint changes.

## [1.20.4] — 2026-12-05

Robot vacuum Live Activity: an area sensor that drops out is not cleaning progress ([#57](https://github.com/davidteles/ha-blueprints/pull/57)).

- **Unavailable area = no progress:** since 1.20.3, if the area sensor went unavailable while the robot kept reporting "cleaning", the card stayed until the robot docked. It now counts as no progress, so the card closes at the stuck time as before 1.20.3. A short dropout that comes back with the same value can still delay the close by up to the stuck time.
- Tests: an area that goes unavailable during a frozen clean still closes the card.

_Upgrading:_ re-import the robot vacuum Live Activity blueprint. No new inputs.

## [1.20.3] — 2026-12-05

Robot vacuum Live Activity: a long clean that keeps going is no longer called stuck ([#55](https://github.com/davidteles/ha-blueprints/pull/55)).

- **Stuck means no progress:** while the robot is cleaning, the card now closes as stuck only if the cleaned area hasn't grown for the *Close the card if nothing changes for* time (default 1 hour). Before, any clean longer than that closed the card, so a long clean never got its "finished" card (and with the hide switch on, no end note). Paused, heading home or error still close after that time as before. Without an area sensor nothing changes.
- Tests: a 90-minute clean with progress ends "finished"; the hide note still comes after a long clean; a clean whose area stops growing for an hour is stuck; a quiet area while docked never marks the next clean; no area sensor still closes after an hour.

_Upgrading:_ re-import the robot vacuum Live Activity blueprint. No new inputs.

## [1.20.2] — 2026-12-05

Live Activities: the close resend described as best effort ([#53](https://github.com/davidteles/ha-blueprints/pull/53)).

- **Live Activity resend is best effort:** the robot vacuum, appliance and EV charging descriptions now say so. The 2- and 10-minute resends are skipped if Home Assistant restarts or automations reload within those minutes, and a phone that misses every message can still keep a card (1.20.1 said a missed close no longer leaves a card). No change in behavior.
- Tests: a reload before the first resend drops both resends, for all three blueprints.

_Upgrading:_ optional; re-import the three Live Activity blueprints to get the corrected description. Nothing else changes.

## [1.20.1] — 2026-12-01

Live Activities: a missed close no longer leaves a card on the lock screen ([#51](https://github.com/davidteles/ha-blueprints/pull/51)).

- **Close sent again:** the robot vacuum, appliance (washer/dryer) and EV charging Live Activities send every close again 2 and 10 minutes after a phase change. iPhones sometimes miss a close and keep a finished card for hours; closing a card that is already gone does nothing.
- **Never the card that's showing:** only the cards of earlier phases are closed again, and a new phase within those minutes cancels the resend.
- Tests: a first test file for the appliance blueprint plus resend cases for all three (150 tests).
- CI: pip downloads are cached between runs ([#50](https://github.com/davidteles/ha-blueprints/pull/50)).

_Upgrading:_ re-import the three Live Activity blueprints. No new inputs.

## [1.20.0] — 2026-11-30

Three home features, now in the blueprints.

- **"Close the windows": one reminder that says why** ([#46](https://github.com/davidteles/ha-blueprints/pull/46)): rain now or soon, hotter outside, cold outside (a short airing is enough), the house cooling down, or damp air coming in (optional humidity sensors, g/m³). Only while a window is open and someone is home; no repeat for 3 h (1 h for rain); optionally taken away once every window is closed (phone app).
- **Drying rack: two loads** ([#47](https://github.com/davidteles/ha-blueprints/pull/47)): a new load hung indoors while an earlier one is still outside keeps the rack Outside, so the rain watch goes on; the dehumidifier switches on and the phones at home are told.
- **Reload watchdog checks the reload worked** ([#48](https://github.com/davidteles/ha-blueprints/pull/48)): the logbook says confirmed, NOT confirmed or FAILED, and a failure always notifies.

## [1.19.0] — 2026-11-28

Laundry drying advice: no rain is not enough to dry ([#45](https://github.com/davidteles/ha-blueprints/pull/45)).

- **Humidity and fog count:** with *Check humidity and fog* on (the default), the advice is indoors when a forecast entity reports fog now, your outdoor humidity sensor reads 90 % or more, or the forecast humidity from now until the end of the drying day (17:00, at least the look-ahead) averages 85 % or more.
- **"Drier from HH:MM":** added to the reason when the rest of the day from that hour gets dry enough.
- **New optional inputs:** outdoor humidity sensor, the two thresholds and the end of the drying day. Rain still comes first.
- Tests: 6 new scenarios, including a real foggy morning (98 %, fog until 12:00).

_Upgrading:_ re-import the drying advice. On humid or foggy days it now says indoors where it used to say outdoors; turn *Check humidity and fog* off for the old rain-only advice.

## [1.18.0] — 2026-11-26

Leaving check: the climate rule stated exactly, plus "Always list these" ([#43](https://github.com/davidteles/ha-blueprints/pull/43)).

- **The option says what it does:** *Skip door/window sensors on a device that has a climate entity*. A car without a climate entity is not skipped (use the ignore label), and a real contact on a device with a thermostat is.
- **New input "Always list these":** sensors listed even if that rule would skip them. *Ignore these* and the ignore label still win.
- Defaults are unchanged.
- Tests: one fixture house covers both directions, the include list, ignore beating it, option off and the `opening` class. A flaky EV load balancer test setup is fixed (test-only).

_Upgrading:_ re-import the leaving check. Nothing changes unless you add sensors to *Always list these*.

## [1.17.0] — 2026-11-26

Leaving check skips thermostats and cars; vacuum Live Activity keeps one card.

- **Leaving check: skip doors/windows of thermostats and cars** ([#40](https://github.com/davidteles/ha-blueprints/pull/40)).
- **Robot vacuum Live Activity: one card per job** ([#41](https://github.com/davidteles/ha-blueprints/pull/41)).

_Upgrading:_ re-import both blueprints. The leaving check skips thermostat and car sensors by default; turn the new option off if you want them listed. For the vacuum card nothing else is needed: cards left by the old version close on the next phase change.

## [1.16.0] — 2026-11-26

Team Tracker match memory: several competitions ([#39](https://github.com/davidteles/ha-blueprints/pull/39)).

_Upgrading:_ nothing to do. To follow several competitions, re-import the blueprint and add the other sensors to `team`.

## [1.15.0] — 2026-11-24

New: Team Tracker match memory.

- **New: Team Tracker match memory** ([#38](https://github.com/davidteles/ha-blueprints/pull/38)), in a new **Sports** section. It remembers what a [Team Tracker](https://github.com/vasqued2/ha-teamtracker) sensor does not keep.
- **Final whistle (IN → POST):** saves the time in a Date and time helper. A dashboard can then show the match until an hour after the end, even after a restart; `last_changed` resets on restart.
- **Goals (optional):** a score that goes up while the match stays IN saves who scored and when.
- **docs/team-tracker.md:** two template helpers that use these.

_Upgrading:_ nothing changes for existing blueprints.

## [1.14.0] — 2026-11-23

EV balancer: confirmed resume, no room from gaps.

- **EV charger load balancer: resume only on a confirmed current; no room inferred from gaps** ([#37](https://github.com/davidteles/ha-blueprints/pull/37))
- **Resumes only once the charger shows the resume current.** It sets the current first and resumes after the charger confirms it.
- **Never counts gaps or a repeated old reading as room.** Raising and resuming need a fresh pair of readings in every 30-second slot of their window; with gaps it only holds, lowers or pauses.
- **Meters that stop reporting together** (no pair within the new *pairing time*, default 2 s) for 2 minutes while charging are treated like a silent meter: minimum current.
- **Charger status unknown or unavailable:** nothing is sent.
- **Units and power factor:** power in W, kW or MW. Power factor in %, as a fraction, or negative; a Shelly EM's −86 % used to be ignored and treated as 100 %, underestimating the house current.
- **Steady loads:** it re-checks every 15 s, so a steady load still fills every slot.
- **Drying-rack reminder:** "one load on the rack at a time" is now documented and tested. A new load hung elsewhere while the earlier one still dries sets the rack's place.

_Upgrading:_ Re-import the balancer, or let Home Assistant update it. Its memory carries over. To raise or resume, your meters must now report at least every 30 seconds; slower meters only hold, lower or pause. Any power unit other than W, kW or MW now counts as no reading.

## [1.13.0] — 2026-11-23

New: EV charger load balancer.

- **New: EV charger load balancer** ([#36](https://github.com/davidteles/ha-blueprints/pull/36)) — keeps the house + charger under your supply limit by setting the charger's current.
- **Lowers** at once when the room drops.
- **Raises** only after a settle time, and only to the lowest room of the last ~3 minutes.
- **Pauses** below the minimum current, and **resumes** only after the shortest pause once there has been room for ~5 minutes. A load that switches on and off every few seconds (an induction hob, an oven) no longer stops and starts the charger all evening.
- **Safety nets:** a command the charger didn't take is sent again after 2 minutes, and a meter that goes silent while charging drops it to the minimum current.
- It forgets its own pause only when the car is unplugged or someone resumes the charger by hand.
- You choose the pause and resume actions, e.g. a pause switch, or a Wallbox's *Resume schedule* button so it stays on its schedule.
- **Needs:** a whole-house and a charger power meter, and a Text helper (max 255) for its memory.

## [1.12.0] — 2026-11-23

Drying rack: buttons belong to their load; new 'phone almost flat' blueprint.

- **Drying-rack reminder** ([#35](https://github.com/davidteles/ha-blueprints/pull/35))
- **Buttons belong to their load:** *Put away*, *Indoors*, *Outside* and *It's indoors* carry the load they were sent for, so an old notification can no longer empty or move the laundry drying now. Add the "Hung at" helper for this to be exact.
- **A missing forecast isn't "dry":** a failed or empty forecast keeps the rain warning; a real dry forecast clears it; a warning with no forecast for 3 hours expires.
- **One rack:** picking *Not hung* for a second load while the first is drying keeps the first load's place and its rain watch.
- A forecast rain amount of 0.2 mm or more counts as rain (same rule as the drying advice).

## [1.11.0] — 2026-11-22

EV Live Activity: time left, wall charger starts the card.

- **Time left instead of repeating the %:** the charging card reads `15 min left · 80% at 13:35 · 124 kW · 223 km`. New optional input *Remaining charging time* (minutes or hours), counted down between car updates, refreshed every 10 min. Without it: `Charging to 80%`.
- **The wall charger starts the card:** with a charger status set, "car connected / charging" states (new editable input) start the card as soon as the charger does, while the car isn't away. "Waiting for car demand" after charging counts as charged.
- **No "plugged in" flash on unplug:** new input *"Cable not connected" values* (default `connect_cable, disconnected, …`) ends the card at once; cars report it seconds before their plug sensor turns off.

## [1.10.1] — 2026-11-19

Laundry hung: a late tap can't overwrite an answer.

- **Laundry hung (script):** a phone answered "Hung outside", and a dashboard "Hung indoors" tap a moment later was applied as a change of location, so the late tap won. Found in a review and reproduced in a real Home Assistant.

## [1.10.0] — 2026-11-19

Laundry: drying advice, choose where you hung it, nothing to hang.

- **Laundry drying advice** (automation)
- **Laundry hung** (script) for dashboard buttons: *Indoors*, *Outside*, *Not hung* or *Change*. It runs one tap at a time and acts only while something is pending.
- **Laundry done** — a new optional "Where did you hang it?" section.

## [1.9.0] — 2026-11-19

Drying-rack reminder: indoors or outside, with a rain warning.

- **Drying-rack reminder: indoors or outside.** A new optional section. Without it, the blueprint works exactly as before.

## [1.8.1] — 2026-11-18

Integration watchdog wording, how to remove one.

- **Reload an integration when most of it is unavailable:** the messages now read "1 of 1 entity has been unavailable…", "1 of 3 entities has been…", "2 of 3 entities have been…" (and the same in "… still unavailable"). Wording only; behaviour is unchanged.
- **How these are tested** now mentions the automated scenario tests (`pytest`) for the three starter picks and the offline alert, and how to run them. Tested Home Assistant versions are listed.
- New **Remove one** section.

## [1.8.0] — 2026-11-18

Offline alerts say what's dead.

- **Safety sensor offline** now says which integration the sensor belongs to, when it was last heard, and whether the **whole integration** is down (most entities of the same integration entry offline: a cloud or hub problem) or **only this device** (for Zigbee, Z-Wave or…
- The integration is named by its type, never by its title (titles can contain an account e-mail).
- Titles say which sensor and whether it's offline or back; one notification per sensor, replaced when it's back.

## [1.7.1] — 2026-11-18

Clearer Live Activities, Start here, scenario tests.

- **Live Activities don't say the same thing twice.** The side text already shows the key number, so the message no longer repeats it.
- **Start here** in the README: three picks with what each needs, whether it changes devices or only notifies, and a quick check. The safety section says these blueprints add to real alarms and don't replace them.
- **Scenario tests:** 14 tests run the three *Start here* blueprints in a test Home Assistant on every change (normal run, manual override, unavailable input, duplicate events, delays).

## [1.7.0] — 2026-11-17

Guest at home + hide Live Activities until done.

- **Guest at home** (optional switch) for the blueprints that act on an empty house. While someone stays without you.
- **Hide until done** (optional switch) for the **car**, **robot vacuum** and **appliance** Live Activities.
- Robot vacuum: keeps learning each job's area even while the card is hidden.
- Car: 'conserving' (the charger holding the car at its limit) counts as charged.
- Gas meter: a template that wrote `false` as text now writes a real boolean.

## [1.6.0] — 2026-11-16

IKEA BILRESA scroll wheel.

- **IKEA BILRESA scroll wheel (Matter)**: the whole remote in one automation instead of one per channel.

## [1.5.2] — 2026-11-16

- **Live Activity blueprints** (EV charging, appliance, robot vacuum): cards no longer show up twice on the phone. When several sensors changed in the same second, each queued run saw the old phase and started its own card.

## [1.5.1] — 2026-11-16

- **"Buy again" ranking** (shopping): while a cloud to-do list (iCloud Reminders, for example) is unavailable, it now waits quietly and keeps the last ranking instead of logging an error on every change. It refreshes as soon as the list is back.

## [1.5.0] — 2026-11-16

Close-windows reminder names the open windows.

- **Close-windows reminder** (comfort): now only reminds you when a window is actually open, and ends with the open ones ("Open: Kitchen Window and Bedroom Window.").

## [1.4.0] — 2026-11-16

Integration freeze watchdog, weather warning push.

- **Reload an integration when one entity freezes or goes unavailable** (system): reloads the integration when the entity you pick stops reporting or stays unavailable; cooldown and a first-time message.
- **Weather warning push** (safety): notifications for the warning levels you choose from any warning-level sensor; updated when the level changes, removed when it's over.

## [1.3.1] — 2026-11-10

Laundry times survive restarts.

- **Drying-rack reminder:** *Laundry hung at*, for "Drying since …".
- **Laundry done — stays waiting until emptied:** *Finished at*, for "Done since …" when you tap *Remind me later*. A dashboard can show it too.
- **Appliance Live Activity:** *Phase started at*. It keeps three things right after a restart.

## [1.3.0] — 2026-11-10

IPhone widgets, vacuum pause button, Live Activity fixes.

- **Refresh iPhone widgets when something changes:** sends the Home Assistant app's silent *update_widgets* command when the entities in your widget change, so it shows new values straight away. At most once every 5 minutes, because iOS allows only about 40–70 widget reloads a day.
- **Robot vacuum — pause or continue** *(script)*: one button that pauses the robot while it cleans and continues when it's paused or stuck. Put it in an iPhone widget or behind a notification button.
- **[iPhone widget guide](https://github.com/davidteles/ha-blueprints/blob/main/docs/iphone-widgets.md):** a car widget in every size (small, medium and large Home Screen widgets, plus Lock Screen gauge and details), with template sensors to copy.
- **Robot vacuum Live Activity:** the ⚠️ card can say what's wrong, from an optional error text entity. If the robot stays stuck, paused or cleaning for an hour without any change, the card closes by itself and stays closed until the robot is docked again.
- **EV charging Live Activity:** with your wall charger's status sensor (optional), the card closes as soon as you unplug. Car sensors can take hours to notice. An optional car location keeps cards for charging away from home.
- **Appliance ready but not started:** an optional **Start now** button that runs the action you choose, only while remote start is still on.

## [1.2.1] — 2026-11-10

Done card closes when emptied.

- **Appliance Live Activity:** machines that keep reporting "finished" for a long time (many dishwashers and dryers) no longer hold the ✅ done card.
- **Appliance Live Activity:** an optional **"emptied" button** (a Button helper, e.g. a *Hung it up* button on a wall panel). Pressing it closes the done card on every phone and turns off the "laundry waiting" toggle, if you use one.

## [1.2.0] — 2026-11-10

Washer ready phase, vacuum dock fix.

- **Appliance Live Activity:** a new optional **🧺 Ready** phase. While remote start is on (e.g. a Samsung washer's Smart Control) and nothing is programmed or running, a grey card says *Waiting for a programme or Start*.
- **Robot vacuum Live Activity:** lifting the robot off its dock (to clean it, say) reports an error for a few seconds. That no longer starts a "needs help" → "finished" card. An error only counts while it's cleaning.

## [1.1.0] — 2026-11-09

Live Activities, forgotten phone, backup pause.

- **Appliance Live Activity** (washer, dryer, dishwasher): ⏰ programmed with the finish time → stage, progress bar and "50 min left · done around 15:30" → ✅ done with reminders, closing by itself when it's emptied.
- **EV charging Live Activity:** 🔌 plugged in, waiting → ⚡ battery %, power and range → ✅ charged; closes when you unplug.
- **Robot vacuum Live Activity:** m², minutes and battery while it cleans → ✅ finished. Learns each job's size, then shows a progress bar and the time left.
- **Forgotten phone — ask before arming:** someone left, another phone still says *home*, but nothing moves → whoever is away is asked *Arm the alarm* / *Someone's home*. It never arms by itself.
- **Pause heavy apps while a backup runs:** stops the apps you choose just before the scheduled backup and starts them again afterwards.
- **Leaving check** and **Arrival light** no longer react when a phone's Home Assistant app reloads (its person goes *unknown* for a split second, which looked like leaving and arriving).

## [1.0.0] — 2026-11-09

30 blueprints from a real home.

- **Laundry:** done until emptied (with *Remind me later*), drying-rack reminder, ready but not started.
- **Car:** appointment reminders, not plugged in at night (threshold you set on a dashboard), charging outside cheap hours, charger locked with the car plugged in, charging session cost at your live price, car left unlocked while away.
- **Safety:** door left open, safety sensor offline, smoke/CO/heat response, weekly safety check.
- **Leaving and arriving:** leaving check (ignore anything with a label), arrival light.
- **Comfort, energy and housekeeping:** close-windows reminder, keep rooms cool, monthly energy summary, night standby baseline, gas meter from a magnet pulse sensor (with heating split, see docs/gas-meter.md), reload an unavailable integration, restart an offline bulb.
- **Lights and buttons:** motion light with a pause timer, shower light, one button for several jobs.
- **Shopping:** buy-again ranking, add without duplicates (script), shopping list by voice.
- **Small helpers:** pause an appliance while a window is open, alert that clears itself.

[1.24.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.24.0
[1.23.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.23.0
[1.22.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.22.0
[1.21.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.21.0
[1.20.4]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.20.4
[1.20.3]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.20.3
[1.20.2]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.20.2
[1.20.1]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.20.1
[1.20.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.20.0
[1.19.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.19.0
[1.18.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.18.0
[1.17.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.17.0
[1.16.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.16.0
[1.15.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.15.0
[1.14.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.14.0
[1.13.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.13.0
[1.12.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.12.0
[1.11.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.11.0
[1.10.1]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.10.1
[1.10.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.10.0
[1.9.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.9.0
[1.8.1]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.8.1
[1.8.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.8.0
[1.7.1]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.7.1
[1.7.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.7.0
[1.6.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.6.0
[1.5.2]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.5.2
[1.5.1]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.5.1
[1.5.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.5.0
[1.4.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.4.0
[1.3.1]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.3.1
[1.3.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.3.0
[1.2.1]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.2.1
[1.2.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.2.0
[1.1.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.1.0
[1.0.0]: https://github.com/davidteles/ha-blueprints/releases/tag/v1.0.0
