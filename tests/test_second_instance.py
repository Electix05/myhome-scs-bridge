"""The second app of the repository: the same program, but never the same identity.

Both apps run on one Home Assistant and one broker.  What must not happen: that they
drift apart in what they do - and that they agree on who they are.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest

import yaml

from myhome_scs_mqtt.app import settings as settings_module
from myhome_scs_mqtt.app.mqtt import mqtt_client_id

from . import second_instance
from .second_instance import FIRST, LEFT_OUT, OWN_FILES, SECOND
from .test_instances import instance
from .test_repository import PROJECT_DIR, published_files

# The options that tell one instance from another.
IDENTITY = ("instance_id", "mqtt_base_topic", "devices_file")
# What Home Assistant puts in front of the slug of an app from this repository, and how
# long both may be together (supervisor/apps/const.py).  A longer one is left out of the
# store without a word.
REPOSITORY = "474ea02f_"
SLUG_MAX_LENGTH = 60


def read(folder: str, name: str) -> str:
    with open(os.path.join(PROJECT_DIR, folder, *name.split("/")), encoding="utf-8") as handle:
        return handle.read()


def manifest(folder: str) -> dict:
    return yaml.safe_load(read(folder, "config.yaml"))


def load(folder: str, **saved) -> settings_module.Settings:
    """The settings of an app as Home Assistant starts it: its defaults, then what was saved."""
    options = {**manifest(folder)["options"], "gateway_host": "192.0.2.10",
               "mqtt_host": "192.0.2.20", **saved}
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "options.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(options, handle)
        return settings_module.Settings.load(options_file=path, fetch_mqtt_service=lambda: None,
                                             data_dir=directory)


class TestInStep(unittest.TestCase):
    def test_the_folder_is_exactly_what_the_script_writes(self):
        problems = second_instance.out_of_step(second_instance.present(), second_instance.wanted())
        self.assertEqual(problems, {}, "write it anew: python3 -m tests.second_instance")

    def test_the_whole_program_is_in_there(self):
        """The comparison above would also be content with two empty lists."""
        have, first = second_instance.present(), set()
        for path in published_files():
            folder, _, name = path.replace(os.sep, "/").partition("/")
            if folder == FIRST:
                first.add(name)
        self.assertEqual(first - set(have), OWN_FILES | LEFT_OUT)
        self.assertGreater(len([name for name in have if name.startswith("app/")]), 25)
        for name in have:
            if name.startswith("app/") or name in ("Dockerfile", "run.sh", "requirements.txt"):
                self.assertNotIn(name, second_instance.CHANGES, "the program itself never differs")

    def test_every_kind_of_difference_is_noticed(self):
        want = {"a": (b"1", False), "b": (b"2", False), "c": (b"3", True), "d": (b"4", False)}
        have = {"b": (b"x", False), "c": (b"3", False), "d": (b"4", True), "e": (b"5", False)}
        self.assertEqual(second_instance.out_of_step(have, want), {
            "a": "missing", "b": "different content", "c": "not executable",
            "d": "executable", "e": "not in the first app"})
        self.assertEqual(second_instance.out_of_step(want, want), {})

    def test_a_text_that_changed_in_the_first_app_is_not_passed_over(self):
        for name in second_instance.CHANGES:
            with self.subTest(name=name):
                text = read(FIRST, name)
                self.assertEqual(second_instance.changed(name, text), read(SECOND, name))
                for old, _new in second_instance.CHANGES[name]:
                    for broken in (text.replace(old, ""), text + old):
                        with self.assertRaisesRegex(ValueError, "instead of once"):
                            second_instance.changed(name, broken)


class TestIdentity(unittest.TestCase):
    def test_only_name_look_and_defaults_differ(self):
        first, second = manifest(FIRST), manifest(SECOND)
        self.assertEqual({key for key in first.keys() | second.keys()
                          if first.get(key) != second.get(key)},
                         {"name", "slug", "description", "panel_icon", "panel_title", "options"})
        self.assertEqual(second["name"], "MyHome SCS Bridge Second Instance")
        self.assertEqual(second["slug"], "myhome_scs_bridge_second_instance")
        self.assertEqual(second["version"], first["version"])

    def test_home_assistant_accepts_the_slug(self):
        for folder in (FIRST, SECOND):
            slug = manifest(folder)["slug"]
            self.assertRegex(slug, r"^[a-z0-9_]+$")
            self.assertLessEqual(len(REPOSITORY + slug), SLUG_MAX_LENGTH)

    def test_the_defaults_only_add_the_identity_and_the_name_prefix(self):
        first, second = manifest(FIRST)["options"], manifest(SECOND)["options"]
        self.assertEqual({key: second[key] for key in first}, first)
        self.assertEqual(set(second) - set(first), {*IDENTITY, "name_prefix"})
        self.assertEqual(second["name_prefix"], "", "a prefix would rename every device")

    def test_icon_and_logo_have_the_same_shape_but_another_look(self):
        for name in ("icon.png", "logo.png"):
            pictures = []
            for folder in (FIRST, SECOND):
                with open(os.path.join(PROJECT_DIR, folder, name), "rb") as handle:
                    pictures.append(handle.read())
            first, second = pictures
            self.assertEqual(second[:24], first[:24], f"{name}: no PNG of the same size")
            self.assertNotEqual(second, first, name)
            self.assertLess(len(second), 60_000, name)


class TestTheDefaultsKeepThemApart(unittest.TestCase):
    """With nothing but the gateway filled in - the way most people will start it."""

    def setUp(self) -> None:
        self.first, self.second = load(FIRST), load(SECOND)

    def test_nothing_that_identifies_an_instance_is_shared(self):
        def identity(settings):
            return (settings.instance_id, settings.mqtt.base_topic, settings.devices_file,
                    mqtt_client_id(settings.instance_id, hostname="box"))
        for one, other in zip(identity(self.first), identity(self.second), strict=True):
            self.assertNotEqual(one, other)
        # What an installation that is already running has must never move.
        self.assertEqual(identity(self.first)[:3],
                         ("scs_bridge", "scs_bridge", "/config/devices.yaml"))

    def test_no_id_of_one_app_can_be_read_as_one_of_the_other(self):
        """"scs_bridge_2" could: that is also how the shutters (WHO 2) of the first begin."""
        for one, other in ((self.first, self.second), (self.second, self.first)):
            self.assertFalse(one.instance_id.startswith(other.instance_id))
            self.assertFalse(one.mqtt.base_topic.startswith(other.mqtt.base_topic + "/"))

    def test_neither_app_starts_with_a_warning(self):
        for folder in (FIRST, SECOND):
            with self.subTest(folder=folder), self.assertNoLogs(settings_module._LOGGER, "WARNING"):
                load(folder)

    def test_neither_app_takes_the_devices_of_the_other_for_leftovers(self):
        def topics(registry, discovery):
            found = {discovery.directory_topic}
            for entity in registry.entities:
                found.add(entity.topic_root + "/state")
                found.update(discovery.config_topic(component, object_id)
                             for component, object_id, _payload in entity.discovery())
            return found

        def ids(registry):
            return {name for entity in registry.entities
                    for _component, _object_id, payload in entity.discovery()
                    for name in (payload["unique_id"], *payload["device"]["identifiers"])}

        registry1, discovery1, _ = instance(self.first.instance_id, self.first.mqtt.base_topic)
        registry2, discovery2, _ = instance(self.second.instance_id, self.second.mqtt.base_topic)
        self.assertEqual(len(ids(registry1)), len(ids(registry2)))
        self.assertEqual(ids(registry1) & ids(registry2), set())
        self.assertEqual(discovery1.stale_topics(topics(registry2, discovery2)), [])
        self.assertEqual(discovery2.stale_topics(topics(registry1, discovery1)), [])

    def test_a_copy_that_moves_here_keeps_its_identity(self):
        """The options of a second instance made by hand, pasted over the defaults."""
        old = {"instance_id": "scs_bridge_2", "mqtt_base_topic": "scs_bridge_2",
               "devices_file": "/config/devices_haus2.yaml", "name_prefix": "Haus 2"}
        with self.assertNoLogs(settings_module._LOGGER, "WARNING"):
            moved = load(SECOND, **old)
        self.assertEqual((moved.instance_id, moved.mqtt.base_topic, moved.devices_file,
                          moved.name_prefix), tuple(old.values()))


class TestTexts(unittest.TestCase):
    def test_both_manuals_name_the_defaults_as_they_are(self):
        first, second = load(FIRST), manifest(SECOND)["options"]
        rows = {
            "instance_id": (first.instance_id, second["instance_id"]),
            "mqtt_base_topic": (first.mqtt.base_topic, second["mqtt_base_topic"]),
            "devices_file": (first.devices_file, second["devices_file"]),
        }
        for folder in (FIRST, SECOND):
            for option, (one, other) in rows.items():
                with self.subTest(folder=folder, option=option):
                    self.assertIn(f"| `{option}` | `{one}` | `{other}` |", read(folder, "DOCS.md"))

    def test_the_second_app_names_itself_correctly(self):
        config = manifest(SECOND)
        for name in ("DOCS.md", "README.md"):
            self.assertTrue(read(SECOND, name).startswith(f"# {config['name']}"), name)
        docs = read(SECOND, "DOCS.md")
        self.assertIn(REPOSITORY + config["slug"], docs)
        self.assertIn(f"**{config['panel_title']}**", docs)
        self.assertIn(f"**{config['name']}**", read(FIRST, "DOCS.md"))
        for message in ("No gateway host configured", "gateway link is up"):
            self.assertIn(message, docs)

    def test_the_chapters_the_texts_point_to_exist(self):
        first, second = read(FIRST, "DOCS.md"), read(SECOND, "DOCS.md")
        self.assertRegex(second, r"(?m)^## 3\. Umzug von einer lokalen Kopie$")
        self.assertRegex(first, r"(?m)^## 6\. Zweite Anlage: Second Instance$")
        self.assertRegex(first, r"(?m)^### 6\.4 Dritte Anlage: lokale Kopie$")
        for text, folder in ((first, SECOND), (second, FIRST)):
            self.assertIn("https://github.com/Electix05/myhome-scs-bridge/blob/main/"
                          f"{folder}/DOCS.md", text)

    def test_no_option_text_names_a_default_of_the_first_app(self):
        for language in ("de", "en"):
            with self.subTest(language=language):
                texts = yaml.safe_load(read(SECOND, f"translations/{language}.yaml"))
                described = texts["configuration"]
                self.assertEqual(set(described), set(manifest(SECOND)["schema"]))
                whole = " ".join(entry["description"] for entry in described.values())
                self.assertIn(manifest(SECOND)["options"]["mqtt_base_topic"],
                              described["mqtt_base_topic"]["description"])
                # The one place left explains which text an id must not contain.
                self.assertEqual(re.findall(r"\b\w*scs_bridge\w*", whole), ["myhome_scs_bridge"])


if __name__ == "__main__":
    unittest.main()
