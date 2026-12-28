"""The web interface: input checks, the HTTP server over real sockets, the monitor."""

from __future__ import annotations

import asyncio
import datetime
import json
import logging
import unittest
import urllib.error
from unittest import mock

from myhome_scs_mqtt.app.bridge.registry import FACTORIES
from myhome_scs_mqtt.app.devices.base import DEVICE_CLASSES
from myhome_scs_mqtt.app.devices.light import Light
from myhome_scs_mqtt.app.own import messages as msg
from myhome_scs_mqtt.app.settings import parse_devices, render_device_file
from myhome_scs_mqtt.app.web import schema as schema_module, server as server_module
from myhome_scs_mqtt.app.web.monitor import BusMonitor
from myhome_scs_mqtt.app.web.server import (
    MAX_BODY, WebHandlers, WebServer, clean_devices, frame_problem, request_restart,
)

from .helpers import Recorder


async def http(port: int, method: str, path: str, body: object = None,
               raw_body: bytes | None = None, headers: dict[str, str] | None = None
               ) -> tuple[int, str]:
    """One request over a real socket; (status, body)."""
    if raw_body is None:
        raw_body = json.dumps(body).encode() if body is not None else b""
    head = f"{method} {path} HTTP/1.1\r\nHost: x\r\n"
    extra = {"Content-Length": str(len(raw_body))}
    extra.update(headers or {})
    head += "".join(f"{name}: {value}\r\n" for name, value in extra.items())
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        writer.write(head.encode() + b"\r\n" + raw_body)
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(), 10)
    finally:
        writer.close()
    header, _, content = raw.partition(b"\r\n\r\n")
    return int(header.split()[1]), content.decode("utf-8", "replace")


class TestSchema(unittest.TestCase):
    """The interface must not offer anything the add-on then throws away."""

    def test_offered_device_classes_are_the_valid_ones(self):
        for section, component in (("binary_sensors", "binary_sensor"), ("covers", "cover"),
                                   ("switches", "switch")):
            field = [f for f in schema_module.SCHEMA[section]["fields"]
                     if f["key"] == "device_class"][0]
            offered = {o["value"] if isinstance(o, dict) else o for o in field["options"]}
            self.assertEqual(offered, DEVICE_CLASSES[component], section)

    def test_every_class_carries_a_readable_label(self):
        for option in schema_module.CONTACT_CLASSES + schema_module.COVER_CLASSES:
            self.assertNotEqual(option["label"], option["value"])

    def test_every_device_type_of_the_bridge_is_offered(self):
        self.assertEqual(set(schema_module.SCHEMA), set(FACTORIES))

    def test_lights_offer_colour_and_a_kelvin_range(self):
        fields = {field["key"]: field for field in schema_module.SCHEMA["lights"]["fields"]}
        self.assertEqual(list(fields),
                         ["dimmer", "rgbw", "tunable_white", "min_kelvin", "max_kelvin"])
        for key in ("dimmer", "rgbw", "tunable_white"):
            self.assertEqual(fields[key]["type"], "bool", key)
        # The range of the lamp that was measured, as a hint in the field.
        self.assertEqual(fields["min_kelvin"]["placeholder"], "2000")
        self.assertEqual(fields["max_kelvin"]["placeholder"], "6200")
        self.assertEqual(fields["min_kelvin"]["type"], "number")


class TestDeviceFileRoundTrip(unittest.TestCase):
    """What the page saves has to come back unchanged - in every combination."""

    ENTRIES = [
        {"where": "12", "name": "Relais"},
        {"where": "13", "name": "Dimmer", "dimmer": True},
        {"where": "0211", "name": "Farbe", "rgbw": True},
        {"where": "29", "name": "Weiß", "tunable_white": True,
         "min_kelvin": 2200, "max_kelvin": 5000},
        {"where": "30", "name": "Beides", "dimmer": True, "rgbw": True,
         "tunable_white": True, "eigene_notiz": "Bauteil 2019"},
    ]

    def test_every_light_combination_survives_saving_and_loading(self):
        cleaned = clean_devices({"lights": self.ENTRIES})
        parsed = parse_devices(render_device_file(cleaned))
        self.assertEqual(parsed, cleaned)
        context = Recorder().context()
        for entry in parsed["lights"]:
            with self.subTest(where=entry["where"]):
                config = Light(context, entry).to_config()
                # Everything the user wrote is still there ...
                for key, value in entry.items():
                    self.assertEqual(config[key], value, key)
                # ... and saving a second time changes nothing more.
                self.assertEqual(Light(context, config).to_config(), config)

    def test_addresses_and_unknown_fields_stay_as_they_are(self):
        cleaned = clean_devices({"lights": self.ENTRIES})
        text = render_device_file(cleaned)
        self.assertIn("'0211'", text)           # quoted: not the number 211, not octal
        self.assertIn("Bauteil 2019", text)
        lamp = Light(Recorder().context(), parse_devices(text)["lights"][-1])
        self.assertEqual(lamp.to_config()["eigene_notiz"], "Bauteil 2019")
        self.assertEqual(lamp.color_modes(), ["hs", "color_temp"])


