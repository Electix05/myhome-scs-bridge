"""What a device is doing right now, in a few words for the web interface.

The page shows it next to every row: whoever stands in front of a cabinet with
forty addresses wants to see which of them just went on.  Nothing in here
changes an entity - it only reads what the device types keep anyway, so the
protocol code stays as it is.
"""

from __future__ import annotations

from typing import Any

from ..devices.base import Entity
from ..devices.climate import CENTRAL_UNIT, Climate, ThermoActuator
from ..devices.cover import Cover
from ..devices.events import CONTACT_PREFIX, DryContact
from ..devices.light import Light, Switch
from ..devices.lightmgmt import BmseSensor
from ..devices.sensors import EnergyMeter

# Sections whose devices can be switched by hand from the page to find out
# which lamp an address belongs to.  Lights and plain actuators only: nothing
# that moves (shutters) or regulates (heating) is switched "just to see".
TESTABLE = (Light.section, Switch.section)

SILENCED = "stillgelegt"
_COVER_STATES = {"open": "offen", "closed": "geschlossen", "opening": "öffnet",
                 "closing": "schließt"}


def row_key(section: str, item: dict[str, Any]) -> str:
    """``section|address`` - what a row is called between page and add-on.

    Actuator 1 of zone 8 and actuator 1 of zone 9 are both written "1", and so
    are contact 1 and IR interface 1.  There the rest of the bus address belongs
    to the name, or one row would show - and hide - the device of the other.
    The page names its rows by the same rule (``key`` in index.html).
    """
    where = str(item.get("where") or "")
    if section == ThermoActuator.section:
        where = f"{str(item.get('zone') or '').strip() or CENTRAL_UNIT}#{where}"
    elif section == DryContact.section:
        prefix = str(item.get("bus_prefix") or CONTACT_PREFIX)
        if prefix != CONTACT_PREFIX:
            where = f"{prefix}#{where}"
    return f"{section}|{where}"


def device_key(entity: Entity) -> str:
    """What the page calls the row of this entity."""
    return row_key(entity.section, entity.to_config())


def _reported(entity: Entity) -> bool:
    """Contacts, shutters and heating actuators note themselves whether a state
    arrived: a frame that carried none (a request passing by) is no report."""
    return bool(getattr(entity, "_known", entity.heard))


def state_text(entity: Entity) -> str:
    """The state of a device in a few words; "" when nothing is known yet."""
    if entity.silenced:
        return SILENCED
    if isinstance(entity, Light):
        if not entity.heard:
            return ""
        if not entity.is_on:
            return "aus"
        return f"an · {round(entity.brightness * 100 / 255)} %" if entity.dimmer else "an"
    if isinstance(entity, Switch):
        if not entity.heard:
            return ""
        return "an" if entity.is_on else "aus"
    if isinstance(entity, Cover):
        if not _reported(entity):
            return ""
        text = _COVER_STATES.get(entity.state, entity.state)
        # No number while it travels: the position is only fetched when the
        # motor stops, what is at hand until then is where it started from.
        if entity.reports_position and entity.state in ("open", "closed"):
            text += f" · {int(round(entity.position))} %"
        return text
    if isinstance(entity, Climate):
        if entity.current_temperature is None:
            return ""
        text = f"{entity.current_temperature:.1f} °C"
        if entity.heard:
            text += " · aus" if entity.mode == "off" else f" · Soll {entity.setpoint:.1f} °C"
        return text
    if isinstance(entity, EnergyMeter):
        return "" if entity.power is None else f"{entity.power} W"
    if isinstance(entity, DryContact):
        if not entity.configured:
            return "nicht zugeordnet"
        if not _reported(entity):
            return ""
        return "ausgelöst" if entity.is_on else "in Ruhe"
    if isinstance(entity, BmseSensor):
        parts = []
        if entity.lux is not None:
            parts.append(f"{entity.lux} lx")
        if entity.with_motion and entity.heard:
            parts.append("Bewegung" if entity.motion else "frei")
        return " · ".join(parts)
    if isinstance(entity, ThermoActuator):
        if not _reported(entity):
            return ""
        return "läuft" if entity.is_on else "steht"
    return ""
