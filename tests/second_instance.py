"""Writes the second app of this repository, the folder myhome_scs_second_instance.

Home Assistant installs an app of a repository only once.  Two MyHome installations on
one Home Assistant need the bridge twice, so the repository offers it a second time: the
same program under a name of its own, with the options that keep two instances apart
already filled in.

Home Assistant builds an app from the app's own folder and sees nothing outside of it, so
that folder has to hold the whole program once more.  Nobody edits the copy by hand.
After a change in myhome_scs_mqtt this writes it anew:

    python3 -m tests.second_instance

tests/test_second_instance.py fails as long as the two folders are out of step.
"""

from __future__ import annotations

import os
import sys

from .test_repository import PROJECT_DIR, published_files

FIRST = "myhome_scs_mqtt"
SECOND = "myhome_scs_second_instance"

# These describe the second app and are written by hand, right in its folder.
OWN_FILES = {"DOCS.md", "README.md", "icon.png", "logo.png"}
# Only makes the first folder a package for the tests; the image does not need it.
LEFT_OUT = {"__init__.py"}

# Not "scs_bridge_2", which DOCS.md suggested for a copy made by hand: with the id of a
# copy that is still installed, the first start would take the copy's devices for
# leftovers.  And "scs_bridge" + "_2_25_4_10" (a shutter of the first app) would be
# "scs_bridge_2" + "_25_4_10" (a contact of the second one).
INSTANCE_ID = "scs_second_instance"
DEVICES_FILE = "/config/devices_second_instance.yaml"

# What reads differently in the second app: file -> (text of the first, text of the second).
# Each text has to be there exactly once, so a change in the first app cannot slip past.
CHANGES: dict[str, tuple[tuple[str, str], ...]] = {
    "config.yaml": (
        ("name: MyHome SCS Bridge\n",
         "# Written by tests/second_instance.py from myhome_scs_mqtt/config.yaml - edit it there.\n"
         "name: MyHome SCS Bridge Second Instance\n"),
        ("slug: myhome_scs_bridge\n", "slug: myhome_scs_bridge_second_instance\n"),
        ("  BTicino/Legrand MyHome SCS über OpenWebNet in Home Assistant einbinden -\n"
         "  per MQTT Discovery, ohne Cloud\n",
         "  Für eine zweite BTicino/Legrand-MyHome-Anlage am selben Home Assistant -\n"
         "  dieselbe App noch einmal, mit eigener Kennung\n"),
        ("panel_icon: mdi:home-lightning-bolt-outline\n", "panel_icon: mdi:home-floor-2\n"),
        ("panel_title: MyHome SCS Bridge\n", "panel_title: MyHome Second Instance\n"),
        ("# /config inside the add-on = /addon_configs/<prefix>_myhome_scs_bridge on the host:\n",
         "# /config inside the add-on = /addon_configs/<prefix>_myhome_scs_bridge_second_instance"
         " on the host:\n"),
        ("  log_level: info\n",
         "  log_level: info\n"
         "  # What keeps the two apps apart: never the values of the first one.\n"
         f"  instance_id: {INSTANCE_ID}\n"
         f"  mqtt_base_topic: {INSTANCE_ID}\n"
         f"  devices_file: {DEVICES_FILE}\n"
         "  # Empty, but in the main list: with two installations it is worth a thought.\n"
         '  name_prefix: ""\n'),
    ),
    "translations/de.yaml": (
        ("(Standard scs_bridge)", f"(Standard {INSTANCE_ID})"),
        (" Zweite Anlage = eigene Datei, z. B. /config/devices_haus2.yaml.", ""),
        ("Nur ändern, wenn das Add-on mehrfach läuft (eine Instanz je MyHome-Anlage).",
         "Hält diese App und die erste auseinander und passt so. Nur ändern, wenn eine bisher "
         "lokal installierte zweite Instanz hierher umzieht – dann deren Kennung, Basis-Topic "
         "und Gerätedatei übernehmen (siehe Dokumentation)."),
        (" Bei einer zweiten Instanz zusammen mit Basis-Topic und Gerätedatei umstellen "
         "(siehe Dokumentation).", ""),
        ("Praktisch bei zwei Anlagen in einem Home Assistant.",
         "Mit Präfix sind auch die Diagnose-Geräte der beiden Apps zu unterscheiden."),
    ),
    "translations/en.yaml": (
        ("(default scs_bridge)", f"(default {INSTANCE_ID})"),
        (" A second installation needs a file of its own, e.g. /config/devices_haus2.yaml.", ""),
        ("Only change this when the add-on runs more than once (one instance per MyHome "
         "installation).",
         "Keeps this app and the first one apart and is fine as it is. Only change it when a "
         "second instance that was installed locally moves here - then take over its instance "
         "id, base topic and device file (see documentation)."),
        (" For a second instance change it together with the base topic and the device file "
         "(see documentation).", ""),
        ("Handy with two installations in one Home Assistant.",
         "With a prefix the diagnostic devices of the two apps can be told apart as well."),
    ),
}