class TestFrameCheck(unittest.TestCase):
    def test_real_frames_pass(self):
        for frame in ("*1*1*29##", "*#1*29*#1*175*2##", "*#2*05*#11#001#1*50##",
                      "*#4*8*#11*1##", "*#13**16##"):
            self.assertEqual(frame_problem(frame), "", frame)

    def test_nonsense_never_reaches_the_bus(self):
        for text in ("Licht an", "*1*1*29", "1*1*29##", "", "*1*1*29## *1*0*29##",
                     "*1*1*29##*1*0*29##", "*1*1*29###", "*1*a*29##", "*1*1*29 ##",
                     "*1*1*" + "1" * 70 + "##"):
            self.assertTrue(frame_problem(text), repr(text))


class TestCleanDevices(unittest.TestCase):
    def test_entries_keep_every_field_and_addresses_stay_text(self):
        data = {"lights": [{"where": " 04 ", "name": "Büro", "custom_note": "2019"}],
                "unknown_section": [{"where": "1"}]}
        cleaned = clean_devices(data)
        self.assertEqual(cleaned["lights"], [{"where": "04", "name": "Büro",
                                              "custom_note": "2019"}])
        self.assertIn("unknown_section", cleaned)
        self.assertEqual(data["lights"][0]["where"], " 04 ", "the input must stay untouched")

    def test_what_cannot_be_right_is_refused(self):
        for data in ([], {"lights": {"where": "12"}}, {"lights": ["12"]},
                     {"lights": [{"name": "no address"}]}, {"lights": [{"where": 4}]},
                     {"lights": [{"where": "  "}]}, {"lights": [{"where": "12", "name": 5}]}):
            with self.subTest(data=data):
                with self.assertRaises(ValueError):
                    clean_devices(data)


class TestRestartRequest(unittest.TestCase):
    def test_without_a_supervisor_nothing_is_asked(self):
        opener = mock.Mock()
        with self.assertLogs(server_module._LOGGER, "WARNING"):
            self.assertFalse(request_restart(token="", opener=opener))
        opener.assert_not_called()

    def test_the_supervisor_is_asked_to_restart_this_add_on(self):
        opener = mock.MagicMock()
        self.assertTrue(request_restart(token="abc", opener=opener))
        request = opener.call_args.args[0]
        self.assertEqual(request.full_url, "http://supervisor/addons/self/restart")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "Bearer abc")
        self.assertGreater(opener.call_args.kwargs["timeout"], 0)

    def test_a_restart_that_cuts_the_answer_short_is_no_error(self):
        opener = mock.Mock(side_effect=urllib.error.URLError("connection reset"))
        with self.assertNoLogs(server_module._LOGGER, "WARNING"):
            self.assertFalse(request_restart(token="abc", opener=opener))

    def test_a_refusal_of_the_supervisor_is_a_warning_and_closed(self):
        error = urllib.error.HTTPError("http://supervisor/addons/self/restart", 403,
                                       "Forbidden", None, None)
        error.close = mock.Mock(wraps=error.close)
        opener = mock.Mock(side_effect=error)
        with self.assertLogs(server_module._LOGGER, "WARNING"):
            self.assertFalse(request_restart(token="abc", opener=opener))
        error.close.assert_called_once()


NO_REVISION = "no revision"


