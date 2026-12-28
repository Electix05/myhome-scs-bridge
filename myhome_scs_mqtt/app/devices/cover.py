"""WHO=2 - automation: roller shutters, blinds and awnings.

Measured on real hardware (WISSEN.md "Rollläden" and "Wenn viele Rollläden
zugleich fahren"):

* Dimension 10 carries ``<state>*<position>*<priority>*<info>``; state 10 =
  stopped, 11 = moving up, 12 = moving down; position 0 = closed.
* The gateway never reports a position by itself - it only answers requests.
  A travel somebody started with open or close is therefore not watched second
  by second: "opening" is all there is to say until the motor stops, and then
  one request fetches where it stopped (see TRACKING_CHECK).
* A position command is accepted in exactly one form,
  ``*#2*<where>*#11#001#1*<value>##`` with the value *without* leading zeros,
  and the actuator then announces its arrival unasked.
* An acknowledgement proves nothing: one address acknowledged the frame and did
  not move.  If no movement is reported within NATIVE_GRACE seconds, the closed
  loop (start the motor, poll the position, stop on target) takes over.
* Once the actuator has set off it carries the order out itself.  Whoever stops
  it then - the wall switch included - has the last word.
* Reporting a position and accepting a position command are two different
  abilities and are handled separately.  A basic actuator has neither: with a
  travel time it is driven by the clock, and at once.
* An end position costs one frame: the actuator stops there by itself.
* Slats turn only while the blind stands.  Ordered during a travel - a scene
  orders both at once - they wait for its end.  How far they turn is a matter of
  time, counted from the moment the motor's start goes out.
* While more than four frames are queued, a missing answer must never count as
  a stalled drive: the question may still be waiting.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Callable, Mapping

from ..own import messages as msg
from ..own.session import Impulse
from .base import Cancellable, Context, Discovery, Entity, device_class, is_number

_LOGGER = logging.getLogger(__name__)

WHAT_STOP = "0"
WHAT_UP = "1"
WHAT_DOWN = "2"
# Basic actuators use WHAT 0/1/2; dimension 10 reports 10/11/12 instead.
STOP_CODES = (WHAT_STOP, "10")
UP_CODES = (WHAT_UP, "11")
DOWN_CODES = (WHAT_DOWN, "12")

DIM_SHUTTER_STATUS = "10"
# "Move to level" - the one form of five plausible ones that is accepted.
DIM_GOTO = "11#001#1"

# How long an actuator may stay silent after the command before the closed loop
# takes over - counted from the moment the frame left the queue, not from when
# it was queued.  NATIVE_LIMIT is the outer bound for a queue that never empties.
NATIVE_GRACE = 3.0
NATIVE_LIMIT = 30.0

# Closed loop positioning.  One or two percent of overshoot are normal.
POSITION_TOLERANCE = 1
# Nobody saw a drive for BLIND seconds, and then it is OVERSHOOT percent past its
# target: the bus was busy, or the stored position it set off from was wrong.
# Then it comes back, once.  Less is what a fast motor and one look a second
# explain.
BLIND = 3.0
OVERSHOOT = 10
STALL_TIMEOUT = 10.0
DRIVE_TIMEOUT = 180.0
PENDING_TIMEOUT = 3.0
# An order that is overtaken this soon may be about to begin all the same.
JUST_ORDERED = 1.5
# This soon after a start frame, "it stands" is an answer from before the start.  Or
# the gateway has only repeated our command, and the motor is still to set off.
# Unless it names another position than the one it set off from: that is news.
JUST_BEGUN = 2.0
# And a start frame this soon after an order may be from before it: a central button
# starts all shutters at once, but their frames come in one after the other, and an
# actuator asked to turn round pauses first.
START_DELAY = 1.0
# A drive that had set off and gets no closer for this long was ended by
# somebody else.  One answer alone proves nothing: it may be older than the
# start of the motor, and a shutter given up while it moves runs to the end.
LEFT_AFTER = 3.0
# Above this many queued frames a position poll is skipped for one tick.
MAX_QUEUE_FOR_POLLING = 4

# Venetian blinds have no slat command on SCS: a short motor impulse turns
# them, a full turn takes about a second.
TILT_STEP_MIN = 0.1
TILT_SETTLE = 0.6
# How often the start or the stop of an impulse is repeated that a busy gateway
# has refused: 0.2 seconds later, then every time after twice the pause.
TILT_REPEATS = 5
TILT_AGAIN = 0.1
# How often the stop is repeated while nothing says that the motor stands.
TILT_STOPS = 3
# Some gateways repeat a command the moment they pass it on.  What the actuator
# itself says about it may come this much later.  And so may an answer from before
# a stop frame.
LATE_WORD = 0.25
# This far from where it was sent, somebody else ended the travel the slats
# were waiting for.
ELSEWHERE = 10
# Asked to turn round, an actuator stops first and sets off again a moment later.
# So after a stop the slats wait a little longer: started within that moment, their
# impulse would take the travel somebody has just ordered at the wall switch - or a
# wind guard has - for its own, and stop it.
TURN_PAUSE = 2.0
# No travel takes longer than this: by then its stop frame got lost.
TRACKING_TIMEOUT = 180.0
# A plain open or close is not polled while it runs - the stop arrives as a
# frame of its own, and the position is asked for once then.  Should that frame
# get lost, the shutter would stay "opening" until the next refresh round; one
# look every TRACKING_CHECK seconds catches that at the price of a frame or two
# per travel instead of one per second.
TRACKING_CHECK = 30.0
# How often the position is asked for again when the answer after a stop does
# not come.  A busy gateway refuses for a while and not just once, so every
# pause is twice as long as the one before: 3, 6, 12 and 24 seconds.
FINAL_RETRIES = 4
# A stop frame this soon after a position belongs to it and tells nothing new.
JUST_TOLD = 2.0
# Any other one, of a shutter at rest: nobody saw its travel begin - or somebody
# else on the bus keeps asking how it is.  One look in this time will do.
UNSEEN_PAUSE = 300.0

POSITION_CONTROLS = ("auto", "native", "software", "off")

STATE_OPEN = "open"
STATE_CLOSED = "closed"
STATE_OPENING = "opening"
STATE_CLOSING = "closing"


def _parse_percent(payload: str) -> int | None:
    """'40', '40.0' -> 40, clamped to 0..100; None for anything else."""
    try:
        value = float(payload)
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    return max(0, min(100, int(value)))


class Cover(Entity):
    who = msg.WHO_AUTOMATION
    component = "cover"
    topic_group = "cover"
    section = "covers"
    default_name = "Rollladen"
    model = "Rollladenaktor"
    needs_tick = True

    def __init__(self, context: Context, config: dict[str, Any]) -> None:
        super().__init__(context, config)
        # Reporting and accepting turned out to go together on the measured
        # hardware, so the position command is the normal way; "advanced:
        # false" or "position_control: software" force the closed loop.
        self.accepts_position = bool(config.get("advanced", True))
        self.invert_position = bool(config.get("invert_position"))
        self.travel_time = float(config.get("travel_time") or 0)
        self.device_class = device_class(
            self.component, config.get("device_class", "shutter"), config.get("name", "")
        )
        self.state = STATE_OPEN
        self.position: float = 100 if not self.travel_time else 50
        self.reports_position = bool(self.travel_time > 0 or config.get("position_feedback"))
        self._native_target: int | None = None
        # The shutter was on its way already when the position was ordered.
        self._native_under_way = False
        # The last order to the motor: when it was given, and since when there
        # has been no sign of it (see NATIVE_GRACE).
        self._ordered_at = 0.0
        self._silent_since = 0.0
        # The start frames of our orders that are still to come: the direction
        # of each, or 0 where that is not known.
        self._starts_due: list[int] = []
        # When a start frame was heard last (see JUST_BEGUN), and where it stood
        # before.  None: nobody knows.
        self._begun_at = -math.inf
        self._begun_from: float | None = None
        # The position asked for last, and those before it the shutter may
        # still be on its way to.  Once it stands, both are history.
        self._wanted: int | None = None
        self._overtaken: set[int] = set()
        self._moving_since = 0.0
        self._moving_dir = 0
        # Since when the motor runs and which way, by the frames alone - the
        # estimate of a travel time may well be ahead of them.
        self._motor_since: float | None = None
        self._motor_dir = 0
        # When it was last heard to stop (see TURN_PAUSE), and whether it may set off
        # again at once (see _heard_to_stop).
        self._halted_at = -math.inf
        self._only_a_pause = False
        self._target: int | None = None
        self._target_dir = 0
        self._target_started = 0.0
        self._last_progress = 0.0
        # The drive has set off; how far it still has to go, and since when it
        # has come no closer (None while it does).
        self._target_under_way = False
        self._to_go = 0.0
        self._stuck_since: float | None = None
        # It has come back once already (see OVERSHOOT).
        self._came_back = False
        # Somebody at the wall switch has been there since it was ordered.
        self._overruled = False
        self._pending_target: int | None = None
        self._pending_since = 0.0
        self._tracking = False
        self._tracking_since = 0.0
        self._tracking_asked = 0.0
        # True once a travel or a position was reported.  Before that "open" is
        # only what the entity was created with, and is not published.
        self._known = False
        # True once the actuator itself said where it is (see _can_tell), and
        # when it did so last.
        self._answered = False
        self._told_at = -math.inf
        # A refresh round has asked it where it is.
        self._polled = False
        # When a stop frame without a travel was last looked into.
        self._unseen_at = -math.inf
        # While the answer to the one request after a stop is still out: when
        # that was asked, how often, and how often it may be.
        self._final_asked: float | None = None
        self._final_tries = 0
        self._final_patience = FINAL_RETRIES
        # Slat control for venetian blinds, opt-in via "tilt_time".
        self.tilt_time = float(config.get("tilt_time") or 0)
        self.tilt = int(config.get("tilt_start", 50))
        # While the blind is driven: how the slats stood before, and since when
        # they turn.  None: nobody saw it begin, or it is over.
        self._tilt_before = self.tilt
        self._turning_since: float | None = None
        self._tilting = False
        self._tilt_jobs: list[Cancellable] = []
        # The impulse whose start has not gone out yet - and when the stop of the
        # one that has is due.
        self._impulse: Impulse | None = None
        self._stop_due = 0.0
        # Which way it turns them.
        self._tilt_dir = 0
        # Whether the motor was heard to stand after it: None before it was
        # heard to start.  How often it was told once more to stop, and how often
        # the gateway has refused the start - or the stop, once it runs.
        self._impulse_over: bool | None = None
        self._over_at = -math.inf
        self._stops = 0
        self._refused = 0
        # What waits for the other: slats for the end of a travel, a position
        # for the end of the impulse.
        self._tilt_waiting: int | None = None
        self._position_waiting: int | None = None
        mode = str(config.get("position_control", "auto")).lower()
        self._position_control = mode if mode in POSITION_CONTROLS else "auto"

    @property
    def supports_tilt(self) -> bool:
        return self.tilt_time > 0

    @property
    def can_set_position(self) -> bool:
        """Whether Home Assistant should offer a position slider."""
        if self._position_control == "off":
            return False
        if self._position_control == "native":
            return True
        return self.reports_position or self.travel_time > 0

    @property
    def _twitching(self) -> bool:
        """A slat impulse of ours is under way: what the motor says now is about it.

        As long as its start waits for the bus, or once somebody else has set
        the blind in motion, it is not.
        """
        return self._tilting and self._impulse is None and not self._moving_dir

    @property
    def _can_tell(self) -> bool:
        """Whether the actuator itself knows where it is - only then it is asked.

        ``reports_position`` holds for an estimate as well: with a travel time
        the percentage comes from the clock, and the actuator behind it usually
        is a basic one that refuses the question.  There only an answer counts.
        """
        return self.reports_position and (self._answered or self.travel_time <= 0)

    @property
    def _by_the_clock(self) -> bool:
        """Whether the travel time is all there is to go by.

        Such an actuator refuses the position command as well as the question
        where it is.  Trying both first cost eight seconds, every time.
        """
        return self.travel_time > 0 and not self._answered

    def to_config(self) -> dict[str, Any]:
        config = super().to_config()
        if self.tilt_time:
            config["tilt_time"] = self.tilt_time
        if self._position_control != "auto":
            config["position_control"] = self._position_control
        if self.reports_position and not self.travel_time:
            # Remember it: after a restart there is no scan to find it again.
            config["position_feedback"] = True
        if not self.accepts_position:
            config["advanced"] = False
        if self.travel_time:
            config["travel_time"] = self.travel_time
        if self.invert_position:
            config["invert_position"] = True
        return config

    # ------------------------------------------------------------- discovery

    @property
    def position_topic(self) -> str:
        return self.topic_root + "/position"

    @property
    def set_position_topic(self) -> str:
        return self.topic_root + "/position/set"

    @property
    def tilt_topic(self) -> str:
        return self.topic_root + "/tilt"

    @property
    def set_tilt_topic(self) -> str:
        return self.topic_root + "/tilt/set"

    def discovery(self) -> list[Discovery]:
        payload = self.base_payload()
        payload.update(
            {
                "state_topic": self.state_topic,
                "command_topic": self.command_topic,
                "payload_open": "OPEN",
                "payload_close": "CLOSE",
                "payload_stop": "STOP",
                "state_open": STATE_OPEN,
                "state_opening": STATE_OPENING,
                "state_closed": STATE_CLOSED,
                "state_closing": STATE_CLOSING,
                "optimistic": False,
            }
        )
        if self.device_class:
            payload["device_class"] = self.device_class
        if self.reports_position or self.can_set_position:
            payload.update({"position_topic": self.position_topic,
                            "position_open": 100, "position_closed": 0})
            if self.can_set_position:
                payload["set_position_topic"] = self.set_position_topic
        if self.supports_tilt:
            payload.update(
                {
                    "tilt_command_topic": self.set_tilt_topic,
                    "tilt_status_topic": self.tilt_topic,
                    "tilt_min": 0,
                    "tilt_max": 100,
                    "tilt_optimistic": False,
                }
            )
        return [(self.component, self.object_id, payload)]

    def subscriptions(self) -> tuple[str, ...]:
        # Always listen: whether the slider is offered can change at runtime,
        # and a subscription nobody publishes to costs nothing.
        return (self.command_topic, self.set_position_topic, self.set_tilt_topic)

    def poll_frames(self) -> tuple[str, ...]:
        # Dimension 10 also re-detects position feedback after a restart; a
        # basic actuator simply refuses it.  The plain question goes first
        # there: only the first refusal of a round counts against the address,
        # and this one every actuator answers.
        status = self._status_request()
        self._polled = True
        if self._can_tell:
            return (status,)
        return (msg.status_request(self.who, self.where), status)

    def followup_frames(self) -> tuple[str, ...]:
        return () if self.reports_position else (self._status_request(),)

    def _status_request(self) -> str:
        return msg.dimension_request(self.who, self.where, DIM_SHUTTER_STATUS)

    def _how_is_it(self) -> str:
        """Where it is - or, to one that cannot tell, whether it moves."""
        return (self._status_request() if self._can_tell
                else msg.status_request(self.who, self.where))

    def recall(self, stored: Mapping[str, str]) -> None:
        """Go on from what the last run left behind.

        Whoever can tell where it is gets asked anyway.  A basic actuator is
        not: a travel that ended while the add-on was away has no stop frame,
        and Home Assistant would show "closing" for good.  With a travel time
        the clock alone knows the position, and it would start in the middle.
        """
        tilt = _parse_percent(stored.get(self.tilt_topic, ""))
        if tilt is not None:
            self.tilt = tilt
        state = stored.get(self.state_topic)
        moving = state in (STATE_OPENING, STATE_CLOSING)
        if not moving and (self._can_tell or state not in (STATE_OPEN, STATE_CLOSED)):
            return
        self._known = True
        self.state = state
        if self._can_tell:
            self._final_asked = self.ctx.now()
            return
        upwards = state in (STATE_OPEN, STATE_OPENING)
        position = _parse_percent(stored.get(self.position_topic, ""))
        if moving or position is None:
            # What became of that travel nobody saw.  As ever without feedback,
            # a full one is assumed.
            position = 100 if upwards else 0
        self.position = position
        if not moving:
            self.state = self._resting_state()
        else:
            self._moving_dir = 1 if upwards else -1
            self._moving_since = self._tracking_since = self.ctx.now()
            self._tracking = True

    # --------------------------------------------------------------- MQTT in

    def on_command(self, topic: str, payload: str) -> None:
        payload = payload.strip()
        if topic == self.set_tilt_topic:
            # Home Assistant sends the stop button of the slat row here, not to
            # the command topic.  Throwing it away left the motor running.
            if payload.upper() == "STOP":
                self.on_command(self.command_topic, "STOP")
                return
            tilt = _parse_percent(payload)
            if tilt is None:
                _LOGGER.warning("%s: not a tilt angle: %s", self.name, payload)
                return
            self.set_tilt(tilt)
            return
        if topic == self.set_position_topic:
            target = _parse_percent(payload)
            if target is None:
                _LOGGER.warning("%s: not a position: %s", self.name, payload)
                return
            self.set_position(target)
            return

        command = payload.upper()
        if command not in ("OPEN", "CLOSE", "STOP"):
            _LOGGER.warning("%s: unknown cover command %s", self.name, payload)
            return
        if command != "STOP":
            self._overtake()
        self._clear_drive()          # a manual command overrides a drive
        running = self._impulse_running()
        self._cancel_tilt()          # ... and a slat impulse that is still running
        if command == "STOP":
            self._new_order(None)
            self.send(msg.command(self.who, WHAT_STOP, self.where))
            return
        upwards = command == "OPEN"
        self._new_order(100 if upwards else 0)
        self._start_motor(upwards, self.send)
        if running == (1 if upwards else -1):
            # The motor runs that way already, and does not say so once more.
            self._motor_since = self._turning_since
            self._apply_movement(WHAT_UP if upwards else WHAT_DOWN)
            self.publish_state()
        elif running:
            # The other way: it has to stop first (see _was_due).
            self._motor_since = self._turning_since

    def _overtake(self) -> None:
        """What has been ordered last is history - but it may be about to begin.

        Then its start frame is still to come, and is not the wall switch's.
        """
        if self._tilting:
            if self._impulse_over is None:
                self._starts_due.append(self._tilt_dir)
        elif (self._native_target is not None and not self._native_under_way
              and self.ctx.now() - self._silent_since < JUST_ORDERED):
            self._starts_due.append(0)

    def _new_order(self, target: int | None) -> None:
        """What is wanted from now on.  Whether the shutter hears it is open."""
        if self._wanted is not None:
            self._overtaken.add(self._wanted)
        self._wanted = target

    def _start_motor(self, upwards: bool, send: Callable[[str], None]) -> None:
        """Up or down; the start frame of this command is still to come."""
        self._starts_due.append(1 if upwards else -1)
        self._ordered_at = self._silent_since = self.ctx.now()
        send(msg.command(self.who, WHAT_UP if upwards else WHAT_DOWN, self.where))

    def set_position(self, target: int) -> None:
        """Move to a position - natively if the actuator can, otherwise by hand."""
        target = max(0, min(100, int(target)))
        if self._tilting:
            # The stop at the end of the impulse would end this travel as well.
            self._position_waiting = target
            return
        self._new_order(target)

        if self.accepts_position and (
                self._position_control == "native"
                or self._position_control != "software" and not self._by_the_clock):
            value = 100 - target if self.invert_position else target
            self._overtake()
            self._clear_drive()
            self._native_target = target
            # One that cannot tell where it is cannot be asked either whether
            # it is still moving: there the start frame has to do.
            self._native_under_way = self._moving_dir != 0 and not self._can_tell
            self._ordered_at = self._silent_since = self.ctx.now()
            # str(int) never has leading zeros - the measured form needs that.
            self.send(msg.dimension_write(self.who, self.where, DIM_GOTO, str(value)))
            if self._moving_dir and self._can_tell:
                # "Moving" may be a stop frame that got lost.  Unasked, the
                # order would lie around until somebody looks, and the shutter
                # would set off minutes later, out of the blue.
                self._tracking_asked = self.ctx.now()
                self.ask(self._status_request())
            return

        if self._by_the_clock:
            self._integrate(self.ctx.now())
            self._begin_drive(target, from_memory=True)
            return

        # The end positions need no supervision: one frame, the actuator stops.
        if target >= 100 - POSITION_TOLERANCE or target <= POSITION_TOLERANCE:
            self._clear_drive()
            self._start_motor(target > POSITION_TOLERANCE, self.send)
            return

        # Which way to go depends on where the shutter is *now*.  A stored
        # value can be minutes old - so ask first and start on the answer.
        self._pending_target = target
        self._pending_since = self.ctx.now()
        self.ask(self._status_request())

    def set_tilt(self, target: int) -> None:
        """Turn the slats - now, or as soon as the blind stands.

        The impulse ends with a stop.  During a travel that would be the end of
        it, wherever the blind is - and a scene orders position and slats in one
        breath: the travel was over before it had begun.
        """
        if not self.supports_tilt:
            _LOGGER.warning("%s: no tilt_time configured", self.name)
            return
        target = max(0, min(100, target))
        if not self._under_way() or self._halted_on_its_way():
            # The travel is over, whoever ended it: this angle is for here.
            self._wanted = None
        if self._busy():
            self._tilt_waiting = target
        else:
            self._tilt_waiting = None       # an older one that has not had its turn
            self._turn_slats(target)

    def _under_way(self) -> bool:
        """It moves, or an order for it is still on its way.

        No travel takes longer than TRACKING_TIMEOUT: by then its stop frame
        got lost, and that must not keep the slats from turning for good.
        """
        return (bool(self._starts_due)
                or (self._motor_since is not None
                    and self.ctx.now() - self._motor_since < TRACKING_TIMEOUT)
                or any(waiting is not None for waiting in (
                    self._native_target, self._pending_target, self._target)))

    def _halted_on_its_way(self) -> bool:
        """Our drive has ended before its target, with nothing of ours still to come."""
        return (self._target is not None and not self._moving_dir
                and not self._starts_due and self._pending_target is None)

    def _busy(self) -> bool:
        """No moment for the slats: it is under way, or may be again at once."""
        return (self._tilting or self._under_way() or self._final_asked is not None
                or self.ctx.now() - self._halted_at < TURN_PAUSE)

    def _slats_after_travel(self) -> None:
        """Turn the slats that wait - unless somebody else ended the travel."""
        target, self._tilt_waiting = self._tilt_waiting, None
        if (self._can_tell and self._wanted is not None
                and abs(self.position - self._wanted) > ELSEWHERE):
            _LOGGER.debug("%s: ended at %d%% on the way to %d%% - the slats stay as they are",
                          self.name, self.position, self._wanted)
            return
        self._turn_slats(target)

    def _turn_slats(self, target: int) -> None:
        """A short impulse of the motor.

        Its time counts from the moment the start goes out.  Counted from the
        order it was over before it had begun as soon as the same scene switched
        a few lights - and too long when eight blinds turned at once.
        """
        delta = target - self.tilt
        duration = abs(delta) / 100.0 * self.tilt_time
        if duration < TILT_STEP_MIN:
            self.tilt = target
            self.publish_state()
            return
        frame = msg.command(self.who, WHAT_UP if delta > 0 else WHAT_DOWN, self.where)
        self._tilt_dir = 1 if delta > 0 else -1

        def begun() -> None:
            if self._impulse is not impulse:    # it has been overtaken
                return
            self._impulse = None
            now = self.ctx.now()
            if self._twitching:                 # else somebody at the wall was faster
                # From where they are by now: a tap may have turned them meanwhile.
                self._turning_since, self._motor_dir = now, self._tilt_dir
                self._tilt_before = self.tilt
                self.tilt = max(0, min(100, self.tilt + delta))
            self._stop_due = now + duration
            self._schedule(duration, self._end_tilt)

        def done(result: bool | None) -> None:
            if self._impulse is not impulse:
                refused = (result is False and self._tilting and self._impulse is None
                           and self._impulse_over is None)
                if refused and self._turning_since is not None and not self._moving_dir:
                    self._turning_since, self.tilt = None, self._tilt_before
                self.publish_state()
                if not refused:
                    return                      # it is under way, or overtaken
            # Nothing has turned.  A busy gateway is asked again.  Without a link
            # (None) it has waited as long as every other command: turned a
            # minute later, the slats might follow a hand at the wall switch.
            self._impulse = impulse
            if (result is None or self._moving_dir or self._tilt_waiting is not None
                    or self._position_waiting is not None or not self._once_more(start)):
                self._not_turned()

        def start() -> None:
            if self._moving_dir:                # somebody at the wall was faster
                self._not_turned()
            else:
                self.send_impulse(frame, impulse, done)

        impulse = Impulse(duration, begun)
        # Not busy: if it still seems to move, a stop frame got lost.
        self._moving_dir = 0
        self._motor_since = self._turning_since = None
        self._tilting = True
        self._impulse = impulse
        self._impulse_over = None
        self._stops = self._refused = 0
        _LOGGER.debug("%s: turning the slats to %d%% (%.2fs impulse)",
                      self.name, target, duration)
        start()
        self.publish_state()

    def _once_more(self, job: Callable[[], None]) -> bool:
        """Try it again after a refusal - or say that this was often enough."""
        self._drop_tilt_jobs()
        self._refused += 1
        if self._refused > TILT_REPEATS:
            return False
        self._schedule(TILT_AGAIN * 2 ** self._refused, job)
        return True

    def _not_turned(self) -> None:
        """The impulse has never begun, and nothing will come of it."""
        self._drop_tilt_jobs()
        self._impulse = None
        self._after_tilt()
        self.publish_state()

    def _schedule(self, delay: float, callback) -> None:
        handle = self.ctx.call_later(delay, callback)
        if handle is not None:
            self._tilt_jobs.append(handle)

    def _cancel_tilt(self) -> None:
        """Drop a running impulse, and whatever waits its turn.

        Its scheduled stop belongs to a command that has been overtaken; left
        alone it fires later and halts whatever is running by then, which looks
        exactly like an actuator that ignores its inputs.
        """
        self._drop_tilt_jobs()
        self._impulse = None
        self._tilting = False
        self._tilt_waiting = self._position_waiting = None

    def _drop_tilt_jobs(self) -> None:
        for job in self._tilt_jobs:
            job.cancel()
        self._tilt_jobs = []

    def _impulse_running(self) -> int:
        """The direction of an impulse whose stop is still to come, else 0."""
        if (self._twitching and self._impulse_over is False
                and (self._refused or self.ctx.now() < self._stop_due)):
            return self._motor_dir
        return 0

    def _end_tilt(self) -> None:
        self._tilt_jobs = []
        # An impulse moves the blind a little as well - find out how much.
        self._schedule(TILT_SETTLE, self._after_tilt)
        if self._impulse_over and self._moving_dir == -self._tilt_dir:
            # It had stopped, and somebody at the wall switch has sent it back: a
            # stop now would end that travel.  Not if it runs our way: one stop too
            # many is nothing, one too few takes the blind to the end.
            return
        self.send_now(msg.command(self.who, WHAT_STOP, self.where), self._stop_done)

    def _stop_done(self, result: bool | None) -> None:
        if (result is False and self._twitching and not self._impulse_over
                and not self._once_more(self._end_tilt)):
            self._after_tilt()

    def _after_tilt(self) -> None:
        self._tilt_jobs = []
        if self._impulse_over is False and self._stops < TILT_STOPS:
            # It has set off, and nothing says that it stands: without its stop
            # the blind would run on to the end.
            self._stops += 1
            self.ask(msg.command(self.who, WHAT_STOP, self.where))
            self._schedule(TILT_SETTLE * 2 ** self._stops, self._after_tilt)
            return
        if self._twitching:
            self._turning_since = None
        self._tilting = False
        if self._position_waiting is None:
            self.ask(self._how_is_it())
        else:
            target, self._position_waiting = self._position_waiting, None
            self.set_position(target)

    def _begin_drive(self, target: int, from_memory: bool = False) -> None:
        """Start a closed loop drive using a position we just confirmed.

        ``from_memory``: nobody could, and the stored one has to do.
        """
        current = self.position
        # Next to an end position means the end position: the actuator stops
        # there by itself, so there the last percent can be had as well.
        if target <= POSITION_TOLERANCE:
            target = 0
        elif target >= 100 - POSITION_TOLERANCE:
            target = 100
        at_the_end = target in (0, 100)
        if at_the_end and from_memory:
            pass        # one frame too many is nothing, one too few leaves it open
        elif abs(current - target) <= (0 if at_the_end else POSITION_TOLERANCE):
            if not self._moving_dir and self._target is None:
                self.publish_state()
                return
            if not at_the_end:
                # Passing by at this very moment.  "Already there" would leave
                # the order before this one running.
                self._clear_drive()
                self.ask(msg.command(self.who, WHAT_STOP, self.where))
                return
        now = self.ctx.now()
        upwards = target == 100 or target > current
        self._clear_drive()
        _LOGGER.debug("%s: driving from %d%% to %d%%", self.name, current, target)
        self._start_motor(upwards, self.ask)
        if at_the_end and not self._by_the_clock:
            return
        self._target = target
        self._target_dir = 1 if upwards else -1
        self._target_started = now
        self._last_progress = now
        self._target_under_way = False
        self._to_go = abs(target - current)
        self._stuck_since = None
        if not self._by_the_clock or not self._polled:
            # Else it has been asked, and has not said a word: the stop must
            # not have to wait for an answer that does not come.
            self.ask(self._status_request())

    def _bus_congested(self) -> bool:
        """Skip a position poll when the bus is already busy."""
        if self.ctx.queue_depth() <= MAX_QUEUE_FOR_POLLING:
            return False
        _LOGGER.debug("%s: bus busy, skipping a position poll", self.name)
        return True

    def _clear_drive(self) -> None:
        self._target = None
        self._target_dir = 0
        self._pending_target = None
        self._native_target = None
        self._native_under_way = False
        self._came_back = self._overruled = False

    def _check_target(self, unseen: float = 0.0) -> None:
        """Stop the motor once the requested position is reached.

        Or let go of it: whoever stops the shutter on the way there, or sends
        it the other way, has the last word.  Asking on would end in a stop
        for a travel that has nothing to do with this order any more.
        ``unseen``: for how long nobody knew where it is.
        """
        if self._target is None:
            return
        now = self._last_progress = self.ctx.now()
        to_go = (self._target - self.position) * self._target_dir
        if to_go < -OVERSHOOT and unseen > BLIND and not self._came_back:
            _LOGGER.debug("%s: is at %d%% already - coming back", self.name, self.position)
            self._begin_drive(self._target)
            self._came_back = True
        elif to_go <= POSITION_TOLERANCE:
            _LOGGER.debug("%s: reached %d%%", self.name, self.position)
            if self._target not in (0, 100):        # there it stops by itself
                self.ask(msg.command(self.who, WHAT_STOP, self.where))
            self._target = None
            self._target_dir = 0
        elif self._moving_dir == self._target_dir or to_go < self._to_go:
            self._target_under_way = True
            self._to_go = min(self._to_go, to_go)
            self._stuck_since = None
        elif self._target_under_way:
            if self._stuck_since is None:
                self._stuck_since = now
            elif now - self._stuck_since > LEFT_AFTER:
                self._let_go()

    def _let_go(self) -> None:
        """Somebody else ended the drive: nothing is left to do."""
        _LOGGER.debug("%s: ended at %d%% on the way to %d%% - left there",
                      self.name, self.position, self._target)
        self._clear_drive()

    # ---------------------------------------------------------------- OWN in

    def on_own(self, message: msg.OwnMessage) -> None:
        if message.kind == msg.KIND_NORMAL:
            if message.what in STOP_CODES:
                if self._motor_since is not None:
                    self._heard_to_stop(self.ctx.now())
                if not self._twitching:
                    self._slats_stopped()
                    self._turning_since = None
                    if self._stop_says_nothing():
                        self.publish_state()
                        return
            if self._stopped_without_position(message.what) or self._stopped_unseen(message.what):
                self._ask_where_it_stopped()
            else:
                self._apply_movement(message.what)
        elif (message.kind == msg.KIND_DIMENSION_RESPONSE
              and message.dimension == DIM_SHUTTER_STATUS):
            # An answer to dimension 10 proves the actuator knows where it is.
            self._enable_position_feedback()
            values = message.values
            if values and self._from_before_the_stop(values[0]):
                # What is true now, the question after the stop will tell.
                if self._final_asked is None:
                    self._ask_where_it_stopped()
                return
            told = None
            if len(values) > 1 and is_number(values[1]):
                level = max(0, min(100, int(values[1])))
                told = 100 - level if self.invert_position else level
            if values:
                self._apply_movement(values[0], told)
            if told is not None:
                self.position = told
                now = self.ctx.now()
                unseen, self._told_at = now - self._told_at, now
                self._known = True
                self._final_asked = None
                if (self._native_target is not None and self._moving_dir == 0
                        and abs(self.position - self._native_target) <= POSITION_TOLERANCE):
                    # Arrived.  A halt anywhere else belongs to a change of
                    # direction - an actuator asked to reverse stops first.
                    self._native_target = None
                if self._moving_dir == 0:
                    self.state = self._resting_state()
                if self._pending_target is not None:
                    target, self._pending_target = self._pending_target, None
                    self._begin_drive(target)
                else:
                    self._check_target(unseen)
        else:
            return
        self.publish_state()

    def _stop_says_nothing(self) -> bool:
        """A stop frame that is no end of a travel.

        A second one, while the answer to the first is still out: the position
        at hand is the one from before the travel.  And the answer of a shutter
        at rest that cannot tell where it is - every refresh round asks for it.
        Taking that for a travel that has just ended closed every open shutter
        within five minutes.
        """
        return self._final_asked is not None or not (self._moving_dir or self._can_tell)

    def _stopped_without_position(self, what: str) -> bool:
        """A stop frame for a travel whose end position nobody knows yet.

        A travel is not followed, so when the motor stops the position at hand
        is the one from before it, or from somewhere along the way.  An
        actuator that announces its arrival has said "stopped at 50 %" a tenth
        of a second before the stop frame (measured, WISSEN.md "Rollläden"):
        it counts as standing by then, and nothing is left to ask.  A slat
        impulse is a twitch and is asked about afterwards anyway.
        """
        return what in STOP_CODES and self._moving_dir != 0 and self._can_tell

    def _stopped_unseen(self, what: str) -> bool:
        """A stop frame of a shutter that was not known to move.

        Its start frame got lost, with the link gone for a second for instance:
        "stopped" is the only sign of that travel, and what is known is from
        before it.  Not for one that never said where it is: unanswered, the
        question ends in "a full travel is assumed".
        """
        now = self.ctx.now()
        if (what not in STOP_CODES or self._moving_dir or self._twitching or not self._answered
                or now - self._told_at <= JUST_TOLD or now - self._unseen_at < UNSEEN_PAUSE):
            return False
        self._unseen_at = now
        return True

    def _ask_where_it_stopped(self) -> None:
        """The motor stopped: fetch the position once, then say open or closed.

        Until the answer is here the state stays "opening" or "closing".  The
        old position is no basis for "open" or "closed" - a shutter that has
        just run all the way down would be announced as open at 100 % for the
        blink of an eye, and an automation would take that at its word.
        """
        now = self.ctx.now()
        self._halt(now)
        self._final_asked = now
        self._final_tries = 0
        self.ask(self._status_request())

    def _heard_to_stop(self, now: float) -> None:
        """The motor does not run any more.

        Soon after a start, or after an order has left the queue, that is no end of
        a travel: asked to turn round, an actuator pauses and then sets off.
        """
        self._only_a_pause = now - max(self._begun_at, self._silent_since) <= JUST_BEGUN
        self._motor_since, self._halted_at = None, now

    def _halt(self, now: float) -> None:
        """The motor stands still."""
        if self._motor_since is not None:
            # For now: an answer may be older than the start of the motor.  The
            # stop frame has the last word.
            self._slats_stopped()
            self._heard_to_stop(now)
        self._tracking = False
        self._integrate(now)
        if self._moving_dir:
            # Asked to turn round, an actuator stops first: from here on it has
            # its time to set off the other way.
            self._silent_since = now
        self._moving_dir = 0

    def _enable_position_feedback(self) -> None:
        self._answered = True
        self._final_patience = FINAL_RETRIES
        if self.reports_position:
            return
        self.reports_position = True
        _LOGGER.info("%s reports its position - enabling position control", self.name)
        self.ctx.rediscover(self)

    def _apply_movement(self, what: str, told: int | None = None) -> None:
        """Track a start/stop of the motor and keep the estimate in sync.

        ``told``: the position that came with it.
        """
        now = self.ctx.now()
        if self._twitching and not (self._impulse_over and what in (WHAT_UP, WHAT_DOWN)
                                    and not self._goes_on(what, now)):
            # A tilt impulse is a twitch, not a journey: it must not turn into
            # an "opening" state or start the position tracking.  Once it was heard
            # to stop, the next start is a journey: somebody at the wall switch.
            if self._impulse_over is None:
                # The other way it is not ours: somebody at the wall switch was a
                # moment faster, and ours is still to come - with its stop.
                if what in (UP_CODES if self._tilt_dir > 0 else DOWN_CODES):
                    self._impulse_over = False
                    self._refused = 0
            elif what in STOP_CODES:
                self._impulse_over, self._over_at = True, now
                if self._refused or now < self._stop_due:
                    # The stop came late - or early, from the wall switch.
                    self._slats_stopped()
                self._turning_since = None
            return
        if what in UP_CODES or what in DOWN_CODES:
            # Something is moving - no matter who started it, a wall switch
            # included.  Follow it so the percentage stays live.
            if not self._tracking:
                self._tracking_asked = now
            self._tracking = True
            self._tracking_since = now
            if self._moving_dir != (1 if what in UP_CODES else -1):
                known = not self._moving_dir and self._final_asked is None
                self._begun_from = self.position if known else None
            # Moving again: whatever was asked about the last stop is moot.
            self._final_asked = None
            seen = what in (WHAT_UP, WHAT_DOWN)
            if seen:
                self._begun_at = now
            if self.supports_tilt:
                self._slats_turn(what in UP_CODES, now, seen)
        if what in UP_CODES:
            self._start_move(1, now, answer=what != WHAT_UP)
        elif what in DOWN_CODES:
            self._start_move(-1, now, answer=what != WHAT_DOWN)
        elif what in STOP_CODES:
            if what != WHAT_STOP and self._from_before_the_start(told, now):
                # Should it be true, the stop frame says so - or the next look.
                self._integrate(now)
                self._tracking_asked = self._begun_at + JUST_BEGUN - TRACKING_CHECK
                return
            # Whether this halt ended a drive is decided where the fresh
            # position is known: during a native drive nothing is polled.
            self._halt(now)
            if self.reports_position:
                self.state = self._resting_state()
            else:
                self._assume_a_full_travel()

    def _from_before_the_start(self, told: int | None, now: float) -> bool:
        """Whether "it stands" is an answer from before the start just heard.

        Then it names the position the shutter set off from.  Any other one is news:
        a short travel is over, and the actuator announces its arrival.
        """
        return now - self._begun_at < JUST_BEGUN and (
            told is None or self._begun_from is None
            or abs(told - self._begun_from) <= POSITION_TOLERANCE)

    def _from_before_the_stop(self, what: str) -> bool:
        """Whether "it moves" is an answer from before the stop just heard.

        The two come in by different ways, and the stop frame may be the faster one.
        But an order given since then may have set it off again.
        """
        return (self._motor_since is None and not self._only_a_pause
                and self._ordered_at < self._halted_at > self.ctx.now() - LATE_WORD
                and what in (UP_CODES if self._motor_dir > 0 else DOWN_CODES))

    def _goes_on(self, what: str, now: float) -> bool:
        """The motor had stopped and runs again: is that still our impulse?

        Not the other way.  But the same way it is, as long as its stop is still to
        come: the actuator had to turn round first.  And right after its stop that
        is only the late word of an impulse that is over.
        """
        if (what == WHAT_UP) != (self._tilt_dir > 0):
            return False
        if now >= self._stop_due:
            return now - self._over_at < LATE_WORD
        self._impulse_over = False
        self._turning_since, self._tilt_before = now, self.tilt
        rest = (self._stop_due - now) / self.tilt_time * 100 * self._tilt_dir
        self.tilt = max(0, min(100, round(self.tilt + rest)))
        return True

    def _slats_turn(self, upwards: bool, now: float, seen: bool) -> None:
        """Travelling up opens the slats, travelling down closes them."""
        if self._motor_since is None or self._motor_dir != (1 if upwards else -1):
            self._tilt_before = self.tilt
            self._turning_since = now if seen else None
        self.tilt = 100 if upwards else 0

    def _slats_stopped(self) -> None:
        """A tap on the wall switch turns them only so far."""
        if self._turning_since is not None:
            turned = (self.ctx.now() - self._turning_since) / self.tilt_time * 100
            self.tilt = max(0, min(100, round(self._tilt_before + turned * self._motor_dir)))

    def _assume_a_full_travel(self) -> None:
        """It stands, and nobody can say where: take it for all the way."""
        self.position = 100 if self.state in (STATE_OPEN, STATE_OPENING) else 0
        self.state = self._resting_state()

    def _was_due(self, direction: int) -> bool:
        """Whether this start frame answers an order of ours.

        Every order has one of its own, and those before it are not coming any
        more: the actuator never got round to them.  But asked to turn round, it
        stops first.  Heard to run the other way without that, it is the gateway
        repeating our command, and the start itself is still to come.
        """
        repeated = self._motor_since is not None and direction != self._motor_dir
        for index, expected in enumerate(self._starts_due):
            if expected in (0, direction):
                del self._starts_due[:index if repeated else index + 1]
                return True
        return False

    def _start_move(self, direction: int, now: float, answer: bool) -> None:
        """The motor runs.  ``answer``: so it says when asked, no start frame."""
        self._known = True
        due = self._was_due(direction)
        # Known to run that way already: asked by the refresh round, an actuator
        # whose relay is still switched on says so.  That is no news.
        running = self._motor_since is not None and direction == self._motor_dir
        self._motor_since, self._motor_dir = now, direction
        if running and self._by_the_clock and self.position == (100 if direction > 0 else 0):
            # And by the clock it has arrived.  So has an order to go there.
            self._target_under_way = direction == self._target_dir
            return
        if self._native_target is not None:
            if direction == self._moving_dir or due:
                # No answer to this order yet: it was on its way before, or
                # this is the start frame of the command before.
                self._native_under_way = True
            else:
                # The actuator took the order.  From here on this is a travel
                # like any other, and whatever ends it - the target or a hand
                # at the wall switch - ends it: nothing is left to do by hand.
                self._native_target = None
        elif direction != self._moving_dir and not running and not due:
            # Nobody here ordered that: somebody at the wall switch.  An answer
            # does not prove it: the "stopped" before may have been outdated.
            if not answer:
                if self._target is not None and self._target_under_way:
                    self._let_go()
                # Before that our command may still get through.  But it is not
                # given once more against a hand at the wall switch.
                self._overruled = True
                if now - self._pending_since > START_DELAY:
                    # Nor for the first time, just because nobody has said yet where
                    # the shutter was.
                    self._pending_target = None
                # What was ordered before is history, and so are its slats.
                self._wanted = self._tilt_waiting = None
        if direction == self._target_dir:
            self._target_under_way = True
        self._integrate(now)
        self._moving_dir = direction
        self._moving_since = now
        self.state = STATE_OPENING if direction > 0 else STATE_CLOSING

    def _integrate(self, now: float) -> None:
        """Advance the estimated position by the time the motor was running."""
        if self._moving_dir and self.travel_time > 0:
            elapsed = now - self._moving_since
            delta = (elapsed / self.travel_time) * 100 * self._moving_dir
            self.position = max(0, min(100, self.position + delta))
        self._moving_since = now

    def tick(self) -> None:
        """Once a second: watch a running drive and the time based estimate."""
        now = self.ctx.now()

        if self._pending_target is not None:
            waited = now - self._pending_since
            if waited > PENDING_TIMEOUT:
                # The gateway stayed silent; go with the position we have.
                target, self._pending_target = self._pending_target, None
                _LOGGER.debug("%s: no fresh position, using the stored one", self.name)
                self._begin_drive(target, from_memory=True)
            elif waited > LATE_WORD:
                # Refused, maybe.  And if it still waits, it does so only once.
                self.ask(self._status_request())

        no_sign = self._no_sign_of_the_order(now)
        if no_sign:
            self._starts_due.clear()
        if self._native_target is not None and not self._moving_dir:
            # The actuator drives on its own and announces its arrival, so
            # there is nothing to poll.  Only its silence is worth noticing.
            if no_sign:
                self._order_not_carried_out(now)
        elif self._pending_target is not None:
            pass        # the order before it is history: not given once more, and not
                        # let go of either - that would be the end of both
        elif self._target is not None:
            if (no_sign and not self._target_under_way
                    and now - self._target_started < NATIVE_LIMIT):
                if self._overruled:
                    self._let_go()
                else:
                    self._order_again()
            elif self.travel_time > 0 and not self._can_tell:
                # Nobody to ask: the estimate further down finds the target -
                # and without an answer that could be outdated, a stop counts -
                # unless it only turns round (see _was_due).
                if self._target_under_way and not self._moving_dir and not self._starts_due:
                    self._let_go()
                elif now - self._target_started > DRIVE_TIMEOUT:
                    self._give_up(now)
            else:
                if self.ctx.queue_depth() > MAX_QUEUE_FOR_POLLING:
                    # A question that still waits is no missing answer.  Thirty
                    # shutters starting at once fill the queue for a good ten
                    # seconds; DRIVE_TIMEOUT remains as the outer limit.
                    self._last_progress = now
                if (now - self._last_progress > STALL_TIMEOUT
                        or now - self._target_started > DRIVE_TIMEOUT):
                    self._give_up(now)
                else:
                    # Behind those of the others, and never twice in the queue:
                    # so everybody gets a turn.
                    self.ask(self._status_request())
        elif self._tracking:
            # Nothing to do while it travels.  Only now and then one look, in
            # case the stop frame got lost - not the request per second that
            # forty shutters closing at dusk used to put on the bus.
            if now - self._tracking_since > TRACKING_TIMEOUT:
                self._tracking = False
                if not self._answered and not self.travel_time:
                    # Nobody to ask, and no clock either: without a refresh
                    # round it would stay "opening" for good.
                    self._halt(now)
                    self._assume_a_full_travel()
                    if now - self._ordered_at > NATIVE_LIMIT:
                        # A position ordered on the way, minutes ago: nothing
                        # to set off for now, out of the blue.
                        self._native_target = None
                    self.publish_state()
            elif (self._can_tell and now - self._tracking_asked >= TRACKING_CHECK
                  and not self._bus_congested()):
                # Only an actuator that knows its position is asked at all: a
                # basic one refuses the question, and its stop frame says
                # everything there is to know.
                self._tracking_asked = now
                self.ask(self._status_request())

        if self._final_asked is not None:
            again = self._final_tries < self._final_patience
            pause = PENDING_TIMEOUT * 2 ** self._final_tries if again else PENDING_TIMEOUT
            if now - self._final_asked <= pause:
                pass
            elif again:
                self._final_tries += 1
                self._final_asked = now
                self.ask(self._status_request())
            else:
                # The gateway stayed silent: settle with what is known.  The
                # next refresh round asks again.  And until an answer comes it
                # is not waited for that long a second time - a basic actuator
                # with "position_feedback" in its entry never gives one.
                self._final_asked = None
                self._final_patience = 1
                if self._answered:
                    self.position = self._shown_position()
                    self.state = self._resting_state()
                else:
                    # It has never said where it is - like every actuator that
                    # cannot tell.
                    self._assume_a_full_travel()
                _LOGGER.debug("%s: no position after the stop, keeping %d%%",
                              self.name, self.position)
                self.publish_state()

        if not self._busy():
            if self._tilt_waiting is not None:
                self._slats_after_travel()
            # It stands, and nothing is on its way to it.  Yesterday's orders
            # say nothing about where a hand at the wall switch stops it today.
            self._wanted = None
            self._overtaken.clear()

        if not self._moving_dir or self.travel_time <= 0:
            return
        self._integrate(now)
        if not self._can_tell:
            # The estimate is all there is: it ends the travel and finds the
            # target.  An actuator that knows better has the last word itself -
            # a clock ahead of the motor would call a half open shutter closed.
            if self.position <= 0 or self.position >= 100:
                self._moving_dir = 0
                self.state = self._resting_state()
            self._check_target()
        self.publish_state()

    def _no_sign_of_the_order(self, now: float) -> bool:
        """The last order has left the queue, and nothing has come of it."""
        if ((self.ctx.commands_waiting() or self._final_asked is not None)
                and now - self._ordered_at < NATIVE_LIMIT):
            # As long as the command still waits in the queue, silence is no
            # answer - the actuator has not even been asked yet.  The questions
            # behind it do not count: a neighbour that is driven by hand asks
            # one every second.  And after a stop, first see where it stands:
            # maybe it is there.
            self._silent_since = now
        return now - self._silent_since > NATIVE_GRACE

    def _order_again(self) -> None:
        """The motor was told to run, and nothing came of it.

        A busy gateway refused the command - or the start frame got lost, and
        then only the question tells that the shutter is on its way.
        """
        _LOGGER.debug("%s: has not set off - once more", self.name)
        self._start_motor(self._target_dir > 0, self.ask)
        self.ask(self._how_is_it())

    def _order_not_carried_out(self, now: float) -> None:
        """The shutter stands, and not where the position command wanted it."""
        target, self._native_target = self._native_target, None
        if now - self._ordered_at > TRACKING_TIMEOUT:
            # The link was gone, say.  Whatever happened meanwhile - a hand at
            # the wall switch - is newer than this order.
            _LOGGER.info("%s: the order to move to %d%% is minutes old - left alone",
                         self.name, target)
            return
        if self._native_under_way and all(
                abs(self.position - end) > POSITION_TOLERANCE for end in (0, 100, *self._overtaken)):
            # It was on its way and came to rest in between: somebody stopped
            # it there.  One that does not hear the command runs on to the end,
            # or to where an earlier one has sent it.
            _LOGGER.debug("%s: stopped at %d%% on the way to %d%% - left there",
                          self.name, self.position, target)
            return
        _LOGGER.info("%s: no reaction to the position command - "
                     "driving to %d%% by hand instead", self.name, target)
        self._pending_target = target
        self._pending_since = now
        self.ask(self._status_request())

    def _give_up(self, _now: float) -> None:
        _LOGGER.warning("%s: no progress towards %d%% - stopping at %d%%",
                        self.name, self._target, self.position)
        self._clear_drive()
        self.ask(msg.command(self.who, WHAT_STOP, self.where))

    def _resting_state(self) -> str:
        """Open or closed - in line with the percentage shown next to it."""
        return STATE_CLOSED if round(self.position) <= 0 else STATE_OPEN

    def _shown_position(self) -> int:
        """The position for Home Assistant.

        A travel is not followed, so until it ends this is where it began.  At
        100 % Home Assistant takes a shutter for fully open and locks its open
        button, at 0 % the close button - for the whole travel, just when
        somebody wants to turn it round.  It has left the end position; that
        much is known, and that much is said.
        """
        position = int(round(self.position))
        if self.state == STATE_CLOSING:
            return min(position, 99)
        if self.state == STATE_OPENING:
            return max(position, 1)
        return position

    def publish_state(self) -> None:
        if self._known:
            self.publish(self.state_topic, self.state)
            if self.reports_position:
                self.publish(self.position_topic, str(self._shown_position()))
        if self.supports_tilt:
            self.publish(self.tilt_topic, str(int(round(self.tilt))))