def changed(name: str, text: str) -> str:
    """``text`` of the first app the way the second one has it."""
    for old, new in CHANGES.get(name, ()):
        found = text.count(old)
        if found != 1:
            raise ValueError(f"{FIRST}/{name} has this text {found} times instead of once - "
                             f"adjust CHANGES in tests/second_instance.py: {old!r}")
        text = text.replace(old, new)
    return text


def _files_of(folder: str) -> dict[str, str]:
    """What git takes of ``folder``: name inside it -> path on this machine."""
    files = {}
    for path in published_files():
        top, _, name = path.replace(os.sep, "/").partition("/")
        if top == folder and name:
            files[name] = os.path.join(PROJECT_DIR, path)
    return files


def _read(path: str) -> tuple[bytes, bool]:
    """Content of a file and whether it is executable."""
    with open(path, "rb") as handle:
        return handle.read(), bool(os.stat(path).st_mode & 0o111)


def wanted() -> dict[str, tuple[bytes, bool]]:
    """What the second folder has to hold, apart from OWN_FILES."""
    files = {}
    for name, path in _files_of(FIRST).items():
        if name in OWN_FILES or name in LEFT_OUT:
            continue
        content, executable = _read(path)
        if name in CHANGES:
            content = changed(name, content.decode("utf-8")).encode("utf-8")
        files[name] = (content, executable)
    return files


def present() -> dict[str, tuple[bytes, bool]]:
    """What the second folder holds right now, apart from OWN_FILES."""
    return {name: _read(path) for name, path in _files_of(SECOND).items()
            if name not in OWN_FILES}


def out_of_step(have: dict[str, tuple[bytes, bool]],
                want: dict[str, tuple[bytes, bool]]) -> dict[str, str]:
    """Every file that is not what it should be: name -> what is wrong with it."""
    problems = {name: "missing" for name in want.keys() - have.keys()}
    problems.update({name: "not in the first app" for name in have.keys() - want.keys()})
    for name in want.keys() & have.keys():
        if have[name][0] != want[name][0]:
            problems[name] = "different content"
        elif have[name][1] != want[name][1]:
            problems[name] = "executable" if have[name][1] else "not executable"
    return dict(sorted(problems.items()))


def main() -> int:
    want = wanted()
    problems = out_of_step(present(), want)
    for name, problem in problems.items():
        path = os.path.join(PROJECT_DIR, SECOND, *name.split("/"))
        if name not in want:
            os.remove(path)
        else:
            content, executable = want[name]
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(content)
            os.chmod(path, 0o755 if executable else 0o644)
        print(f"{SECOND}/{name}: was {problem}")
    print(f"{len(want)} files in step, {len(problems)} of them written or removed just now")
    return 0


if __name__ == "__main__":
    sys.exit(main())