class FakeBridge:
    """Records what the web interface asks for."""

    def __init__(self) -> None:
        self.devices: dict[str, list[dict]] = {"lights": [{"where": "12"}]}
        self.saved: list[dict] = []
        # The revision each save came with; NO_REVISION for the plain form.
        self.revisions: list[object] = []
        self.sent: list[str] = []
        self.scans: list[bool] = []
        self.restarts = 0
        self.purges = 0
        self.purge_result: int | None = 3
        # The ignore list each save came with, and what was switched by hand.
        self.ignored: list[object] = []
        self.tested: list[tuple[str, str]] = []
        # What the check answers, and every list it was asked about.
        self.problems: list[dict] = []
        self.checked: list[object] = []
        self.save_error: BaseException | None = None
        self.status_error: BaseException | None = None

    def handlers(self) -> WebHandlers:
        return WebHandlers(status=self.status, devices=lambda: self.devices,
                           save_devices=self.save_devices,
                           frames=lambda: [{"frame": "*1*1*12##", "hint": "lights 12",
                                            "time": "12:00:00", "count": 1}],
                           send_frame=self.send_frame, scan=self.scans.append,
                           restart=self.restart, purge=self.purge, check=self.check,
                           live=lambda: {"states": {"lights|12": "an"},
                                         "testable": ["lights|12"]},
                           test=self.test,
                           inventory=lambda: {"revision": 7, "new": ["lights|12"],
                                              "devices": self.devices})

    def status(self) -> dict:
        if self.status_error is not None:
            raise self.status_error
        return {"connected": True, "refused": 2, "unanswered": 1}

    async def save_devices(self, sections: dict, revision: object = NO_REVISION,
                           ignored: object = NO_REVISION) -> None:
        if self.save_error is not None:
            raise self.save_error
        self.saved.append(sections)
        self.revisions.append(revision)
        self.ignored.append(ignored)

    def test(self, section: str, where: str) -> str:
        self.tested.append((section, where))
        return "" if where == "12" else "Dieses Gerät kennt das laufende Add-on noch nicht."

    async def purge(self) -> int | None:
        self.purges += 1
        return self.purge_result

    def check(self, sections: object) -> list[dict]:
        if not isinstance(sections, dict):
            raise ValueError("Die Geräteliste muss ein Objekt sein.")
        self.checked.append(sections)
        return list(self.problems)

    async def send_frame(self, frame: str) -> str:
        self.sent.append(frame)
        return ""

    def restart(self) -> None:
        self.restarts += 1


class ServerTestCase(unittest.IsolatedAsyncioTestCase):
    allowed_peers: tuple[str, ...] | None = None

    async def asyncSetUp(self) -> None:
        self.bridge = FakeBridge()
        self.server = WebServer(self.bridge.handlers(), port=0, host="127.0.0.1",
                                allowed_peers=self.allowed_peers)
        await self.server.start()
        self.port = self.server.port

    async def asyncTearDown(self) -> None:
        await self.server.stop()


class TestPageAndRoutes(ServerTestCase):
    async def test_serves_a_self_contained_page(self):
        status, body = await http(self.port, "GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("<title>MyHome SCS Bridge</title>", body)
        # Ingress rewrites the path, so every URL has to be relative.
        for absolute in ('href="/', 'src="/', "//cdn", "http://", "https://", "fetch('/"):
            self.assertNotIn(absolute, body)

    async def test_the_page_carries_no_lettering_and_no_image(self):
        _status, body = await http(self.port, "GET", "/")
        self.assertNotIn("body::before", body)
        self.assertNotIn("<img", body)

    async def test_the_page_escapes_what_it_shows(self):
        _status, body = await http(self.port, "GET", "/")
        self.assertIn("const esc", body)
        # Frames, hints, tiles and findings come from the bus and from the
        # device file: they go into the page as text, never as markup.
        frames = body[body.index("function showFrames"):body.index("const frameLabel")]
        self.assertIn("left.textContent", frames)
        self.assertIn("label.textContent = frameLabel(x)", frames)
        self.assertNotIn("innerHTML +=", body)
        for function, end in (("function tiles", "async function refresh"),
                              ("function mark", "function render"),
                              ("function showFrames", "function togglePause")):
            part = body[body.index(function):body.index(end)]
            self.assertNotRegex(part, r"innerHTML = [^']", function)

    async def test_the_page_restarts_only_after_a_confirmed_save(self):
        # Shipped with the old page: a failed save still said "saved" and
        # restarted the add-on.
        _status, body = await http(self.port, "GET", "/")
        save = body[body.index("async function save"):body.index("async function scan")]
        self.assertLess(save.index("if (!r.ok)"), save.index("api/restart"))

    async def test_ingress_prefix_and_api_routes(self):
        status, body = await http(self.port, "GET", "/api/hassio_ingress/token123/api/status")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"connected": True, "refused": 2, "unanswered": 1})
        status, body = await http(self.port, "GET", "/api/schema")
        self.assertEqual(json.loads(body), schema_module.SCHEMA)
        status, body = await http(self.port, "GET", "/api/frames")
        self.assertEqual(json.loads(body)["frames"][0]["frame"], "*1*1*12##")
        status, body = await http(self.port, "GET", "/api/devices")
        self.assertEqual(json.loads(body), {"lights": [{"where": "12"}]})
        # Any other path is the page, a wrong API path stays an error.
        self.assertEqual((await http(self.port, "GET", "/?reload=1"))[0], 200)
        self.assertEqual((await http(self.port, "GET", "/index.html"))[0], 200)
        self.assertEqual((await http(self.port, "GET", "/api/nope"))[0], 404)
        self.assertEqual((await http(self.port, "PUT", "/api/status"))[0], 405)

    async def test_saving_devices(self):
        payload = {"lights": [{"where": "12", "name": "Küche", "dimmer": True}]}
        status, body = await http(self.port, "POST", "/api/devices", payload)
        self.assertEqual((status, json.loads(body)), (200, {"ok": True}))
        self.assertEqual(self.bridge.saved, [payload])
        self.assertEqual(self.bridge.revisions, [NO_REVISION])

    async def test_saving_devices_together_with_the_revision_of_the_list(self):
        # What the page sends: the list and the state it was loaded at.
        devices = {"lights": [{"where": "12", "name": "Küche"}]}
        status, body = await http(self.port, "POST", "/api/devices",
                                  {"revision": 7, "devices": devices})
        self.assertEqual((status, json.loads(body)), (200, {"ok": True}))
        self.assertEqual((self.bridge.saved, self.bridge.revisions), ([devices], [7]))
        # Without a number there is nothing to compare - saved like the plain form.
        await http(self.port, "POST", "/api/devices", {"devices": devices})
        self.assertEqual(self.bridge.revisions, [7, NO_REVISION])
        # The checks of the list apply to this form as well.
        status, _body = await http(self.port, "POST", "/api/devices",
                                   {"revision": 7, "devices": {"lights": [{"where": 4}]}})
        self.assertEqual(status, 400)
        status, _body = await http(self.port, "POST", "/api/devices",
                                   {"revision": "7", "devices": devices})
        self.assertEqual(status, 400)
        self.assertEqual(len(self.bridge.saved), 2)

    async def test_a_list_that_is_out_of_date_answers_409(self):
        self.bridge.save_error = server_module.WebError("409 Conflict", "inzwischen geändert")
        status, body = await http(self.port, "POST", "/api/devices",
                                  {"revision": 7, "devices": {"lights": [{"where": "12"}]}})
        self.assertEqual(status, 409)
        self.assertEqual(json.loads(body), {"ok": False, "error": "inzwischen geändert"})

    async def test_confirming_a_clean_up(self):
        status, body = await http(self.port, "POST", "/api/purge", {})
        self.assertEqual((status, json.loads(body)), (200, {"ok": True, "removed": 3}))
        self.bridge.purge_result = None
        status, body = await http(self.port, "POST", "/api/purge")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body)["ok"])
        self.assertEqual(self.bridge.purges, 2)
        self.assertEqual((await http(self.port, "GET", "/api/purge"))[0], 405)

    async def test_the_page_brings_its_list_up_to_date_before_it_saves(self):
        _status, body = await http(self.port, "GET", "/")
        save = body[body.index("async function save"):body.index("async function scan")]
        # The list goes out with the state it was loaded at ...
        self.assertIn("revision: REVISION", save)
        # ... a refusal is handled before anything counts as saved ...
        self.assertLess(save.index("r.status === 409"), save.index("dirty = false"))
        self.assertLess(save.index("r.status === 409"), save.index("api/restart"))
        # ... and the page notices by itself when the add-on's list moved on.
        self.assertIn("s.revision !== REVISION", body)
        # Rows removed here are not brought back, changed ones not doubled.
        merge = body[body.index("function merge"):body.index("async function syncDevices")]
        self.assertIn("REMOVED.has", merge)
        self.assertIn("ORIGIN.get", merge)

    async def test_the_page_shows_what_needs_a_decision(self):
        _status, body = await http(self.port, "GET", "/")
        notes = body[body.index("function notes"):body.index("async function sendFrame")]
        for field in ("s.problems", "s.purge_held", "s.restart_pending"):
            self.assertIn(field, notes)
        # Whatever comes from the add-on goes in as text, never as markup.
        self.assertNotIn("innerHTML = s.", notes)
        self.assertNotIn("innerHTML +=", notes)
        # Removing devices from Home Assistant takes a second click.
        self.assertIn("dataset.armed", notes)
        self.assertIn("api/purge", notes)
        self.assertIn("s.mqtt_connected", body)

    async def test_a_list_with_findings_is_not_written(self):
        # Whatever the page checked before: the add-on looks itself, last.
        self.bridge.problems = [{"section": "lights", "index": 0, "field": "where",
                                 "text": "Diese Adresse steht schon in Zeile 1."}]
        for payload in ({"lights": [{"where": "12"}]},
                        {"revision": 7, "devices": {"lights": [{"where": "12"}]}}):
            status, body = await http(self.port, "POST", "/api/devices", payload)
            self.assertEqual(status, 422)
            answer = json.loads(body)
            self.assertFalse(answer["ok"])
            self.assertEqual(answer["problems"], self.bridge.problems)
        self.assertEqual(self.bridge.saved, [])

    async def test_the_page_can_ask_what_is_wrong_with_its_list(self):
        self.bridge.problems = [{"section": "lights", "index": 1, "field": "", "text": "x"}]
        rows = {"lights": [{"where": "12"}, {"where": "", "name": "ohne Adresse"}]}
        status, body = await http(self.port, "POST", "/api/check", {"devices": rows})
        self.assertEqual((status, json.loads(body)), (200, {"problems": self.bridge.problems}))
        # Rows without an address go to the check as they are - that is what
        # it is there to find; nothing is written by asking.
        self.assertEqual(self.bridge.checked, [rows])
        self.assertEqual(self.bridge.saved, [])
        await http(self.port, "POST", "/api/check", rows)        # the plain form
        self.assertEqual(self.bridge.checked, [rows, rows])
        self.assertEqual((await http(self.port, "POST", "/api/check", raw_body=b"[1]"))[0], 400)
        self.assertEqual((await http(self.port, "GET", "/api/check"))[0], 405)

    async def test_list_revision_and_new_devices_come_in_one_answer(self):
        status, body = await http(self.port, "GET", "/api/inventory")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"revision": 7, "new": ["lights|12"],
                                            "devices": {"lights": [{"where": "12"}]}})

    async def test_a_date_in_the_device_file_does_not_empty_the_page(self):
        # A field of somebody's own ("montiert: 2024-05-01"): YAML makes it a date,
        # JSON knows none, and the page came up without a single device.
        day = datetime.date(2024, 5, 1)
        for own, shown in ((day, "2024-05-01"), ({day: "Motor"}, {"2024-05-01": "Motor"}),
                           ([{"am": day}], [{"am": "2024-05-01"}]), (float("nan"), "nan"),
                           ({1: 1.5, "x": [None, True]}, {"1": 1.5, "x": [None, True]})):
            with self.subTest(own=own):
                self.bridge.devices = {"lights": [{"where": "12", "montiert": own}]}
                for path in ("/api/inventory", "/api/devices"):
                    status, body = await http(self.port, "GET", path)
                    self.assertEqual(status, 200)
                    data = json.loads(body)
                    lights = data.get("devices", data)["lights"]
                    self.assertEqual(lights[0]["montiert"], shown)

    async def test_states_and_switching_by_hand(self):
        status, body = await http(self.port, "GET", "/api/live")
        self.assertEqual((status, json.loads(body)["states"]), (200, {"lights|12": "an"}))
        status, body = await http(self.port, "POST", "/api/test",
                                  {"section": "lights", "where": "12"})
        self.assertEqual((status, json.loads(body)), (200, {"ok": True, "error": ""}))
        _status, body = await http(self.port, "POST", "/api/test",
                                   {"section": "lights", "where": "99"})
        self.assertFalse(json.loads(body)["ok"])
        self.assertEqual(self.bridge.tested, [("lights", "12"), ("lights", "99")])
        # Switching is no reading: a GET must never do it.
        self.assertEqual((await http(self.port, "GET", "/api/test"))[0], 405)
        self.assertEqual((await http(self.port, "POST", "/api/test", {"where": 12}))[0], 400)

    async def test_the_addresses_to_leave_alone_travel_with_the_save(self):
        devices = {"lights": [{"where": "12"}]}
        await http(self.port, "POST", "/api/devices",
                   {"revision": 7, "devices": devices, "ignored": ["covers|77"]})
        await http(self.port, "POST", "/api/devices", {"revision": 7, "devices": devices})
        await http(self.port, "POST", "/api/devices", devices)
        # Sent: replaced.  Not sent: the list stays as it is.
        self.assertEqual(self.bridge.ignored, [["covers|77"], NO_REVISION, NO_REVISION])
        for nonsense in ("covers|77", [77], ["covers77"], ["x|" + "1" * 80]):
            with self.subTest(nonsense=nonsense):
                status, _body = await http(self.port, "POST", "/api/devices", {
                    "revision": 7, "devices": devices, "ignored": nonsense})
                self.assertEqual(status, 400)
        self.assertEqual(len(self.bridge.saved), 3)

    async def test_the_page_shows_states_and_remembers_removed_addresses(self):
        _status, body = await http(self.port, "GET", "/")
        # The state is painted into the rows in place - no new tables.
        paint = body[body.index("function paintLive"):body.index("async function testDevice")]
        self.assertIn("LIVE.states", paint)
        self.assertNotIn("render()", paint)
        self.assertNotIn("innerHTML", paint)
        self.assertIn("post('api/test', {section, where})", body)
        # Removed rows go along with the save as addresses to leave alone.
        save = body[body.index("async function save"):body.index("async function scan")]
        self.assertIn("ignoredNow()", save)
        self.assertIn("devices: clean, ignored}", save)
        self.assertIn("function showIgnored", body)
        self.assertIn("zurückholen", body)

    async def test_a_row_shows_and_switches_the_address_that_stands_in_it(self):
        # With a changed address in the field, "Schalten" went on switching the
        # lamp of the old one.
        _status, body = await http(self.port, "GET", "/")
        row = body[body.index("function row("):body.index("function cell(")]
        self.assertIn("live.dataset.live = key(section, item)", row)
        self.assertIn("testDevice(section, String(item.where", row)
        self.assertNotIn("testDevice(section, ORIGIN", body)

    async def test_what_is_added_or_wrong_does_not_hide_behind_the_search(self):
        _status, body = await http(self.port, "GET", "/")
        for start, end in (("add.onclick", "body.appendChild(add)"),
                           ("back.onclick", "chip.appendChild(back)"),
                           ("function refuseWithProblems", "async function save"),
                           ("function takeOver", "function togglePause")):
            with self.subTest(start=start):
                self.assertIn("endSearch()", body[body.index(start):body.index(end)])

    async def test_an_address_is_taken_over_with_what_the_bus_told_about_it(self):
        _status, body = await http(self.port, "GET", "/")
        self.assertIn("...x.extra", body[body.index("function takeOver"):
                                         body.index("function togglePause")])
        # ... and not offered as a lamp when it is an actuator of the list.
        self.assertIn("DATA.switches", body[body.index("const canTakeOver"):
                                            body.index("function takeOver")])

    async def test_a_second_window_keeps_its_list_of_hidden_addresses_up_to_date(self):
        # Taken over even with changes of its own; what was allowed again here
        # is kept apart until it is saved.
        _status, body = await http(self.port, "GET", "/")
        sync = body[body.index("async function syncDevices"):body.index("function checkSoon")]
        self.assertIn("  IGNORED = new Set(inventory.ignored || []);", sync)
        self.assertIn("ALLOWED.has", body[body.index("function ignoredNow"):
                                          body.index("function showIgnored")])

    async def test_the_page_names_a_row_by_its_whole_bus_address(self):
        # The rule exists twice: "key" in the page, "row_key" in the add-on.
        _status, body = await http(self.port, "GET", "/")
        rule = body[body.index("const key = "):body.index("const found = ")]
        for part in ("'pumps'", "item.zone", "|| '0'", "'binary_sensors'", "item.bus_prefix",
                     "!== '3'"):
            self.assertIn(part, rule)

    async def test_search_phone_layout_and_the_theme_of_home_assistant(self):
        _status, body = await http(self.port, "GET", "/")
        self.assertIn("function applySearch", body)
        self.assertIn("@media (max-width: 700px)", body)
        self.assertIn("td.dataset.label = label", body)
        self.assertIn("position:sticky", body)
        # The colours of Home Assistant are read from the frame around the
        # page - and only there; outside of it nothing may break.
        theme = body[body.index("function adoptTheme"):body.index("const key = ")]
        self.assertIn("window.parent === window", theme)
        self.assertIn("--primary-background-color", theme)
        self.assertIn("catch (e)", theme)

    async def test_the_page_checks_before_it_saves(self):
        _status, body = await http(self.port, "GET", "/")
        save = body[body.index("async function save"):body.index("async function scan")]
        # The look at the list comes first, and nothing goes out with findings.
        self.assertLess(save.index("await check()"), save.index("api/devices"))
        self.assertIn("r.status === 422", save)
        # Every change of the list asks again, a little later.
        self.assertIn("checkSoon();", body[body.index("function touched"):
                                           body.index("function changed")])
        self.assertIn("post('api/check', {devices: DATA})", body)
        # An answer that was overtaken does not paint over a newer one.
        self.assertIn("run !== checkRun", body)

    async def test_what_another_window_saved_is_not_undone(self):
        # With unsaved changes of its own the page only took over new devices:
        # a name changed elsewhere went back to the old one with the next save.
        _status, body = await http(self.port, "GET", "/")
        merge = body[body.index("function merge"):body.index("async function syncDevices")]
        self.assertIn("untouched(mine[at])", merge)
        # A row that is missing over there stays - unless it was removed there.
        # Hidden alone is not enough: a restored backup lists a hidden address,
        # and a row fetched back here is hidden until that is saved.
        self.assertIn("ignored.has(name) && !theirs.has(name) && !ALLOWED.has(name) && untouched(item)",
                      merge)
        save = body[body.index("async function save"):body.index("async function restartAddon")]
        self.assertIn("cameAs(item, name)", save)

    async def test_the_page_shows_the_state_in_tiles(self):
        _status, body = await http(self.port, "GET", "/")
        tiles = body[body.index("function tiles"):body.index("async function refresh")]
        for field in ("s.connected", "s.mqtt_connected", "s.devices", "s.silenced",
                      "s.sent_per_minute", "s.received_per_minute", "s.queue", "s.dropped",
                      "s.brake_gap", "s.refused", "s.unanswered", "s.scan_progress"):
            self.assertIn(field, tiles)
        self.assertIn("s.version", body)
        # One scan at a time.
        self.assertIn("b.disabled = !!s.scanning", body)
        self.assertEqual(body.count('class="scan"'), 2)

    async def test_the_monitor_stands_still_while_somebody_reads(self):
        _status, body = await http(self.port, "GET", "/")
        frames = body[body.index("function showFrames"):body.index("const frameLabel")]
        for reason in ("paused", "box.scrollTop", "selection"):
            self.assertIn(reason, frames)
        # The promise of the hint text is kept: an unknown address can be taken over.
        self.assertIn("übernehmen“", body)
        self.assertIn("function takeOver", body)
        self.assertIn("api/inventory", body)

    async def test_a_line_that_goes_on_counting_shows_up_after_clearing(self):
        # A frame that repeats counts up its line.  Cleared by the number of
        # that line, the same button pressed once more showed nothing at all.
        _status, body = await http(self.port, "GET", "/")
        clear = body[body.index("function clearFrames"):body.index("function notes")]
        self.assertIn("count: last.count", clear)
        frames = body[body.index("function showFrames"):body.index("const frameLabel")]
        self.assertIn("sinceCleared()", frames)
        self.assertIn("x.count - cleared.count", body)

    async def test_an_empty_or_broken_request_never_empties_the_device_file(self):
        for raw in (b"", b"   ", b"{not json", b"[1, 2]", b"\xff\xfe"):
            with self.subTest(raw=raw):
                status, body = await http(self.port, "POST", "/api/devices", raw_body=raw)
                self.assertEqual(status, 400)
                self.assertFalse(json.loads(body)["ok"])
        status, body = await http(self.port, "POST", "/api/devices", {"lights": [{"where": 4}]})
        self.assertEqual(status, 400)
        self.assertIn("Adresse", json.loads(body)["error"])
        self.assertEqual(self.bridge.saved, [])

    async def test_a_failed_write_is_reported(self):
        self.bridge.save_error = OSError("disk full")
        with self.assertLogs(server_module._LOGGER, "ERROR"):
            status, body = await http(self.port, "POST", "/api/devices",
                                      {"lights": [{"where": "12"}]})
        self.assertEqual(status, 500)
        self.assertIn("Gerätedatei", json.loads(body)["error"])

    async def test_send_scan_and_restart(self):
        status, body = await http(self.port, "POST", "/api/send", {"frame": "*1*1*29##"})
        self.assertEqual(json.loads(body), {"ok": True, "error": ""})
        self.assertEqual(self.bridge.sent, ["*1*1*29##"])
        self.assertEqual((await http(self.port, "POST", "/api/send", {"frame": 12}))[0], 400)
        await http(self.port, "POST", "/api/scan", {"deep": True})
        await http(self.port, "POST", "/api/scan")
        await http(self.port, "POST", "/api/scan", {"deep": "yes"})
        self.assertEqual(self.bridge.scans, [True, False, False])
        status, _body = await http(self.port, "POST", "/api/restart")
        self.assertEqual((status, self.bridge.restarts), (200, 1))

    async def test_oversized_and_chunked_requests_are_refused(self):
        status, _body = await http(self.port, "POST", "/api/devices", raw_body=b"",
                                   headers={"Content-Length": str(MAX_BODY + 1)})
        self.assertEqual(status, 413)
        status, _body = await http(self.port, "POST", "/api/devices", raw_body=b"",
                                   headers={"Transfer-Encoding": "chunked"})
        self.assertEqual(status, 411)
        status, _body = await http(self.port, "GET", "/api/status",
                                   headers={"X-Filler": "x" * (server_module.MAX_HEAD + 10)})
        self.assertEqual(status, 431)

    async def test_a_silent_client_is_dropped(self):
        with mock.patch.object(server_module, "REQUEST_TIMEOUT", 0.2):
            reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
            writer.write(b"GET /api/status HTTP/1.1\r\n")        # never finishes
            await writer.drain()
            self.assertEqual(await asyncio.wait_for(reader.read(), 5), b"")
            writer.close()

    async def test_stop_does_not_wait_for_a_hanging_browser(self):
        # The Supervisor kills the add-on ten seconds after SIGTERM; a request
        # that never finishes must not eat that time.
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        try:
            writer.write(b"GET /api/status HTTP/1.1\r\n")        # never finishes
            await writer.drain()
            await asyncio.sleep(0.05)
            loop = asyncio.get_running_loop()
            started = loop.time()
            with mock.patch.object(server_module, "STOP_WAIT", 0.3):
                await self.server.stop()
            self.assertLess(loop.time() - started, 1.5)
        finally:
            writer.close()
        self.assertLessEqual(server_module.STOP_WAIT, 2.0)

    async def test_a_broken_handler_answers_500_and_the_server_lives_on(self):
        self.bridge.status_error = RuntimeError("bug")
        with self.assertLogs(server_module._LOGGER, "ERROR"):
            status, _body = await http(self.port, "GET", "/api/status")
        self.assertEqual(status, 500)
        self.bridge.status_error = None
        self.assertEqual((await http(self.port, "GET", "/api/status"))[0], 200)

    async def test_a_lasting_bug_does_not_flood_the_log(self):
        # The page asks every three seconds - one traceback is enough.
        self.bridge.status_error = RuntimeError("bug")
        with self.assertLogs(server_module._LOGGER, "DEBUG") as logs:
            for _ in range(4):
                self.assertEqual((await http(self.port, "GET", "/api/status"))[0], 500)
        loud = [r for r in logs.records if r.levelno >= logging.ERROR]
        self.assertEqual(len(loud), 1, [r.getMessage() for r in loud])
        self.assertIsNotNone(loud[0].exc_info)


class TestOnlyIngressMayConnect(ServerTestCase):
    allowed_peers = ("172.30.32.2",)

    async def test_everybody_else_is_turned_away(self):
        with self.assertLogs(server_module._LOGGER, "WARNING") as logs:
            status, _body = await http(self.port, "GET", "/api/status")
            await http(self.port, "GET", "/api/status")
        self.assertEqual(status, 403)
        self.assertIn("127.0.0.1", logs.records[0].getMessage())
        self.assertEqual(len([r for r in logs.records if r.levelno >= logging.WARNING]), 1)

    def test_the_default_allows_the_ingress_proxy(self):
        self.assertIn("172.30.32.2", server_module.DEFAULT_ALLOWED_PEERS)


class TestBusMonitor(unittest.TestCase):
    def make(self, known=(("lights", "12"),), size: int = 200) -> BusMonitor:
        return BusMonitor(lambda section, where: (section, where) in known, size=size,
                          now=lambda: "12:00:00")

    def test_the_monitor_stays_readable(self):
        monitor = self.make()
        for _ in range(5):
            monitor.record(msg.parse("*#1*1010*7*0*0*2##"))
        monitor.record(msg.parse("*#13**0*21*11*44*999##"))         # the gateway clock
        monitor.record(msg.parse(msg.ACK))
        monitor.record(msg.parse("*1*1*12##"))
        monitor.record(msg.parse("*1*1*33##"))
        frames = monitor.frames()
        self.assertEqual([f["frame"] for f in frames],
                         ["*#1*1010*7*0*0*2##", "*1*1*12##", "*1*1*33##"])
        self.assertEqual(frames[0]["count"], 5)
        self.assertEqual(frames[1]["hint"], "lights 12")
        self.assertEqual(frames[2]["hint"], "lights 33  (neu)")
        self.assertEqual(frames[2]["time"], "12:00:00")

    def test_a_repeated_frame_shows_when_it_came_last(self):
        # Press a button, look at the page, press again: the line has to say now.
        times = iter(["12:00:00", "12:00:07", "12:00:09"])
        monitor = BusMonitor(lambda _section, _where: True, now=lambda: next(times))
        for raw in ("*25*21#1*22##", "*25*21#1*22##", "*1*1*12##"):
            monitor.record(msg.parse(raw))
        self.assertEqual([(f["time"], f["count"]) for f in monitor.frames()],
                         [("12:00:07", 2), ("12:00:09", 1)])

    def test_the_monitor_is_bounded_and_hands_out_copies(self):
        monitor = self.make(size=3)
        for where in range(10, 20):
            monitor.record(msg.parse(f"*1*1*{where}##"))
        frames = monitor.frames()
        self.assertEqual([f["frame"] for f in frames], ["*1*1*17##", "*1*1*18##", "*1*1*19##"])
        frames[0]["count"] = 99
        frames[0]["extra"]["kind"] = "cen"
        self.assertEqual((monitor.frames()[0]["count"], monitor.frames()[0]["extra"]), (1, {}))

    def test_a_frame_tells_what_kind_of_device_it_came_from(self):
        # Without it a CEN keypad taken over from the monitor became a CEN+
        # one: it stood in the list and stayed mute.
        monitor = self.make()
        for raw in ("*15*1*77##", "*25*21#1*22##", "*1*5*33##", "*1*1*34##", "*#1*1010*6*120##"):
            monitor.record(msg.parse(raw))
        self.assertEqual([f["extra"] for f in monitor.frames()],
                         [{"kind": "cen"}, {"kind": "cen_plus"}, {"dimmer": True}, {}, {}])

    def test_the_numbers_go_on_after_a_restart(self):
        # "Leeren" hides everything up to a number.  Counted from one again,
        # all that came after a restart of the add-on looked older than that.
        def started_at(seconds: float) -> BusMonitor:
            return BusMonitor(lambda _section, _where: True, clock=lambda: seconds)

        before, after = started_at(1000.0), started_at(1010.0)
        for number in range(400):
            before.record(msg.parse(f"*1*{number % 2}*12##"))
        after.record(msg.parse("*1*1*12##"))
        self.assertGreater(after.frames()[0]["id"], before.frames()[-1]["id"])


if __name__ == "__main__":
    unittest.main()
