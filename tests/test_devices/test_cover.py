"""WHO=2 shutters: position command, closed loop, slats and bus congestion."""

from __future__ import annotations

import dataclasses
import unittest
from typing import Callable

from myhome_scs_mqtt.app.devices import cover as cover_module
from myhome_scs_mqtt.app.devices.cover import Cover
from myhome_scs_mqtt.app.own.session import Outcome

from ..helpers import Recorder, frame

UP, DOWN, STOP = "*2*1*21##", "*2*2*21##", "*2*0*21##"
ASK = "*#2*21*10##"


class CoverTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.rec = Recorder()
        self.ctx = self.rec.context()

    def make(self, **config) -> Cover:
        return Cover(self.ctx, dict({"where": "21", "name": "Shutter"}, **config))

    def last(self, suffix: str) -> str | None:
        return self.rec.last(f"myhome/cover/21/{suffix}")

    def shown(self) -> tuple[str | None, str | None]:
        return self.last("state"), self.last("position")

    def commands(self) -> list[str]:
        return [sent for sent in self.rec.sent if sent in (UP, DOWN, STOP)]

    def seconds(self, cover: Cover, count: int) -> None:
        for _ in range(count):
            self.rec.advance(1.0)
            cover.tick()

    def says(self, cover: Cover, *answers: str) -> None:
        """Answers to the question where it is: state (10, 11, 12) and position."""
        for answer in answers:
            cover.on_own(frame(f"*#2*21*10*{answer}*001*0##"))


class TestDiscovery(CoverTestCase):
    def test_every_setting_survives_saving(self):
        config = {"tilt_time": 1.5, "position_control": "software", "advanced": False,
                  "travel_time": 30.0, "invert_position": True}
        saved = self.make(**config).to_config()
        self.assertEqual({key: saved.get(key) for key in config}, config)
        self.assertEqual(set(self.make().to_config()) & set(config), set())

    def test_the_words_home_assistant_is_told(self):
        payload = self.make(position_feedback=True, tilt_time=1.0).discovery()[0][2]
        for key, value in {"payload_open": "OPEN", "payload_close": "CLOSE", "payload_stop": "STOP",
                           "state_open": "open", "state_opening": "opening",
                           "state_closed": "closed", "state_closing": "closing",
                           "position_open": 100, "position_closed": 0,
                           "tilt_min": 0, "tilt_max": 100}.items():
            self.assertEqual(payload[key], value, key)
        self.assertEqual(payload["device"]["model"], "Rollladenaktor")
        self.assertEqual(Cover(self.ctx, {"where": "21"}).name, "Rollladen 21")

    def test_a_basic_actuator_has_no_slider_until_it_reports(self):
        cover = self.make()
        payload = cover.discovery()[0][2]
        self.assertEqual(payload["device_class"], "shutter")
        self.assertNotIn("position_topic", payload)
        self.assertNotIn("tilt_command_topic", payload)

        # Answer format observed on an F461: state 10, position 15.
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        self.assertEqual(self.rec.rediscovered, [cover])
        self.says(cover, "10*15")
        self.assertEqual(self.rec.rediscovered, [cover], "announced again with every answer")
        payload = cover.discovery()[0][2]
        self.assertEqual(payload["position_topic"], "myhome/cover/21/position")
        self.assertEqual(payload["set_position_topic"], "myhome/cover/21/position/set")
        self.assertEqual(self.last("position"), "15")

    def test_position_control_off_and_native(self):
        self.assertNotIn("set_position_topic",
                         self.make(position_feedback=True, position_control="off")
                         .discovery()[0][2])
        self.assertIn("set_position_topic", self.make(position_control="native").discovery()[0][2])

    def test_slats_only_for_blinds(self):
        payload = self.make(where="23", tilt_time=1.0).discovery()[0][2]
        self.assertEqual(payload["tilt_command_topic"], "myhome/cover/23/tilt/set")
        self.assertEqual(payload["tilt_status_topic"], "myhome/cover/23/tilt")
        # Deprecated since Home Assistant 2026.12, gone in 2027.7.  100 and 0 are the
        # defaults of every version, so there is nothing to announce.
        self.assertNotIn("tilt_opened_value", payload)
        self.assertNotIn("tilt_closed_value", payload)

    def test_unknown_device_class_is_dropped(self):
        with self.assertLogs("myhome_scs_mqtt.app.devices.base", "WARNING"):
            payload = self.make(device_class="Rollladen").discovery()[0][2]
        self.assertNotIn("device_class", payload)

    def test_followup_until_the_position_is_known(self):
        cover = self.make()
        self.assertEqual(cover.followup_frames(), (ASK,))
        self.assertEqual(cover.poll_frames(), ("*#2*21##", ASK))
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        self.assertEqual(cover.followup_frames(), ())
        self.assertEqual(cover.poll_frames(), (ASK,))
        self.assertTrue(cover.to_config()["position_feedback"])


class TestNativePosition(CoverTestCase):
    def test_the_measured_command_form(self):
        # WISSEN.md: *#2*05*#11#001#1*50## - second "#1", no leading zeros.
        cover = Cover(self.ctx, {"where": "05"})
        cover.on_command(cover.set_position_topic, "50")
        cover.on_command(cover.set_position_topic, "5")
        cover.on_command(cover.set_position_topic, "0")
        cover.on_command(cover.set_position_topic, "100")
        self.assertEqual(self.rec.sent, ["*#2*05*#11#001#1*50##", "*#2*05*#11#001#1*5##",
                                         "*#2*05*#11#001#1*0##", "*#2*05*#11#001#1*100##"])

    def test_inverted_position(self):
        cover = self.make(invert_position=True)
        cover.set_position(30)
        self.assertEqual(self.rec.sent, ["*#2*21*#11#001#1*70##"])

    def test_a_native_drive_is_not_polled_and_ends_on_arrival(self):
        # Measured: 0.1 s command, 0.1 s "27 %, moving", 11.1 s "50 %, stopped".
        cover = self.make()
        cover.set_position(50)
        self.rec.clear()
        cover.on_own(frame("*#2*21*10*11*27*001*0##"))
        for _ in range(11):
            self.rec.advance(1.0)
            cover.tick()
        self.assertEqual(self.rec.sent, [], "a native drive was polled")
        cover.on_own(frame("*#2*21*10*10*50*001*0##"))
        cover.on_own(frame("*2*0*21##"))
        self.assertIsNone(cover._native_target)
        self.assertEqual(self.last("position"), "50")
        self.assertEqual(self.last("state"), "open")

    def test_an_actuator_that_ignores_the_command_is_driven_by_hand(self):
        # "Eine Quittung beweist nichts": no movement within 3 s -> closed loop.
        cover = self.make()
        cover.set_position(40)
        self.rec.clear()
        self.rec.advance(cover_module.NATIVE_GRACE - 0.5)
        cover.tick()
        self.assertEqual(self.rec.sent, [])
        self.rec.advance(1.0)
        with self.assertLogs(cover_module._LOGGER, "INFO"):
            cover.tick()
        self.assertEqual(self.rec.sent, [ASK])
        self.assertIsNone(cover._native_target)
        # The fresh position arrives and the closed loop starts the motor.
        cover.on_own(frame("*#2*21*10*10*80*001*0##"))
        self.assertEqual(self.rec.sent, [ASK, DOWN, ASK])

    def test_a_queued_command_is_given_time_to_leave(self):
        # The grace period counts from the moment the frame is on the bus.
        cover = self.make()
        cover.set_position(40)
        self.rec.depth = 9
        for _ in range(10):
            self.rec.advance(1.0)
            cover.tick()
        self.assertIsNotNone(cover._native_target, "the closed loop jumped in too early")
        self.rec.depth = 0
        self.rec.advance(cover_module.NATIVE_GRACE + 0.1)
        with self.assertLogs(cover_module._LOGGER, "INFO"):
            cover.tick()
        self.assertIsNone(cover._native_target)

    def test_the_questions_of_the_others_are_no_reason_to_wait(self):
        # The neighbour is driven by hand and asked every second.  This one set
        # off only once the other had arrived, half a minute later.
        cover = self.make(position_feedback=True)
        cover.set_position(50)
        self.rec.depth = self.rec.questions = 3
        self.seconds(cover, int(cover_module.NATIVE_GRACE) + 1)
        self.assertEqual(self.rec.sent[1:], [ASK])

    def test_a_queue_that_never_empties_has_an_outer_limit(self):
        cover = self.make()
        cover.set_position(40)
        self.rec.depth = 9
        self.rec.advance(cover_module.NATIVE_LIMIT - 1)
        cover.tick()                            # still waiting for the queue
        self.assertIsNotNone(cover._native_target)
        # Past the limit the queue no longer excuses silence: after one more
        # grace period the closed loop takes over, although frames still wait.
        self.rec.advance(cover_module.NATIVE_GRACE + 1)
        with self.assertLogs(cover_module._LOGGER, "INFO"):
            cover.tick()
        self.assertIsNone(cover._native_target)

    def test_reversing_does_not_end_the_drive(self):
        cover = self.make()
        cover.set_position(60)
        cover.on_own(frame("*#2*21*10*10*22*001*0##"))    # short halt to turn round
        cover.on_own(frame("*2*0*21##"))
        self.assertIsNotNone(cover._native_target)
        cover.on_own(frame("*2*1*21##"))
        self.rec.clear()
        for _ in range(3):
            self.rec.advance(1.0)
            cover.tick()
        self.assertEqual(self.rec.sent, [])
        cover.on_own(frame("*#2*21*10*10*60*001*0##"))
        cover.on_own(frame("*2*0*21##"))
        self.assertIsNone(cover._native_target)

    def test_whoever_stops_it_at_the_wall_has_the_last_word(self):
        # The actuator took the order and somebody stopped it.  That is no
        # "actuator that ignores the command" - the add-on drove on a second
        # later, against the hand at the switch.
        cover = self.make(position_feedback=True)
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
        cover.set_position(20)
        cover.on_own(frame("*#2*21*10*12*99*001*0##"))
        self.seconds(cover, 8)
        self.rec.clear()
        cover.on_own(frame(STOP))
        self.assertEqual(self.rec.sent, [ASK])
        cover.on_own(frame("*#2*21*10*10*69*001*0##"))
        self.seconds(cover, 60)
        self.assertEqual(self.commands(), [], "drove on although somebody stopped it")
        self.assertEqual((self.last("state"), self.last("position")), ("open", "69"))

    def test_the_wall_wins_as_well_when_it_was_on_its_way_already(self):
        cover = self.make(position_feedback=True)
        cover.on_own(frame(DOWN))
        self.seconds(cover, 3)
        cover.set_position(50)
        cover.on_own(frame("*#2*21*10*12*88*001*0##"))      # same direction: no new travel
        self.seconds(cover, 5)
        self.rec.clear()
        cover.on_own(frame(STOP))
        cover.on_own(frame("*#2*21*10*10*68*001*0##"))
        self.seconds(cover, 60)
        self.assertEqual(self.commands(), [])
        self.assertIsNone(cover._native_target)

    def test_an_order_ignored_on_the_way_is_carried_out_at_the_end(self):
        # It ran on to the end position as if nothing had been asked of it.
        cover = self.make(position_feedback=True)
        cover.on_own(frame(DOWN))
        self.seconds(cover, 3)
        cover.set_position(50)
        cover.on_own(frame("*#2*21*10*12*88*001*0##"))
        self.seconds(cover, 20)
        cover.on_own(frame(STOP))
        cover.on_own(frame("*#2*21*10*10*0*001*0##"))
        self.rec.clear()
        with self.assertLogs(cover_module._LOGGER, "INFO"):
            self.seconds(cover, int(cover_module.NATIVE_GRACE) + 1)
        cover.on_own(frame("*#2*21*10*10*0*001*0##"))
        self.assertEqual(self.commands(), [UP])

    def test_an_order_after_a_lost_stop_frame_does_not_lie_around(self):
        # The shutter stands, but its stop frame got lost.  "It is moving" kept
        # the order waiting for the next look - minutes later the shutter set
        # off out of the blue.
        cover = self.make(position_feedback=True)
        cover.on_own(frame(DOWN))
        self.seconds(cover, 5)
        cover.set_position(50)
        self.assertEqual(self.rec.sent, ["*#2*21*#11#001#1*50##", ASK])
        cover.on_own(frame("*#2*21*10*10*80*001*0##"))      # it stands, and stays there
        with self.assertLogs(cover_module._LOGGER, "INFO"):
            self.seconds(cover, int(cover_module.NATIVE_GRACE) + 1)
        cover.on_own(frame("*#2*21*10*10*80*001*0##"))
        self.assertEqual(self.commands(), [DOWN])

    def test_a_lost_stop_frame_is_noticed_during_a_position_drive_too(self):
        cover = self.make(position_feedback=True)
        cover.on_own(frame(DOWN))
        cover.set_position(50)                              # this answer gets lost as well
        self.rec.clear()
        self.seconds(cover, int(cover_module.TRACKING_CHECK) + 1)
        self.assertEqual(self.rec.sent, [ASK])

    def test_turning_round_does_not_claim_the_old_position(self):
        # Closed, half way up, then sent down again: the halt in between was
        # announced as "closed at 0 %", where it had come from.
        cover = self.make(position_feedback=True)
        cover.on_own(frame("*#2*21*10*10*0*001*0##"))
        cover.on_own(frame(UP))
        self.seconds(cover, 12)
        cover.set_position(20)
        self.rec.published.clear()
        cover.on_own(frame(STOP))
        self.assertNotIn(("myhome/cover/21/state", "closed", True), self.rec.published)
        cover.on_own(frame("*#2*21*10*12*48*001*0##"))
        self.assertEqual((self.last("state"), self.last("position")), ("closing", "48"))

    def by_hand(self, cover: Cover, position: int) -> list[str]:
        """It stands at ``position``: what the add-on does about that by itself."""
        self.rec.clear()
        for _ in range(int(cover_module.NATIVE_GRACE) + 2):
            self.seconds(cover, 1)
            if ASK in self.rec.sent and not self.commands():
                cover.on_own(frame(f"*#2*21*10*10*{position}*001*0##"))
        return self.commands()

    def test_an_order_it_does_not_hear_on_the_way_to_another_one(self):
        # On its way to 30 % and sent to 70: refused by the gateway, or the
        # actuator takes no order while it moves.  Coming to rest at 30 %
        # looked like a hand at the wall switch, and there it stayed.
        cover = self.make(position_feedback=True)
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
        cover.set_position(30)
        cover.on_own(frame(DOWN))
        self.seconds(cover, 4)
        cover.set_position(70)
        cover.on_own(frame("*#2*21*10*12*84*001*0##"))
        self.seconds(cover, 13)
        cover.on_own(frame("*#2*21*10*10*30*001*0##"))
        cover.on_own(frame(STOP))
        self.assertEqual(self.by_hand(cover, 30), [UP])

    def test_every_order_that_was_overtaken_counts(self):
        # The second one was heard, the third was not.
        cover = self.make(position_feedback=True)
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
        cover.set_position(30)
        cover.on_own(frame(DOWN))
        for target in (50, 20):
            self.seconds(cover, 2)
            cover.set_position(target)
            cover.on_own(frame("*#2*21*10*12*80*001*0##"))
        self.seconds(cover, 8)
        cover.on_own(frame("*#2*21*10*10*50*001*0##"))
        cover.on_own(frame(STOP))
        self.assertEqual(self.by_hand(cover, 50), [DOWN])

    def test_a_button_in_between_counts_as_well(self):
        # 30 %, then "open" or "stop", then 70 %: all but the first were refused.
        for command in ("OPEN", "STOP"):
            with self.subTest(command=command):
                cover = self.make(position_feedback=True)
                self.says(cover, "10*100")
                cover.set_position(30)
                cover.on_own(frame(DOWN))
                self.seconds(cover, 2)
                cover.on_command(cover.command_topic, command)
                cover.set_position(70)
                self.says(cover, "12*80")
                self.seconds(cover, 10)
                self.says(cover, "10*30")
                cover.on_own(frame(STOP))
                self.assertEqual(self.by_hand(cover, 30), [UP])

    def test_the_last_end_position_is_where_it_starts_from(self):
        # "native" in the entry of an actuator that neither hears nor tells.
        for raw, sent in ((DOWN, UP), (UP, DOWN)):
            with self.subTest(sent=sent):
                cover = self.make(position_control="native")
                cover.on_own(frame(raw))
                cover.on_own(frame(STOP))
                self.rec.clear()
                cover.set_position(40)
                self.seconds(cover, 8)
                self.assertEqual(self.commands()[:1], [sent])

    def test_the_question_of_an_order_counts_as_a_look(self):
        cover = self.make(position_feedback=True)
        self.says(cover, "10*0")
        cover.on_own(frame(UP))
        self.seconds(cover, 29)
        self.rec.clear()
        cover.set_position(90)
        self.says(cover, "11*60")
        self.seconds(cover, 5)
        self.assertEqual(self.rec.sent, ["*#2*21*#11#001#1*90##", ASK])

    def test_between_two_orders_the_wall_still_has_the_last_word(self):
        cover = self.make(position_feedback=True)
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
        cover.set_position(30)
        cover.on_own(frame(DOWN))
        self.seconds(cover, 4)
        cover.set_position(20)
        cover.on_own(frame("*#2*21*10*12*84*001*0##"))
        self.seconds(cover, 6)
        cover.on_own(frame(STOP))
        cover.on_own(frame("*#2*21*10*10*60*001*0##"))
        with self.assertNoLogs(cover_module._LOGGER, "INFO"):
            self.assertEqual(self.by_hand(cover, 60), [])

    def test_an_old_order_is_forgotten_once_it_stands(self):
        # Stopped by hand just where an order from yesterday had sent it.
        cover = self.make(position_feedback=True)
        cover.set_position(30)
        cover.on_own(frame(DOWN))
        cover.on_own(frame("*#2*21*10*10*30*001*0##"))
        cover.on_own(frame(STOP))
        self.seconds(cover, 60)
        cover.set_position(80)
        cover.on_own(frame(UP))
        cover.on_own(frame("*#2*21*10*10*80*001*0##"))
        cover.on_own(frame(STOP))
        self.seconds(cover, 60)
        cover.on_own(frame(DOWN))
        cover.set_position(10)
        cover.on_own(frame("*#2*21*10*12*70*001*0##"))
        cover.on_own(frame(STOP))
        cover.on_own(frame("*#2*21*10*10*30*001*0##"))
        self.assertEqual(self.by_hand(cover, 30), [])

    def test_two_orders_before_the_motor_starts(self):
        # The start frame may belong to the first one just as well.
        for rest, sent in ((30, [UP]), (70, []), (50, [])):
            with self.subTest(rest=rest):
                self.rec.clear()
                cover = self.make(position_feedback=True)
                cover.on_own(frame("*#2*21*10*10*100*001*0##"))
                cover.set_position(30)
                self.rec.advance(0.1)
                cover.set_position(70)
                cover.on_own(frame(DOWN))
                self.seconds(cover, 10)
                cover.on_own(frame(f"*#2*21*10*10*{rest}*001*0##"))
                cover.on_own(frame(STOP))
                self.assertEqual(self.by_hand(cover, rest), sent)

    def test_two_orders_it_does_not_carry_out_and_then_the_wall(self):
        # The start passed for that of the first order, two seconds after it had
        # gone out.  Closed by hand, the shutter opened again by itself.
        cover = self.make(position_feedback=True)
        self.says(cover, "10*100")
        cover.set_position(60)
        self.seconds(cover, 2)
        cover.set_position(70)
        self.seconds(cover, 1)
        cover.on_own(frame(DOWN))
        self.seconds(cover, 20)
        cover.on_own(frame(STOP))
        for _ in range(8):
            self.says(cover, "10*0")
            self.seconds(cover, 1)
        self.assertEqual((self.commands(), self.last("state")), ([], "closed"))

    def test_two_orders_it_does_not_hear_on_its_way_and_then_the_wall(self):
        cover = self.make(position_feedback=True)
        cover.on_own(frame(UP))
        self.seconds(cover, 3)
        cover.set_position(70)
        self.says(cover, "11*42")
        cover.set_position(60)                              # and this time no answer
        cover.on_own(frame(STOP))
        cover.on_own(frame(DOWN))
        self.seconds(cover, 20)
        cover.on_own(frame(STOP))
        for _ in range(8):
            self.says(cover, "10*0")
            self.seconds(cover, 1)
        self.assertEqual((self.commands(), self.last("state")), ([], "closed"))

    def test_the_start_of_an_open_is_no_answer_to_a_position(self):
        # "Open", and at once "0 %": the start frame of the first was taken for
        # the actuator carrying out the second.  It ran up and stayed there.
        cover = self.make(position_feedback=True)
        cover.on_own(frame("*#2*21*10*10*40*001*0##"))
        cover.on_command(cover.command_topic, "OPEN")
        self.rec.advance(0.1)
        cover.set_position(0)
        self.rec.advance(0.1)
        cover.on_own(frame(UP))
        self.seconds(cover, 15)
        cover.on_own(frame(STOP))
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
        self.assertEqual(self.by_hand(cover, 100), [DOWN])

    def test_an_actuator_that_hears_both_turns_round(self):
        cover = self.make(position_feedback=True)
        cover.on_own(frame("*#2*21*10*10*40*001*0##"))
        cover.on_command(cover.command_topic, "OPEN")
        cover.set_position(0)
        for raw in (UP, STOP, "*#2*21*10*10*41*001*0##", DOWN):
            cover.on_own(frame(raw))
        self.seconds(cover, 5)
        cover.on_own(frame(STOP))                           # by hand, half way
        cover.on_own(frame("*#2*21*10*10*22*001*0##"))
        self.assertEqual(self.by_hand(cover, 22), [])

    def test_a_start_frame_that_never_came_is_not_waited_for(self):
        # "Open" for a shutter that is open: no start frame.  The next travel,
        # minutes later, belongs to the order of that time.
        cover = self.make(position_feedback=True)
        cover.on_own(frame("*#2*21*10*10*50*001*0##"))
        cover.on_command(cover.command_topic, "OPEN")
        self.seconds(cover, 60)
        cover.set_position(80)
        cover.on_own(frame(UP))
        self.assertIsNone(cover._native_target)

    def test_by_hand_to_an_end_position_is_one_command(self):
        # The actuator stops there by itself; a stop at 1 % left a gap.
        cover = self.make(position_feedback=True)
        cover.on_own(frame("*#2*21*10*10*40*001*0##"))
        cover.set_position(0)
        with self.assertLogs(cover_module._LOGGER, "INFO"):
            self.seconds(cover, int(cover_module.NATIVE_GRACE) + 1)
        cover.on_own(frame("*#2*21*10*10*40*001*0##"))
        cover.on_own(frame(DOWN))
        self.seconds(cover, 8)
        cover.on_own(frame("*#2*21*10*12*1*001*0##"))
        self.assertEqual(self.commands(), [DOWN])


class TestClosedLoop(CoverTestCase):
    def make_software(self) -> Cover:
        cover = self.make(position_control="software")
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        self.rec.clear()
        return cover

    def test_the_direction_comes_from_a_fresh_position(self):
        cover = self.make_software()
        cover.set_position(40)
        self.assertEqual(self.rec.sent, [ASK], "must ask before choosing the direction")
        cover.on_own(frame("*#2*21*10*10*65*001*0##"))   # somebody moved it meanwhile
        self.assertEqual(self.rec.sent, [ASK, DOWN, ASK])

    def test_polls_while_driving_and_stops_on_target(self):
        cover = self.make_software()
        cover.set_position(40)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        self.assertEqual(self.rec.sent, [ASK, UP, ASK])
        for position in ("20", "28", "36"):
            self.rec.advance(1.0)
            cover.tick()
            cover.on_own(frame(f"*#2*21*10*11*{position}*001*0##"))
        self.assertNotIn(STOP, self.rec.sent)
        self.rec.advance(1.0)
        cover.tick()
        cover.on_own(frame("*#2*21*10*11*39*001*0##"))
        self.assertEqual(self.rec.sent[-1], STOP)
        self.assertIsNone(cover._target)

    def test_end_positions_cost_one_frame(self):
        cover = self.make_software()
        cover.set_position(100)
        cover.set_position(0)
        self.assertEqual(self.rec.sent, [UP, DOWN])

    def test_a_silent_gateway_uses_the_stored_position(self):
        cover = self.make_software()
        cover.set_position(40)
        self.rec.advance(cover_module.PENDING_TIMEOUT + 0.1)
        cover.tick()
        self.assertEqual(self.rec.sent[:3], [ASK, UP, ASK])

    def test_a_wrong_stored_position_is_put_right_by_the_first_answer(self):
        # Closed by hand while the gateway was busy, and still stored as open:
        # "95 %" set off downwards.  Asked again it stood far beyond the target
        # - "reached", stop, and it stayed closed.
        cover = self.make_software()
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
        cover.set_position(95)
        self.seconds(cover, int(cover_module.PENDING_TIMEOUT) + 1)
        self.assertEqual(self.commands(), [DOWN])
        cover.on_own(frame("*#2*21*10*10*0*001*0##"))
        self.assertEqual(self.commands(), [DOWN, UP])
        cover.on_own(frame(UP))
        self.drive(cover, ["11*30", "11*60", "11*94"])
        self.assertEqual((self.commands(), cover._target), ([DOWN, UP, STOP], None))

    def on_its_way(self, target: int) -> Cover:
        """Driven down from 100 % by the add-on, last seen at 92 %."""
        cover = self.make_software()
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
        cover.set_position(target)
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
        cover.on_own(frame(DOWN))
        self.drive(cover, ["12*96", "12*92"])
        self.assertEqual(self.commands(), [DOWN])
        return cover

    def unwatched(self, cover: Cover, seconds: int, found: str) -> None:
        """A scene switches a hundred lamps: no question gets through."""
        self.rec.depth = 40
        self.seconds(cover, seconds)
        self.rec.depth = 0
        self.drive(cover, [found])

    def test_far_past_the_target_unseen_it_comes_back(self):
        # It ran on to the end: "30 %" was closed.
        for found, stopped in (("12*8", [STOP]), ("10*0", [])):
            with self.subTest(found=found):
                cover = self.on_its_way(30)
                self.unwatched(cover, 20, found)
                self.assertEqual(self.commands(), [DOWN, UP])
                for raw in [*stopped, UP]:
                    cover.on_own(frame(raw))
                self.drive(cover, ["11*12", "11*21", "11*29"])
                self.assertEqual((self.commands(), cover._target), ([DOWN, UP, STOP], None))

    def test_it_comes_back_once_and_not_for_ever(self):
        cover = self.on_its_way(30)
        self.unwatched(cover, 20, "12*8")
        for raw in (STOP, UP):
            cover.on_own(frame(raw))
        self.unwatched(cover, 20, "11*88")
        self.assertEqual((self.commands(), cover._target), ([DOWN, UP, STOP], None))

    def test_a_little_past_the_target_it_stays(self):
        # Nor does a fast motor turn round that was seen every second.
        cover = self.on_its_way(30)
        self.unwatched(cover, 17, "12*21")
        self.assertEqual(self.commands(), [DOWN, STOP])
        cover = self.on_its_way(70)
        self.drive(cover, ["12*76", "12*54"])
        self.assertEqual(self.commands(), [DOWN, STOP])

    def test_a_drive_that_does_not_set_off_is_ordered_again(self):
        # A busy gateway refused the command: the add-on asked every second for
        # three minutes where the shutter was, and it stood there all along.
        cover = self.make_software()
        cover.set_position(60)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        self.drive(cover, ["10*15"] * 4)
        self.assertEqual(self.commands(), [UP, UP])
        cover.on_own(frame(UP))
        self.drive(cover, ["11*20", "11*30", "11*40", "11*50", "11*59"])
        self.assertEqual(self.commands(), [UP, UP, STOP])

    def test_one_that_never_sets_off_is_not_ordered_for_ever(self):
        cover = self.make_software()
        cover.set_position(60)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        with self.assertLogs(cover_module._LOGGER, "WARNING"):
            self.drive(cover, ["10*15"] * 200)
        self.assertLessEqual(self.commands().count(UP), 10)
        self.assertEqual((self.commands()[-1], cover._target), (STOP, None))

    def test_a_drive_waiting_in_the_queue_is_not_ordered_twice(self):
        cover = self.make_software()
        cover.set_position(60)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        self.rec.depth = 40
        self.seconds(cover, 20)
        self.assertEqual(self.commands(), [UP])

    def test_a_hand_at_the_wall_counts_from_the_first_moment(self):
        # Turned round before anybody had looked once: the stop came later.
        cover = self.make_software()
        cover.set_position(60)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        for raw in (UP, STOP, DOWN):
            cover.on_own(frame(raw))
        self.seconds(cover, 200)
        self.assertEqual((self.commands(), cover._target), ([UP], None))

    def test_whoever_sends_it_on_by_hand_has_the_last_word(self):
        # Stopped at the wall and sent on, or sent the other way.  The add-on
        # stopped it at its target all the same - or brought it back there.
        for raws, found in (((STOP, DOWN), "12*28"), ((STOP, DOWN), "10*0"), ((UP,), "11*97"),
                            ((STOP, UP), "10*100")):
            with self.subTest(raws=raws, found=found):
                cover = self.on_its_way(30)
                for raw in raws:
                    cover.on_own(frame(raw))
                self.unwatched(cover, 20, found)
                self.seconds(cover, 20)
                self.assertEqual((self.commands(), cover._target), ([DOWN], None))

    def test_an_end_position_is_never_taken_for_reached_from_memory(self):
        # Stored as open, closed in truth, and nobody answers: one frame too
        # many costs nothing, one too few leaves it closed.
        cover = self.make(position_feedback=True)
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
        self.seconds(cover, 60)
        cover.set_position(100)
        with self.assertLogs(cover_module._LOGGER, "INFO"):
            self.seconds(cover, 9)
        self.assertEqual(self.commands(), [UP])

    def test_what_a_drive_sends_does_not_count_against_the_address(self):
        # One position ordered while the gateway refuses everything: three
        # steps of the drive refused, and a healthy shutter was "unavailable"
        # for ten minutes.  What a person sends still counts.
        uncounted: list[str] = []
        self.ctx.ask = uncounted.append
        cover = self.make_software()
        cover.set_position(40)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        cover.on_own(frame("*#2*21*10*11*40*001*0##"))
        cover.set_position(80)
        cover.on_own(frame("*#2*21*10*10*40*001*0##"))
        cover.on_own(frame(UP))
        with self.assertLogs(cover_module._LOGGER, "WARNING"):
            self.seconds(cover, int(cover_module.STALL_TIMEOUT) + 2)
        self.assertEqual([raw for raw in uncounted if raw != ASK], [UP, STOP, UP, STOP])
        self.assertEqual(self.rec.sent, [])
        cover.set_position(100)
        self.assertEqual(self.rec.sent, [UP])

    def test_a_busy_bus_does_not_end_a_drive(self):
        # Thirty shutters at once fill the queue for a good ten seconds; a
        # question that still waits is no missing answer.  Measured before the
        # fix: stopped at 90 instead of 50 %.
        cover = self.make_software()
        cover.set_position(40)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        self.rec.clear()
        self.rec.depth = cover_module.MAX_QUEUE_FOR_POLLING + 1
        for _ in range(int(cover_module.STALL_TIMEOUT) + 5):
            self.rec.advance(1.0)
            cover.tick()
        self.assertIsNotNone(cover._target, "the drive was given up for a busy bus")
        # It goes on asking: the queue never holds the same question twice, and
        # left out, those at the end of the list got no turn for 15 seconds.
        self.assertEqual(self.rec.sent, [ASK] * (int(cover_module.STALL_TIMEOUT) + 5))

    def test_a_really_stalled_drive_is_stopped_on_a_free_bus(self):
        cover = self.make_software()
        cover.set_position(40)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        with self.assertLogs(cover_module._LOGGER, "WARNING"):
            for _ in range(int(cover_module.STALL_TIMEOUT) + 2):
                self.rec.advance(1.0)
                cover.tick()
        self.assertIsNone(cover._target)
        self.assertEqual(self.rec.sent[-1], STOP)

    def test_even_a_busy_bus_ends_after_the_drive_timeout(self):
        cover = self.make_software()
        cover.set_position(40)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        self.rec.depth = cover_module.MAX_QUEUE_FOR_POLLING + 1
        self.rec.advance(cover_module.DRIVE_TIMEOUT + 1)
        with self.assertLogs(cover_module._LOGGER, "WARNING"):
            cover.tick()
        self.assertIsNone(cover._target)

    def test_a_manual_command_cancels_a_running_drive(self):
        cover = self.make_software()
        cover.set_position(20)
        cover.on_own(frame("*#2*21*10*10*80*001*0##"))
        cover.on_command(cover.command_topic, "STOP")
        self.assertIsNone(cover._target)
        stops = self.rec.sent.count(STOP)
        cover.on_own(frame("*#2*21*10*11*21*001*0##"))
        self.assertEqual(self.rec.sent.count(STOP), stops, "a second stop was sent")

    def drive(self, cover: Cover, answers: list[str]) -> int:
        """One answer per second to the question of that second; how many were asked."""
        asked = 0
        for answer in answers:
            self.rec.advance(1.0)
            before = self.rec.sent.count(ASK)
            cover.tick()
            if self.rec.sent.count(ASK) > before:
                asked += 1
                if answer:
                    cover.on_own(frame(f"*#2*21*10*{answer}*001*0##"))
        return asked

    def test_whoever_stops_it_at_the_wall_has_the_last_word(self):
        # The loop went on asking every second for three minutes and sent a
        # stop at the end.  Whoever sent the shutter on by hand in the
        # meantime saw it stop at a place nobody wanted any more.
        cover = self.make_software()
        cover.set_position(80)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        cover.on_own(frame(UP))
        self.drive(cover, ["11*20", "11*25", "11*30"])
        cover.on_own(frame(STOP))
        cover.on_own(frame("*#2*21*10*10*32*001*0##"))
        self.rec.clear()
        self.assertLessEqual(self.drive(cover, ["10*32"] * 60), 6)
        self.assertEqual((self.last("state"), self.last("position")), ("open", "32"))
        cover.on_own(frame(UP))                             # on by hand, past the 80 %
        self.drive(cover, ["11*60", "11*79", "11*85", "11*99"])
        self.assertNotIn(STOP, self.rec.sent)

    def test_whoever_turns_it_round_at_the_wall_has_it_as_well(self):
        cover = self.make_software()
        cover.set_position(80)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        cover.on_own(frame(UP))
        self.drive(cover, ["11*20", "11*25", "11*30"])
        cover.on_own(frame(STOP))
        cover.on_own(frame(DOWN))
        self.drive(cover, ["12*28", "12*23", "12*18", "12*13", "12*8", "12*3"])
        self.assertIsNone(cover._target)
        self.assertNotIn(STOP, self.rec.sent)

    def test_an_outdated_answer_does_not_end_the_drive(self):
        # Asked before the motor started and answered after: "stands at 15 %".
        # Taken at its word the shutter would run on to the end position.
        for late in (0, 2.5):
            with self.subTest(late=late):
                cover = self.make_software()
                cover.set_position(80)
                cover.on_own(frame("*#2*21*10*10*15*001*0##"))
                cover.on_own(frame(UP))
                self.rec.advance(late)
                cover.on_own(frame("*#2*21*10*10*15*001*0##"))
                self.drive(cover, ["", "", "", "", ""])     # and then only refusals
                self.assertNotIn(STOP, self.rec.sent)
                self.drive(cover, ["11*50", "11*60", "11*70", "11*79"])
                self.assertEqual(self.rec.sent[-1], STOP)

    def test_a_shutter_that_only_reports_numbers_is_followed_by_them(self):
        # Its answers say "stopped" all the way; that it moves shows in the
        # position alone.
        cover = self.make_software()
        cover.set_position(80)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        self.drive(cover, [f"10*{position}" for position in range(17, 78, 2)])
        self.assertNotIn(STOP, self.rec.sent)
        self.drive(cover, ["10*79"])
        self.assertEqual(self.rec.sent[-1], STOP)

    def test_the_halt_before_turning_round_is_not_the_end_of_the_drive(self):
        cover = self.make_software()
        cover.on_own(frame(DOWN))
        cover.set_position(80)
        cover.on_own(frame("*#2*21*10*12*60*001*0##"))      # still on its way down
        cover.on_own(frame(STOP))
        self.drive(cover, ["10*55"] * 5)                    # takes its time
        cover.on_own(frame(UP))
        self.drive(cover, ["11*60", "11*70", "11*79"])
        self.assertEqual(self.rec.sent[-1], STOP)

    def test_a_new_target_right_where_it_is_stops_it(self):
        # "Already there" left the order before that one running: on the way to
        # 80 % and told to stay at 50, the shutter went on to 80.
        cover = self.make_software()
        cover.set_position(80)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))
        cover.on_own(frame(UP))
        self.drive(cover, ["11*30", "11*49"])
        cover.set_position(50)
        self.rec.clear()
        cover.on_own(frame("*#2*21*10*11*50*001*0##"))
        self.assertEqual((self.rec.sent, cover._target), ([STOP], None))

    def test_a_new_target_before_the_motor_starts_counts_as_well(self):
        cover = self.make_software()
        cover.set_position(80)
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))      # the order is out ...
        cover.set_position(15)
        self.rec.clear()
        cover.on_own(frame("*#2*21*10*10*15*001*0##"))      # ... and nothing moves yet
        self.assertEqual((self.rec.sent, cover._target), ([STOP], None))

    def test_back_to_the_end_position_it_has_just_left(self):
        for leaving, position, target, sent in ((DOWN, "12*100", 100, [UP]), (UP, "11*0", 0, [DOWN])):
            with self.subTest(target=target):
                cover = self.make(position_feedback=True)
                cover.on_own(frame(leaving))
                cover._pending_target = target
                self.rec.clear()
                cover.on_own(frame(f"*#2*21*10*{position}*001*0##"))
                self.assertEqual(self.rec.sent, sent)

    def test_the_last_percent_by_hand(self):
        # "Within one percent" is there - but not at an end position, and the
        # way there costs one frame.  Never past the end the other way round.
        for current, target, sent in (("1", 0, [DOWN]), ("99", 100, [UP]), ("2", 1, [DOWN]),
                                      ("0", 1, []), ("100", 99, []), ("0", 0, []),
                                      ("100", 100, []), ("50", 51, [])):
            with self.subTest(current=current, target=target):
                cover = self.make(position_feedback=True)
                cover._pending_target = target
                self.rec.clear()
                cover.on_own(frame(f"*#2*21*10*10*{current}*001*0##"))
                self.assertEqual(self.rec.sent, sent)
                self.assertIsNone(cover._target)

    def test_turning_round_behind_a_gateway_that_repeats_the_command(self):
        # Asked to turn round, the actuator stops first.  With the command repeated
        # before that, the start that followed passed for one of the wall switch:
        # the drive was let go, and the shutter ran on to the end.
        cover = self.make_software()
        cover.on_command(cover.command_topic, "CLOSE")
        cover.on_own(frame(DOWN))
        self.seconds(cover, 5)
        cover.set_position(70)
        self.says(cover, "12*60")
        self.rec.clear()
        cover.on_own(frame(UP))                             # the command once more
        self.rec.advance(0.1)
        cover.on_own(frame(STOP))
        self.seconds(cover, 1)
        self.says(cover, "10*59")
        cover.on_own(frame(UP))
        for position in (63, 67, 70):
            self.seconds(cover, 1)
            self.assertEqual(self.commands(), [])
            self.says(cover, f"11*{position}")
        self.assertEqual(self.commands(), [STOP])

    def test_the_motor_sets_off_after_the_gateway_has_repeated_the_command(self):
        # "Stands", said the answer in between.  Then the start itself passed for
        # one of the wall switch, and the shutter ran on to the end.
        for later in (0.4, 1.5):
            with self.subTest(later=later):
                cover = self.make_software()
                cover.set_position(50)
                self.says(cover, "10*15")
                cover.on_own(frame(UP))                     # the command once more
                self.says(cover, "10*15")
                self.rec.advance(later)
                self.says(cover, "10*15")
                cover.on_own(frame(UP))
                self.drive(cover, ["11*25", "11*40", "11*49"])
                self.assertEqual(self.commands(), [UP, STOP])


class TestOneOrderAfterTheOther(CoverTestCase):
    """What an order leaves behind for the next one: nothing."""

    def at_15(self, **config) -> Cover:
        cover = self.make(**{"position_feedback": True, **config})
        self.says(cover, "10*15")
        self.rec.advance(60.0)
        self.rec.clear()
        return cover

    def goto(self, target: int) -> str:
        return f"*#2*21*#11#001#1*{target}##"

    def test_a_button_ends_a_position_order(self):
        cover = self.at_15()
        cover.set_position(40)
        cover.on_command(cover.command_topic, "STOP")
        self.seconds(cover, 20)
        self.assertEqual(self.rec.sent, [self.goto(40), STOP])

        cover = self.at_15()
        cover.set_position(40)
        cover.on_command(cover.command_topic, "OPEN")
        cover.on_own(frame(UP))
        self.seconds(cover, 20)
        cover.on_own(frame(STOP))
        self.says(cover, "10*100")
        self.seconds(cover, 20)
        self.assertEqual(self.rec.sent, [self.goto(40), UP, ASK])

    def test_an_order_does_not_outlive_the_travel_it_waited_for(self):
        # The link was gone for minutes, and then the shutter stands somewhere
        # else.  A minute is a long travel; what is older than any is history.
        for minutes, carried_out in ((1, True), (4, False)):
            with self.subTest(minutes=minutes):
                cover = self.at_15()
                cover.on_own(frame(UP))                 # somebody at the wall switch
                cover.set_position(40)
                self.seconds(cover, minutes * 60)
                self.says(cover, "10*100")
                self.assertEqual(self.shown(), ("open", "100"))
                self.rec.clear()
                self.seconds(cover, 20)
                self.assertEqual(DOWN in self.rec.sent, carried_out)

    def test_a_button_ends_a_drive_that_is_still_asking(self):
        cover = self.at_15(position_control="software")
        cover.set_position(40)
        cover.on_command(cover.command_topic, "CLOSE")
        self.says(cover, "10*15")
        self.seconds(cover, 20)
        self.assertEqual(self.rec.sent, [ASK, DOWN])

    def test_a_new_position_ends_the_drive_by_hand(self):
        # It would have stopped at the old target on the way to the new one.
        for config, target in (({}, 80), ({"position_control": "software"}, 100)):
            with self.subTest(target=target):
                cover = self.at_15(**config)
                cover.set_position(40)
                while UP not in self.rec.sent:
                    self.seconds(cover, 1)
                    self.says(cover, "10*15")
                cover.on_own(frame(UP))
                self.says(cover, "11*25")
                self.rec.clear()
                cover.set_position(target)
                for position in (30, 38, 42, 50):
                    self.seconds(cover, 1)
                    self.says(cover, f"11*{position}")
                self.assertNotIn(STOP, self.rec.sent)

    def test_next_to_an_end_position_means_the_end_position(self):
        for target, sent in ((99, UP), (1, DOWN)):
            with self.subTest(target=target):
                cover = self.at_15(position_control="software")
                cover.set_position(target)
                self.assertEqual(self.rec.sent, [sent])
                cover = self.at_15()                        # and one that ignores the command
                cover.set_position(target)
                self.seconds(cover, 4)
                self.says(cover, "10*15")
                self.seconds(cover, 20)
                self.assertEqual(self.rec.sent, [self.goto(target), ASK, sent])

    def test_a_refused_question_is_asked_again(self):
        # From memory it would set off three seconds late, and maybe the wrong way.
        cover = self.at_15(position_control="software")
        cover.set_position(40)
        self.rec.advance(0.1)
        cover.tick()                            # the answer may be on its way
        self.assertEqual(self.rec.sent, [ASK])
        self.seconds(cover, 2)
        self.assertEqual(self.rec.sent, [ASK] * 3)
        self.says(cover, "10*60")
        self.assertEqual(self.commands(), [DOWN])

    def test_until_it_is_answered_the_order_before_is_history(self):
        # Refused, it was given once more: the shutter set off the wrong way.  After a
        # hand at the wall switch it was let go of instead, and the new one with it.
        for wall, answer, then in ((None, "10*50", UP), (UP, "11*75", DOWN)):
            with self.subTest(wall=wall):
                cover = self.at_15(position_control="software")
                self.says(cover, "10*50")
                self.rec.clear()
                cover.set_position(30)
                self.says(cover, "10*50")
                self.seconds(cover, 1)
                if wall:
                    cover.on_own(frame(wall))
                self.seconds(cover, 1)
                self.rec.advance(0.5)
                cover.set_position(60)
                self.seconds(cover, 2)
                self.says(cover, answer)
                self.assertEqual(self.commands(), [DOWN, then])

    def test_the_wall_switch_while_the_question_is_open(self):
        # It counted as answered by the memory three seconds later - or by the first
        # answer - and the motor turned round against the hand.  But a start frame may
        # be from before the order: of many shutters on one central button, say.
        for config, asked_after in (({"position_control": "software"}, 0), ({}, 4)):
            for later, answer, sent in ((1.2, "", []), (1.2, "12*12", []), (0.8, "12*14", [UP])):
                with self.subTest(config=config, later=later, answer=answer):
                    cover = self.at_15(**config)
                    cover.set_position(40)
                    self.seconds(cover, asked_after)
                    self.assertEqual(self.rec.sent[-1], ASK)
                    self.rec.advance(later)
                    cover.on_own(frame(DOWN))
                    if answer:
                        self.says(cover, answer)
                    self.seconds(cover, 6)
                    self.assertEqual(self.commands()[:1], sent)

    def test_the_answer_is_waited_for(self):
        for config, asked_after in (({"position_control": "software"}, 0), ({}, 4)):
            with self.subTest(config=config):
                cover = self.at_15(**config)
                cover.set_position(40)
                self.seconds(cover, asked_after)
                self.assertEqual(self.rec.sent[-1], ASK)
                self.seconds(cover, 2)
                self.assertEqual(self.commands(), [])
                self.says(cover, "10*60")
                self.assertEqual(self.commands(), [DOWN])

    def test_there_already_nothing_is_left_to_do(self):
        cover = self.at_15()
        cover.set_position(15)
        self.says(cover, "10*15")
        self.seconds(cover, 20)
        self.assertEqual(self.rec.sent, [self.goto(15)])

    def test_passing_by_is_not_arriving(self):
        # Opened at the wall, and it does not hear the order on the way.
        cover = self.at_15()
        cover.on_own(frame(UP))
        cover.set_position(50)
        self.says(cover, "11*50")
        self.seconds(cover, 12)
        cover.on_own(frame(STOP))
        self.says(cover, "10*100")
        self.seconds(cover, 4)
        self.says(cover, "10*100")
        self.assertEqual(self.commands(), [DOWN])

    def test_overtaken_orders_are_forgotten_once_it_stands(self):
        # Sent to 30 and on to 70, yesterday.  Today somebody stops it at 30.
        cover = self.at_15()
        cover.set_position(30)
        cover.on_own(frame(UP))
        cover.set_position(70)
        self.says(cover, "11*20", "10*70")
        cover.on_own(frame(STOP))
        self.seconds(cover, 60)
        cover.on_own(frame(DOWN))
        cover.set_position(0)
        self.says(cover, "12*60")
        cover.on_own(frame(STOP))
        self.says(cover, "10*30")
        self.rec.clear()
        self.seconds(cover, 5)
        self.says(cover, "10*30")
        self.seconds(cover, 20)
        self.assertEqual(self.commands(), [])

    def test_the_second_drive_starts_afresh(self):
        # Answers that say "stopped" all the way: only the numbers tell.
        cover = self.at_15(position_control="software")
        for start, target in ((15, 40), (40, 80)):
            cover.set_position(target)
            self.says(cover, f"10*{start}")
            for position in range(start + 5, target + 1, 5):
                self.seconds(cover, 1)
                self.says(cover, f"10*{position}")
        self.assertEqual(self.commands(), [UP, STOP, UP, STOP])
        # And not off at once: it is told again, as the first time.
        cover.set_position(20)
        self.says(cover, "10*80")
        for _ in range(4):
            self.seconds(cover, 1)
            self.says(cover, "10*80")
        self.assertEqual(self.commands()[4:], [DOWN, DOWN])

    def test_every_order_may_come_back_once(self):
        cover = self.at_15(position_control="software")
        for _ in range(2):
            self.rec.clear()
            cover.set_position(40)
            self.says(cover, "10*15")
            cover.on_own(frame(UP))
            self.rec.depth = 40
            self.seconds(cover, 20)
            self.rec.depth = 0
            self.says(cover, "11*90")
            for raw in (STOP, DOWN):
                cover.on_own(frame(raw))
            self.says(cover, "12*41")
            self.assertEqual(self.commands(), [UP, DOWN, STOP])
            cover.on_own(frame(STOP))
            self.says(cover, "10*15")
            self.seconds(cover, 10)

    def test_a_slow_one_is_not_given_up(self):
        cover = self.at_15(position_control="software")
        cover.set_position(80)
        self.says(cover, "10*15")
        for position in (20, 30, 40, 50, 60, 70, 79):
            self.assertEqual(self.commands(), [UP])
            for _ in range(3):
                self.seconds(cover, 1)
                self.says(cover, f"10*{position}")
        self.assertEqual(self.commands(), [UP, STOP])

    def test_stopped_at_the_wall_the_numbers_stand_still(self):
        cover = self.at_15(position_control="software")
        cover.set_position(80)
        self.says(cover, "10*15")
        for position in (20, 30, 40, 40, 40, 40, 40, 40, 60, 79, 90, 100):
            self.seconds(cover, 1)
            self.says(cover, f"10*{position}")
        self.assertEqual((self.commands(), cover._target), ([UP], None))

    def test_a_hand_at_the_wall_before_our_order_gets_through(self):
        # Then ours is the later one.
        cover = self.at_15(position_control="software")
        cover.set_position(80)
        self.says(cover, "10*15")
        for raw in (DOWN, STOP, UP):
            cover.on_own(frame(raw))
        for position in (30, 50, 79):
            self.seconds(cover, 1)
            self.says(cover, f"11*{position}")
        self.assertEqual(self.commands(), [UP, STOP])

    def test_a_new_order_has_its_time_to_set_off(self):
        # Stopped at the wall, and then sent the other way.  An answer from
        # before the motor started must not end that at once.
        cover = self.at_15(position_control="software")
        cover.set_position(80)
        self.says(cover, "10*15")
        cover.on_own(frame(UP))
        self.says(cover, "11*40")
        cover.on_own(frame(STOP))
        self.says(cover, "10*40")
        self.seconds(cover, 3)
        cover.set_position(20)
        self.says(cover, "10*40")
        cover.on_own(frame(DOWN))
        for answer in ("10*40", "12*30", "12*20"):
            self.seconds(cover, 1)
            self.says(cover, answer)
        self.assertEqual(self.commands(), [UP, DOWN, STOP])

    def test_the_wall_before_the_answer_does_not_end_the_next_order(self):
        cover = self.at_15(position_control="software")
        cover.set_position(40)
        self.says(cover, "10*15")
        cover.on_own(frame(UP))
        self.says(cover, "11*40")
        cover.on_own(frame(STOP))
        self.says(cover, "10*40")
        cover.set_position(80)
        cover.on_own(frame(DOWN))
        self.says(cover, "12*38")
        self.assertEqual(self.commands(), [UP, STOP, UP])

    def test_moving_again_the_question_about_the_stop_is_moot(self):
        cover = self.at_15()
        cover.on_own(frame(UP))
        cover.on_own(frame(STOP))
        cover.on_own(frame(UP))
        self.seconds(cover, 20)
        self.assertEqual((self.rec.sent, self.last("state")), ([ASK], "opening"))

    def test_one_that_cannot_tell_is_left_where_the_wall_stopped_it(self):
        cover = self.make(travel_time=50, position_control="native")
        cover.on_own(frame(UP))
        self.seconds(cover, 5)
        cover.set_position(90)
        self.seconds(cover, 5)
        cover.on_own(frame(STOP))
        self.seconds(cover, 20)
        self.assertEqual(self.rec.sent, [self.goto(90)])


class TestTracking(CoverTestCase):
    """Open and close are not watched second by second.

    "Opening" is all there is to say while the motor runs; when it stops, one
    request fetches the position.  Before, every travel put a request per
    second on the bus - forty shutters closing at dusk, forty requests a second.
    """

    def make_reporting(self, position: str = "100") -> Cover:
        cover = self.make()
        cover.on_own(frame(f"*#2*21*10*10*{position}*001*0##"))      # it knows where it is
        self.rec.advance(60.0)                                       # ... and that was a while ago
        self.rec.clear()
        return cover

    def travel(self, cover: Cover, seconds: int) -> None:
        for _ in range(seconds):
            self.rec.advance(1.0)
            cover.tick()

    def test_a_travel_is_not_polled(self):
        cover = self.make_reporting()
        cover.on_own(frame(DOWN))                   # wall switch or Home Assistant
        self.assertEqual(self.last("state"), "closing")
        self.travel(cover, 25)
        self.assertEqual(self.rec.sent, [], "a plain close was polled")
        self.assertEqual((self.last("state"), self.last("position")), ("closing", "99"))

    def test_leaving_an_end_position_frees_the_button_back(self):
        # At 100 % Home Assistant takes a shutter for fully open and locks its
        # open button, at 0 % the close button.  The position is not followed
        # any more, so the way back was locked for the whole travel.
        for start, command, shown in (("100", DOWN, "99"), ("0", UP, "1"),
                                      ("100", UP, "100"), ("0", DOWN, "0"), ("60", DOWN, "60")):
            with self.subTest(start=start, command=command):
                cover = self.make_reporting(start)
                cover.on_own(frame(command))
                self.assertEqual(self.last("position"), shown)
                self.travel(cover, 10)
                self.assertEqual(self.last("position"), shown)

    def test_the_position_is_fetched_once_when_the_motor_stops(self):
        cover = self.make_reporting()
        cover.on_own(frame(DOWN))
        self.travel(cover, 25)
        cover.on_own(frame(STOP))
        self.assertEqual(self.rec.sent, [ASK])
        # Not "open at 100 %" for the blink of an eye - that was before the
        # travel, and an automation would take it at its word.
        self.assertEqual((self.last("state"), self.last("position")), ("closing", "99"))
        cover.on_own(frame("*#2*21*10*10*0*001*0##"))
        self.assertEqual((self.last("state"), self.last("position")), ("closed", "0"))
        self.travel(cover, 10)
        self.assertEqual(self.rec.sent, [ASK], "asked again although the answer came")

    def test_a_stop_half_way_shows_where_it_stopped(self):
        cover = self.make_reporting("0")
        cover.on_own(frame(UP))
        self.travel(cover, 8)
        cover.on_own(frame(STOP))
        cover.on_own(frame("*#2*21*10*10*37*001*0##"))
        self.assertEqual((self.last("state"), self.last("position")), ("open", "37"))

    def test_an_arrival_the_actuator_announced_itself_is_not_asked_for_again(self):
        # Measured: "50 %, stopped" a tenth of a second before the stop frame.
        cover = self.make_reporting()
        cover.on_own(frame(DOWN))
        self.travel(cover, 11)
        cover.on_own(frame("*#2*21*10*10*50*001*0##"))
        cover.on_own(frame(STOP))
        self.assertEqual(self.rec.sent, [])
        self.assertEqual((self.last("state"), self.last("position")), ("open", "50"))

    def test_an_answer_from_the_last_seconds_is_not_where_it_stopped(self):
        # The look every 30 s hit the end of a 31-second travel: "closing at
        # 3 %" was taken for the end position, and the closed shutter stayed
        # "open at 3 %" until the next refresh round.
        cover = self.make_reporting()
        cover.on_own(frame(DOWN))
        self.travel(cover, int(cover_module.TRACKING_CHECK))
        cover.on_own(frame("*#2*21*10*12*3*001*0##"))
        self.rec.clear()
        self.rec.advance(1.0)
        cover.on_own(frame(STOP))
        self.assertEqual(self.rec.sent, [ASK])
        cover.on_own(frame("*#2*21*10*10*0*001*0##"))
        self.assertEqual((self.last("state"), self.last("position")), ("closed", "0"))

    def test_an_answer_from_before_the_start_is_not_believed(self):
        # Turned round on its way it stops first, and is asked where.  The answer came
        # after the start the other way: "open" for the whole travel - and the slats
        # of a scene turned in the middle of it, which was the end of it.
        cover = self.make(position_feedback=True, tilt_time=1.0)
        cover.on_own(frame(DOWN))
        self.seconds(cover, 5)
        cover.on_own(frame(STOP))
        cover.on_own(frame(UP))
        self.says(cover, "10*80")
        self.assertEqual(self.shown(), ("opening", "80"))
        cover.set_tilt(50)
        self.rec.clear()
        self.seconds(cover, 3)
        self.assertEqual(self.rec.sent, [ASK], "one look in a moment")
        self.says(cover, "11*90")
        self.seconds(cover, 3)
        self.assertEqual((self.rec.sent, self.last("state")), ([ASK], "opening"))
        cover.on_own(frame(STOP))
        self.says(cover, "10*100")
        self.seconds(cover, 3)
        self.assertEqual((self.commands(), self.last("tilt")), ([DOWN, STOP], "50"))

    def test_an_answer_from_before_the_stop_is_not_believed(self):
        # The look every 30 s hit the end of a 30-second travel, and the stop frame came
        # in first.  "It moves" was taken for the start of the travel to 30 % that had
        # been ordered on the way, and the shutter stayed shut.
        for known in (True, False):
            with self.subTest(known=known):
                cover = self.make(position_feedback=known)
                cover.on_own(frame(DOWN))
                self.seconds(cover, 5)
                cover.set_position(30)
                self.seconds(cover, 25)
                self.rec.clear()
                cover.on_own(frame(STOP))
                self.rec.advance(0.2)
                self.says(cover, "12*1")
                self.assertEqual(self.rec.sent, [ASK])
                self.says(cover, "10*0")
                self.assertEqual(self.shown(), ("closed", "0"))
                self.seconds(cover, 4)
                self.says(cover, "10*0")
                self.assertEqual(self.commands(), [UP])

    def test_right_after_a_stop_it_may_move_again(self):
        for name, start, frames, later, answers, there in (
                ("the other way", DOWN, (STOP,), 0.2, ("11*59", "11*60"), ("opening", "60")),
                ("a moment later", DOWN, (STOP,), 0.3, ("12*60",), ("closing", "60")),
                ("heard to start", DOWN, (STOP, DOWN), 0.2, ("12*60",), ("closing", "60")),
                # The gateway repeats the command, then the actuator pauses.
                ("turned round", UP, (DOWN, STOP), 0.2, ("12*60",), ("closing", "60"))):
            with self.subTest(name):
                cover = self.make(position_feedback=True)
                cover.on_own(frame(start))
                self.seconds(cover, 5)
                for raw in frames:
                    cover.on_own(frame(raw))
                self.rec.advance(later)
                self.says(cover, *answers)
                self.assertEqual(self.shown(), there)

    def test_right_after_a_stop_it_may_set_off_for_a_new_order(self):
        # In a scene for the whole house that order waits for its turn, and is new to the
        # actuator all the same.  Taken for carried out, or somebody who stops it at the
        # wall switch now would not have the last word.
        for waits in (0, 8):
            with self.subTest(waits=waits):
                cover = self.make(position_feedback=True)
                cover.on_own(frame(DOWN))
                self.seconds(cover, 5)
                cover.set_position(30)
                self.rec.depth = 9
                self.seconds(cover, waits)
                self.rec.depth = 0
                self.rec.advance(0.9)
                cover.on_own(frame(STOP))
                self.rec.advance(0.2)
                self.says(cover, "12*60")
                self.assertEqual(self.shown(), ("closing", "60"))
                cover.on_own(frame(STOP))
                self.says(cover, "10*58")
                self.seconds(cover, 10)
                self.assertEqual(self.commands(), [])

    def test_right_after_a_stop_it_may_set_off_for_the_next_order(self):
        cover = self.make(position_feedback=True)
        cover.on_own(frame(DOWN))
        self.seconds(cover, 5)
        cover.on_own(frame(STOP))
        self.rec.advance(0.05)
        cover.on_command(cover.command_topic, "CLOSE")
        self.rec.advance(0.15)
        self.says(cover, "12*60")
        self.assertEqual(self.shown(), ("closing", "60"))

    def test_a_short_travel_announces_its_arrival_too(self):
        # It names another position than the one it set off from, so nobody asked
        # that before the start: nothing to wait for, and nothing left to ask.
        for inverted, there in ((False, "54"), (True, "46")):
            for first in (UP, "*#2*21*10*11*50*001*0##"):
                with self.subTest(inverted=inverted, first=first):
                    cover = self.make(position_feedback=True, invert_position=inverted)
                    self.says(cover, "10*50")
                    self.rec.advance(60.0)
                    self.rec.clear()
                    cover.on_own(frame(first))
                    cover.on_own(frame(UP))
                    self.rec.advance(1.2)
                    self.says(cover, "10*54")
                    self.assertEqual(self.shown(), ("open", there))
                    cover.on_own(frame(STOP))
                    self.seconds(cover, 40)
                    self.assertEqual(self.rec.sent, [])

    def test_turned_round_no_answer_is_news(self):
        # The gateway has only repeated the command.  And the position at hand is the
        # one from before the travel down, not the one it turns round at.
        cover = self.make_reporting()
        cover.on_own(frame(DOWN))
        self.seconds(cover, 8)
        cover.on_own(frame(UP))
        self.says(cover, "10*46")
        self.assertEqual(self.shown(), ("opening", "46"))

    def test_an_answer_without_a_position_right_after_the_start(self):
        cover = self.make_reporting("40")
        cover.on_own(frame(UP))
        cover.on_own(frame("*#2*21*10*10##"))
        self.assertEqual(self.shown(), ("opening", "40"))

    def test_the_estimate_goes_on_from_such_an_answer(self):
        cover = self.make(travel_time=10)
        self.says(cover, "10*40")
        cover.on_own(frame(UP))
        self.rec.advance(1.0)
        self.says(cover, "10*40")
        self.seconds(cover, 1)
        self.assertEqual(self.shown(), ("opening", "50"))

    def test_stopped_at_once_and_the_stop_frame_got_lost(self):
        cover = self.make_reporting("40")
        cover.on_own(frame(UP))
        self.rec.advance(0.3)
        self.says(cover, "10*41")
        self.seconds(cover, 3)
        self.assertEqual(self.rec.sent, [ASK], "not only half a minute later")
        self.says(cover, "10*41")
        self.assertEqual(self.shown(), ("open", "41"))

    def test_a_second_stop_frame_changes_nothing(self):
        # It arrived before the answer and brought back "open at 100 %".
        cover = self.make_reporting()
        cover.on_own(frame(DOWN))
        self.travel(cover, 25)
        self.rec.published.clear()
        cover.on_own(frame(STOP))
        cover.on_own(frame(STOP))
        self.assertEqual(self.rec.sent, [ASK])
        self.assertNotIn(("myhome/cover/21/state", "open", True), self.rec.published)
        cover.on_own(frame("*#2*21*10*10*0*001*0##"))
        self.assertEqual(self.last("state"), "closed")

    def test_while_the_answer_may_still_come_nothing_is_settled(self):
        # Forty shutters that stop together ask forty times; at a slow gateway
        # the last one waits half a minute.
        cover = self.make_reporting()
        cover.on_own(frame(DOWN))
        self.travel(cover, 25)
        cover.on_own(frame(STOP))
        self.travel(cover, 30)
        self.assertEqual((self.last("state"), self.last("position")), ("closing", "99"))
        cover.on_own(frame("*#2*21*10*10*0*001*0##"))
        self.assertEqual((self.last("state"), self.last("position")), ("closed", "0"))

    def test_a_travel_time_that_is_too_short_does_not_close_it(self):
        # The clock was at the end while the shutter still moved - and stopped
        # half open.  "Closed" stayed until the next refresh round.
        cover = self.make(travel_time=25)
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
        self.rec.clear()
        cover.on_own(frame(DOWN))
        self.travel(cover, 27)
        self.assertEqual(self.last("state"), "closing")
        cover.on_own(frame(STOP))
        self.assertEqual(self.rec.sent, [ASK])
        cover.on_own(frame("*#2*21*10*10*16*001*0##"))
        self.assertEqual((self.last("state"), self.last("position")), ("open", "16"))

    def test_an_answer_that_does_not_come_is_asked_for_ever_less_and_then_let_go(self):
        # A gateway under load refuses for a while and not just once.  Asked
        # for only once more, every other closed shutter stayed "open" until
        # the next refresh round.
        cover = self.make_reporting()
        cover.on_own(frame(DOWN))
        self.travel(cover, 20)
        cover.on_own(frame(STOP))
        asked, let_go = [], None
        for second in range(1, 121):
            before = len(self.rec.sent)
            self.travel(cover, 1)
            asked += [second] * (len(self.rec.sent) - before)
            if let_go is None and self.last("state") != "closing":
                let_go = second
        self.assertEqual((asked, let_go), ([4, 11, 24, 49], 53))
        # Settled with what is known: it has left the end position.
        self.assertEqual((self.last("state"), self.last("position")), ("open", "99"))
        self.rec.clear()
        self.travel(cover, 60)
        self.assertEqual((self.rec.sent, self.rec.published), ([], []), "settled once more")

    def test_one_that_does_not_answer_at_all_is_waited_for_only_once(self):
        # A basic actuator with position_feedback in its entry refuses every
        # time: it would be "closing" for a minute after each travel.
        cover = self.make(position_feedback=True)

        def let_go() -> int:
            cover.on_own(frame(DOWN))
            self.travel(cover, 20)
            cover.on_own(frame(STOP))
            for second in range(1, 121):
                self.travel(cover, 1)
                if self.last("state") != "closing":
                    return second
            return 0

        self.assertEqual([let_go(), let_go(), let_go()], [53, 8, 8])
        # Nobody has ever said where it is.  "Open at 99 %" was shown for good,
        # closed or not; now a full travel is assumed, as for its likes.
        self.assertEqual((self.last("state"), self.last("position")), ("closed", "0"))
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))     # it can after all
        self.assertEqual(let_go(), 53)

    def test_a_stop_frame_that_got_lost_is_noticed(self):
        # Without it the shutter would stay "closing" until the next refresh
        # round.  One look every TRACKING_CHECK seconds - not one per second.
        cover = self.make_reporting()
        cover.on_own(frame(DOWN))
        self.travel(cover, int(cover_module.TRACKING_CHECK) - 1)
        self.assertEqual(self.rec.sent, [])
        self.travel(cover, 2)
        self.assertEqual(self.rec.sent, [ASK])
        cover.on_own(frame("*#2*21*10*10*0*001*0##"))       # it stopped long ago
        self.assertEqual((self.last("state"), self.last("position")), ("closed", "0"))
        self.travel(cover, 90)
        self.assertEqual(self.rec.sent, [ASK], "still looking after the stop")

    def test_a_long_travel_costs_a_frame_now_and_then(self):
        cover = self.make_reporting()
        cover.on_own(frame(DOWN))
        for second in range(1, 91):
            self.rec.advance(1.0)
            cover.tick()
            if second % 30 == 0:
                cover.on_own(frame("*#2*21*10*12*50*001*0##"))      # still moving
        self.assertEqual(self.rec.sent, [ASK] * 3)

    def test_the_look_waits_while_the_bus_is_busy(self):
        cover = self.make_reporting()
        cover.on_own(frame(DOWN))
        self.rec.depth = cover_module.MAX_QUEUE_FOR_POLLING + 1
        self.travel(cover, int(cover_module.TRACKING_CHECK) + 5)
        self.assertEqual(self.rec.sent, [])
        self.rec.depth = 0
        self.travel(cover, 1)
        self.assertEqual(self.rec.sent, [ASK])

    def test_a_basic_actuator_is_never_asked_while_it_travels(self):
        # It refuses the question - asked every second, three refusals in a
        # row made the address count as dead in the middle of its travel.
        cover = self.make(where="77")
        cover.on_own(frame("*2*1*77##"))
        self.travel(cover, 120)
        cover.on_own(frame("*2*0*77##"))
        self.assertEqual(self.rec.sent, [])
        self.assertEqual(self.rec.last("myhome/cover/77/state"), "open")

    def test_tracking_gives_up_eventually(self):
        cover = self.make_reporting()
        cover.on_own(frame(DOWN))
        self.rec.advance(cover_module.TRACKING_TIMEOUT + 1)
        cover.tick()
        self.rec.clear()
        self.travel(cover, 60)
        self.assertEqual(self.rec.sent, [])

    def test_the_status_answer_of_a_refresh_round_asks_nothing(self):
        # "*2*0*21##" also is what a shutter at rest answers when asked.
        cover = self.make_reporting()
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
        cover.on_own(frame(STOP))
        cover.on_own(frame(STOP))
        self.assertEqual(self.rec.sent, [])
        self.assertEqual(self.last("state"), "open")

    def test_the_end_of_a_travel_nobody_saw_begin_is_looked_into(self):
        # The link was gone for a second just when the wall switch was pressed.
        # "Stopped" said nothing, and it stayed "open" until its turn in the
        # refresh round.
        cover = self.make_reporting()
        cover.on_own(frame(STOP))
        self.assertEqual(self.rec.sent, [ASK])
        cover.on_own(frame("*#2*21*10*10*0*001*0##"))
        self.assertEqual(self.shown(), ("closed", "0"))

    def test_somebody_who_keeps_asking_does_not_make_us_ask_as_often(self):
        # A panel on the bus that asks every shutter once a minute.
        cover = self.make_reporting()
        for _minute in range(10):
            cover.on_own(frame(STOP))
            cover.on_own(frame("*#2*21*10*10*100*001*0##"))
            self.travel(cover, 60)
        self.assertEqual(self.rec.sent, [ASK] * 2)

    def test_one_that_never_said_where_it_is_is_not_asked_then(self):
        # Unanswered, that question ends in "a full travel is assumed" - for a
        # shutter that has not moved at all.
        cover = self.make(position_feedback=True)
        cover.on_own(frame(UP))
        cover.on_own(frame(STOP))
        self.travel(cover, 90)
        self.assertEqual(self.last("state"), "open")
        self.rec.clear()
        cover.on_own(frame(STOP))
        self.travel(cover, 90)
        self.assertEqual(self.rec.sent, [])
        self.assertNotEqual(self.last("state"), "closed")

    def test_state_codes_of_dimension_10(self):
        cover = self.make()
        for position in ("03", "10", "17"):
            cover.on_own(frame(f"*#2*21*10*11*{position}*001*0##"))
        self.assertEqual((self.last("state"), self.last("position")), ("opening", "17"))
        cover.on_own(frame("*#2*21*10*10*21*001*0##"))
        self.assertEqual((self.last("state"), self.last("position")), ("open", "21"))
        cover.on_own(frame("*#2*21*10*12*05*001*0##"))
        self.assertEqual(self.last("state"), "closing")
        cover.on_own(frame("*#2*21*10*10*0*001*0##"))
        self.assertEqual(self.last("state"), "closed")


class TestSlats(CoverTestCase):
    def blind(self) -> Cover:
        return Cover(self.ctx, {"where": "23", "tilt_time": 1.0})

    def test_slats_are_turned_with_a_short_impulse(self):
        blind = self.blind()
        blind.on_command(blind.set_tilt_topic, "100")      # 50 -> 100: half a turn
        self.assertEqual(self.rec.sent, ["*2*1*23##"])
        self.assertEqual(self.rec.last("myhome/cover/23/tilt"), "100")
        self.rec.advance(0.4)
        self.assertEqual(self.rec.sent, ["*2*1*23##"])
        self.rec.advance(0.2)
        self.assertEqual(self.rec.sent, ["*2*1*23##", "*2*0*23##"])
        # An actuator that cannot tell where it is refuses the question for it.
        # It is asked whether it moves: that one it answers.
        self.rec.advance(cover_module.TILT_SETTLE + 0.1)
        self.assertEqual(self.rec.sent[-1], "*#2*23##")

    def test_the_stop_button_of_the_slat_row_stops(self):
        blind = self.blind()
        blind.on_command(blind.set_tilt_topic, "STOP")
        self.assertEqual(self.rec.sent, ["*2*0*23##"])

    def test_stopped_half_way_the_slats_stand_half_way(self):
        blind = self.blind()
        blind.on_command(blind.set_tilt_topic, "100")
        blind.on_own(frame("*2*1*23##"))
        self.rec.advance(0.2)
        blind.on_command(blind.set_tilt_topic, "STOP")
        blind.on_own(frame("*2*0*23##"))
        self.assertEqual(self.rec.last("myhome/cover/23/tilt"), "70")

    def test_an_overtaken_impulse_does_not_stop_the_next_command(self):
        blind = self.blind()
        blind.on_command(blind.set_tilt_topic, "100")
        blind.on_command(blind.command_topic, "OPEN")
        self.rec.advance(2.0)
        self.assertEqual(self.rec.sent, ["*2*1*23##", "*2*1*23##"])
        blind.on_own(frame("*2*1*23##"))                    # a travel, no twitch any more
        self.assertEqual(self.rec.last("myhome/cover/23/state"), "opening")

    def test_without_slats_nothing_is_turned(self):
        cover = self.make()
        with self.assertLogs(cover_module._LOGGER, "WARNING"):
            cover.on_command(cover.set_tilt_topic, "40")
        self.assertEqual((self.rec.sent, self.rec.published, cover.tilt), ([], [], 50))

    def test_a_tilt_impulse_is_not_reported_as_travel(self):
        blind = self.blind()
        blind.on_command(blind.set_tilt_topic, "0")
        blind.on_own(frame("*2*2*23##"))                   # the echo of the impulse
        self.assertNotEqual(self.rec.last("myhome/cover/23/state"), "closing")

    def test_travelling_puts_the_slats_in_their_end_position(self):
        blind = self.blind()
        blind.on_own(frame("*2*2*23##"))
        self.assertEqual(self.rec.last("myhome/cover/23/tilt"), "0")
        blind.on_own(frame("*2*1*23##"))
        self.assertEqual(self.rec.last("myhome/cover/23/tilt"), "100")

    def test_a_tiny_change_needs_no_impulse(self):
        blind = self.blind()
        blind.set_tilt(55)
        self.assertEqual(self.rec.sent, [])
        self.assertEqual(self.rec.last("myhome/cover/23/tilt"), "55")


class TestSlatsAndTravel(CoverTestCase):
    """A scene orders both at once: first the position, a moment later the slats.

    The impulse for the slats ended the travel before it had begun: the blind
    stayed where it was, with its slats turned.
    """

    GOTO_30 = "*#2*21*#11#001#1*30##"

    def blind(self, **config) -> Cover:
        cover = self.make(tilt_time=1.0, **config)
        if not config.get("travel_time") and config.get("position_feedback"):
            cover.on_own(frame("*#2*21*10*10*100*001*0##"))
            self.rec.advance(60.0)
        self.rec.clear()
        return cover

    def arrive(self, cover: Cover, position: int) -> None:
        cover.on_own(frame(f"*#2*21*10*10*{position}*001*0##"))
        cover.on_own(frame(STOP))

    def test_the_slats_wait_for_the_end_of_the_travel(self):
        cover = self.blind(position_feedback=True)
        cover.on_command(cover.set_position_topic, "30")
        cover.on_command(cover.set_tilt_topic, "50")
        self.assertEqual(self.rec.sent, [self.GOTO_30])
        self.rec.advance(0.2)
        cover.on_own(frame(DOWN))
        self.seconds(cover, 17)
        self.assertEqual(self.commands(), [], "the impulse went out during the travel")
        self.arrive(cover, 30)
        self.seconds(cover, 3)
        # Going down closed them: half a turn back up, and stop.
        self.assertEqual(self.commands(), [UP, STOP])
        self.assertEqual(self.last("tilt"), "50")

    def test_the_same_when_the_add_on_drives_itself(self):
        cover = self.blind(position_feedback=True, position_control="software")
        cover.set_position(30)
        cover.set_tilt(50)
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
        cover.on_own(frame(DOWN))
        for position in (90, 60, 31):
            self.seconds(cover, 1)
            cover.on_own(frame(f"*#2*21*10*12*{position}*001*0##"))
        self.seconds(cover, 1)
        self.assertEqual(self.commands(), [DOWN, STOP])
        cover.on_own(frame(STOP))
        cover.on_own(frame("*#2*21*10*10*29*001*0##"))
        self.seconds(cover, 3)
        self.assertEqual(self.commands(), [DOWN, STOP, UP, STOP])

    def test_the_same_when_the_actuator_ignores_the_position(self):
        cover = self.blind(position_feedback=True)
        cover.set_position(30)
        cover.set_tilt(50)
        with self.assertLogs(cover_module._LOGGER, "INFO"):
            self.seconds(cover, int(cover_module.NATIVE_GRACE) + 1)
        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
        self.assertEqual(self.commands(), [DOWN])

    def test_closing_and_turning_the_slats_of_a_basic_actuator(self):
        cover = self.blind()
        cover.on_command(cover.command_topic, "CLOSE")
        cover.on_command(cover.set_tilt_topic, "50")
        self.seconds(cover, 1)
        self.assertEqual(self.commands(), [DOWN])
        cover.on_own(frame(DOWN))
        self.seconds(cover, 25)
        self.assertEqual(self.commands(), [DOWN])
        cover.on_own(frame(STOP))
        self.seconds(cover, 3)
        self.assertEqual(self.commands(), [DOWN, UP, STOP])
        self.assertEqual((self.last("state"), self.last("tilt")), ("closed", "50"))

    def test_with_a_travel_time_the_motor_counts_and_not_the_clock(self):
        # The clock is at the end a little early; an impulse then would turn
        # the running motor round.
        cover = self.blind(travel_time=20)
        cover.on_command(cover.command_topic, "CLOSE")
        cover.on_command(cover.set_tilt_topic, "50")
        cover.on_own(frame(DOWN))
        self.seconds(cover, 24)
        self.assertEqual((self.commands(), self.last("state")), ([DOWN], "closed"))
        cover.on_own(frame(STOP))
        self.seconds(cover, 3)
        self.assertEqual(self.commands(), [DOWN, UP, STOP])

    def test_already_there_only_the_slats_turn(self):
        # No travel, so no stop frame either.
        for command, topic in (("OPEN", "command_topic"), ("100", "set_position_topic")):
            with self.subTest(command=command):
                cover = self.blind(position_feedback=True)
                cover.on_command(getattr(cover, topic), command)
                cover.on_command(cover.set_tilt_topic, "0")
                for _ in range(12):
                    self.seconds(cover, 1)
                    if self.rec.sent[-1] == ASK:
                        cover.on_own(frame("*#2*21*10*10*100*001*0##"))
                self.assertEqual(self.commands()[-2:], [DOWN, STOP])
                self.assertEqual(self.last("tilt"), "0")

    def test_whoever_stops_it_on_the_way_stops_the_slats_too(self):
        cover = self.blind(position_feedback=True)
        cover.set_position(30)
        cover.set_tilt(50)
        cover.on_own(frame(DOWN))
        self.seconds(cover, 8)
        cover.on_own(frame(STOP))
        cover.on_own(frame("*#2*21*10*10*68*001*0##"))
        self.seconds(cover, 30)
        self.assertEqual(self.commands(), [])

    def test_an_angle_after_a_stop_at_the_wall(self):
        # For three seconds the drive waits whether it goes on.  An angle ordered in
        # that time passed for one meant for its target, and nothing turned.
        cover = self.blind(position_feedback=True, position_control="software")
        cover.set_position(20)
        self.says(cover, "10*100")
        cover.on_own(frame(DOWN))
        for position in (96, 88, 80):
            self.seconds(cover, 1)
            self.says(cover, f"12*{position}")
        cover.on_own(frame(STOP))
        self.says(cover, "10*76")
        self.seconds(cover, 1)
        cover.set_tilt(60)
        for _ in range(6):
            self.says(cover, "10*76")
            self.seconds(cover, 1)
        self.assertEqual((self.commands(), self.last("tilt")), ([DOWN, UP, STOP], "60"))

    def test_an_angle_during_the_drive_is_for_its_target(self):
        # ... and the slats stay as they are when somebody stops it before that.
        cover = self.blind(position_feedback=True, position_control="software")
        cover.set_position(80)
        self.says(cover, "10*50")
        cover.on_own(frame(UP))
        self.seconds(cover, 3)
        self.says(cover, "11*60")
        cover.on_own(frame(STOP))
        self.says(cover, "10*60")
        cover.set_position(20)                              # a scene, at once
        cover.set_tilt(30)
        self.says(cover, "10*60")
        cover.on_own(frame(DOWN))
        self.seconds(cover, 3)
        self.says(cover, "12*52")
        cover.set_tilt(60)
        cover.on_own(frame(STOP))
        for _ in range(8):
            self.says(cover, "10*50")
            self.seconds(cover, 1)
        self.assertEqual((self.commands(), self.last("tilt")), ([UP, DOWN], "0"))

    def test_an_angle_while_the_drive_turns_round(self):
        # That is no stop at the wall: the angle is for the target.
        cover = self.blind(position_feedback=True, position_control="software")
        cover.on_own(frame(UP))
        cover.set_position(20)
        self.says(cover, "11*70")
        cover.on_own(frame(DOWN))                           # the command once more
        cover.on_own(frame(STOP))
        cover.set_tilt(60)
        self.says(cover, "10*71")
        cover.on_own(frame(DOWN))
        for position in (66, 60, 54):
            self.seconds(cover, 1)
            self.says(cover, f"12*{position}")
        cover.on_own(frame(STOP))                           # but this is one
        for _ in range(8):
            self.says(cover, "10*50")
            self.seconds(cover, 1)
        self.assertEqual(self.commands(), [DOWN])

    def test_an_order_that_was_overtaken_may_begin_all_the_same(self):
        # It was out already.  Its start passed for one of the wall switch, and the
        # slats of the scene that had overtaken it were forgotten.
        for first, value in (("tilt", 100), ("position", 90)):
            with self.subTest(first=first):
                cover = self.blind(position_feedback=True)
                self.says(cover, "10*60")
                getattr(cover, f"set_{first}")(value)
                cover.on_command(cover.command_topic, "CLOSE")
                cover.set_tilt(50)
                self.rec.clear()
                cover.on_own(frame(UP))
                cover.on_own(frame(STOP))
                self.rec.advance(0.5)
                cover.on_own(frame(DOWN))
                self.seconds(cover, 15)
                self.arrive(cover, 0)
                self.seconds(cover, 3)
                self.assertEqual((self.commands(), self.last("tilt")), ([UP, STOP], "50"))

    def test_a_stop_from_home_assistant_does_not_stop_the_slats(self):
        # "Stop", and then the angle: it is not on its way anywhere any more.
        cover = self.blind(position_feedback=True)
        cover.on_command(cover.command_topic, "CLOSE")
        cover.on_own(frame(DOWN))
        self.seconds(cover, 8)
        cover.on_command(cover.command_topic, "STOP")
        cover.on_command(cover.set_tilt_topic, "40")
        cover.on_own(frame(STOP))
        self.says(cover, "10*68")
        self.seconds(cover, 3)
        self.assertEqual(self.commands(), [DOWN, STOP, UP, STOP])

    def test_the_slats_after_a_travel_from_the_wall_switch(self):
        cover = self.blind(position_feedback=True)
        for ordered, raw, turned in ((None, DOWN, UP), (30, UP, DOWN)):
            with self.subTest(ordered=ordered):
                if ordered is not None:                     # yesterday
                    cover.set_position(ordered)
                    cover.on_own(frame(DOWN))
                    self.says(cover, f"10*{ordered}")
                    cover.on_own(frame(STOP))
                    self.seconds(cover, 60)
                self.rec.clear()
                cover.on_own(frame(raw))
                cover.on_command(cover.set_tilt_topic, "40")
                self.seconds(cover, 8)
                cover.on_own(frame(STOP))
                self.says(cover, "10*68")
                self.seconds(cover, 3)
                self.assertEqual(self.commands(), [turned, STOP])

    def test_an_answer_ends_the_travel_as_well_as_a_stop_frame(self):
        cover = self.blind(position_feedback=True)
        cover.on_command(cover.command_topic, "CLOSE")
        cover.on_command(cover.set_tilt_topic, "50")
        cover.on_own(frame(DOWN))
        self.seconds(cover, 29)
        self.rec.clear()
        self.seconds(cover, 2)
        self.says(cover, "10*0")                            # the stop frame got lost
        self.seconds(cover, 5)
        self.assertEqual(self.rec.sent, [ASK, UP, STOP, ASK])

    def test_an_impulse_costs_one_question(self):
        cover = self.blind(position_feedback=True)
        cover.set_tilt(100)
        cover.on_own(frame(UP))                             # the echoes of the impulse
        self.rec.advance(0.5)
        cover.on_own(frame(STOP))
        self.seconds(cover, 3)
        self.assertEqual(self.rec.sent, [UP, STOP, ASK])

    def test_whoever_sends_it_on_by_hand_as_well(self):
        # A basic actuator does not say where it went - so not at all then.
        for config, end in (({}, []), ({"position_feedback": True},
                                       ["*#2*21*10*10*100*001*0##"])):
            with self.subTest(config=config):
                cover = self.blind(**config)
                cover.on_command(cover.command_topic, "CLOSE")
                cover.on_command(cover.set_tilt_topic, "50")
                for raw in (DOWN, STOP, UP):
                    cover.on_own(frame(raw))
                self.seconds(cover, 10)
                for raw in [STOP, *end]:
                    cover.on_own(frame(raw))
                self.seconds(cover, 30)
                self.assertEqual(self.commands(), [DOWN])

    def test_turning_round_at_the_wall_is_no_end_of_the_travel(self):
        # An actuator stops before it sets off the other way.  In between the
        # slats took their turn, and the stop of their impulse ended the travel
        # of the wall switch - or of the wind guard, for all blinds at once.
        for config in ({}, {"travel_time": 25}, {"position_feedback": True}):
            for looks in (1, 2):                            # that fall into the pause
                for ordered_in_between in (False, True):
                    with self.subTest(config=config, looks=looks, late=ordered_in_between):
                        cover = self.blind(**config)
                        cover.on_own(frame(DOWN))           # nobody here ordered that
                        if not ordered_in_between:
                            cover.set_tilt(50)
                        self.seconds(cover, 10)
                        cover.on_own(frame(STOP))
                        if "position_feedback" in config:
                            self.says(cover, "10*62")
                        self.rec.advance(0.1)
                        if ordered_in_between:              # "closed" - an automation
                            cover.set_tilt(50)
                        for _ in range(looks):
                            cover.tick()
                            self.rec.advance(0.9)
                        cover.on_own(frame(UP))
                        self.seconds(cover, 12)
                        self.assertEqual(self.last("state"), "opening")
                        cover.on_own(frame(STOP))
                        if "position_feedback" in config:
                            self.says(cover, "10*100")
                        self.seconds(cover, 10)
                        self.assertEqual(self.commands(), [])
                        self.assertEqual((self.last("state"), self.last("tilt")), ("open", "100"))

    def test_the_last_angle_counts(self):
        # The blind had come to rest, and the older one still waited for its
        # turn: it came after the newer one, and Home Assistant showed it too.
        for config in ({"position_feedback": True}, {"travel_time": 20}):
            for after in (0.1, 1.0, cover_module.TURN_PAUSE):
                with self.subTest(config=config, after=after):
                    cover = self.blind(**config)
                    cover.on_command(cover.command_topic, "CLOSE")
                    cover.set_tilt(30)
                    cover.on_own(frame(DOWN))
                    self.seconds(cover, 21)
                    cover.on_own(frame(STOP))
                    if "position_feedback" in config:
                        self.says(cover, "10*0")
                    self.rec.advance(after)
                    cover.set_tilt(80)
                    self.seconds(cover, 10)
                    self.assertEqual(self.commands(), [DOWN, UP, STOP])
                    self.assertEqual(self.last("tilt"), "80")

    def test_an_angle_ordered_after_the_wall_switch_counts(self):
        # The blind was sent elsewhere before.  Measured by that order it looked
        # as if somebody had stopped it on its way - and the angle was dropped.
        with self.subTest("turned round"):
            cover = self.blind(position_feedback=True)
            cover.on_command(cover.command_topic, "OPEN")
            cover.on_own(frame(UP))
            self.seconds(cover, 5)
            cover.on_own(frame(STOP))
            self.says(cover, "10*30")
            cover.on_own(frame(DOWN))
            self.seconds(cover, 2)
            cover.set_tilt(50)
            self.seconds(cover, 6)
            cover.on_own(frame(STOP))
            self.says(cover, "10*0")
            self.seconds(cover, 4)
            self.assertEqual(self.commands(), [UP, UP, STOP])
        with self.subTest("stopped"):
            for answered_first in (False, True):
                cover = self.blind(position_feedback=True)
                cover.on_command(cover.command_topic, "CLOSE")
                cover.on_own(frame(DOWN))
                self.seconds(cover, 5)
                cover.on_own(frame(STOP))
                if answered_first:
                    self.says(cover, "10*60")
                cover.set_tilt(50)
                self.says(cover, "10*60")
                self.seconds(cover, 4)
                self.assertEqual(self.commands(), [DOWN, UP, STOP])

    def test_an_angle_from_before_the_wall_switch_does_not(self):
        cover = self.blind(position_feedback=True)
        cover.on_own(frame(DOWN))
        cover.set_tilt(50)
        self.seconds(cover, 5)
        for raw in (STOP, UP):
            cover.on_own(frame(raw))
        self.seconds(cover, 8)
        cover.on_own(frame(STOP))
        self.says(cover, "10*100")
        self.seconds(cover, 5)
        self.assertEqual(self.commands(), [])

    def test_a_later_command_replaces_the_slats(self):
        for payload, sent in (("STOP", STOP), ("OPEN", UP), ("CLOSE", DOWN)):
            with self.subTest(payload=payload):
                cover = self.blind(position_feedback=True)
                cover.set_position(30)
                cover.set_tilt(50)
                cover.on_command(cover.command_topic, payload)
                self.arrive(cover, 30)
                self.seconds(cover, 30)
                self.assertEqual(self.commands(), [sent])

    def test_an_end_nobody_heard_of_delays_the_slats_but_no_more(self):
        cover = self.blind()
        cover.on_command(cover.command_topic, "CLOSE")
        cover.on_command(cover.set_tilt_topic, "50")
        cover.on_own(frame(DOWN))
        self.seconds(cover, int(cover_module.TRACKING_TIMEOUT) - 1)
        self.assertEqual(self.commands(), [DOWN])
        self.seconds(cover, 5)
        self.assertEqual(self.commands(), [DOWN, UP, STOP])

    def test_a_lost_stop_frame_does_not_block_the_slats_for_good(self):
        for config in ({}, {"travel_time": 20}):
            with self.subTest(config=config):
                cover = self.blind(**config)
                cover.on_own(frame(DOWN))
                self.seconds(cover, 40)
                if config:
                    cover.on_own(frame(STOP))               # what the refresh round hears
                    self.seconds(cover, 3)
                else:
                    self.seconds(cover, int(cover_module.TRACKING_TIMEOUT))
                self.rec.clear()
                cover.set_tilt(100)
                self.assertEqual(self.commands(), [UP])

    def test_a_second_angle_waits_for_the_first_impulse(self):
        # 50 -> 100 and at once to 0: the first impulse ran on into the second.
        cover = self.blind()
        cover.set_tilt(100)
        self.rec.advance(0.2)
        cover.set_tilt(0)
        self.rec.advance(0.5)
        self.assertEqual(self.commands(), [UP, STOP])
        self.seconds(cover, 3)
        self.assertEqual(self.commands(), [UP, STOP, DOWN, STOP])

    def test_a_position_ordered_during_the_impulse_is_not_lost(self):
        # Its stop ended the travel that had just begun, and nobody noticed.
        for target, config, sent in (
                (30, {"position_feedback": True}, [self.GOTO_30]),
                (0, {"position_feedback": True, "position_control": "software"}, [DOWN]),
                (30, {"position_feedback": True, "position_control": "software"}, [ASK])):
            with self.subTest(target=target, config=config):
                cover = self.blind(**config)
                cover.set_tilt(100)
                self.rec.advance(0.3)
                cover.set_position(target)
                self.assertEqual(self.rec.sent, [UP])
                self.rec.advance(2.0)
                self.assertEqual(self.rec.sent, [UP, STOP, *sent])

    def test_a_scene_that_comes_during_an_impulse(self):
        cover = self.blind(position_feedback=True)
        cover.set_tilt(100)
        self.rec.advance(0.2)
        cover.set_position(30)
        cover.set_tilt(50)
        self.seconds(cover, 2)
        self.assertEqual(self.rec.sent, [UP, STOP, self.GOTO_30])
        cover.on_own(frame(DOWN))
        self.seconds(cover, 10)
        self.arrive(cover, 30)
        self.seconds(cover, 3)
        self.assertEqual(self.commands(), [UP, STOP, UP, STOP])

    def test_stop_during_an_impulse_forgets_what_waits(self):
        cover = self.blind(position_feedback=True)
        cover.set_tilt(100)
        cover.set_position(30)
        cover.set_tilt(20)
        cover.on_command(cover.command_topic, "STOP")
        self.seconds(cover, 10)
        self.assertEqual(self.commands(), [UP, STOP])
        self.assertNotIn(self.GOTO_30, self.rec.sent)

    def test_a_button_during_the_impulse(self):
        # The motor runs that way already and does not announce it once more:
        # with a travel time Home Assistant went on showing "open", for good.
        for config, ended in (({}, ("closed", None)), ({"travel_time": 25}, ("closed", "0"))):
            with self.subTest(config=config):
                cover = self.blind(**config)
                cover.set_tilt(0)
                cover.on_own(frame(DOWN))
                self.rec.advance(0.3)
                cover.on_command(cover.command_topic, "CLOSE")
                self.assertEqual((self.last("state"), self.last("tilt")), ("closing", "0"))
                self.seconds(cover, 30)
                self.assertEqual(self.commands(), [DOWN, DOWN])
                cover.on_own(frame(STOP))
                self.assertEqual(self.shown(), ended)

    def test_a_button_during_the_impulse_and_stopped_at_once(self):
        # The slats turn since the impulse began, not since the button.
        cover = self.blind(travel_time=25)
        cover.tilt = 100
        cover.set_tilt(0)
        cover.on_own(frame(DOWN))
        self.rec.advance(0.3)
        cover.on_command(cover.command_topic, "CLOSE")
        self.rec.advance(0.3)
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("tilt"), "40")

    def test_a_button_the_other_way_during_the_impulse(self):
        cover = self.blind()
        cover.set_tilt(100)
        cover.on_own(frame(UP))
        self.rec.advance(0.3)
        cover.on_command(cover.command_topic, "CLOSE")
        self.assertIsNone(self.last("state"), "it does not close yet")
        cover.on_own(frame(STOP))
        self.assertEqual((self.last("state"), self.last("tilt")), (None, "80"))
        cover.on_own(frame(DOWN))
        self.assertEqual((self.last("state"), self.last("tilt")), ("closing", "0"))

    def test_back_again_at_the_wall_after_that(self):
        # The impulse has had its start: this one is not ours, and with it the slats
        # of the scene are history.
        cover = self.blind()
        cover.set_tilt(100)
        cover.on_own(frame(UP))
        self.rec.advance(0.3)
        cover.on_command(cover.command_topic, "CLOSE")
        cover.set_tilt(50)
        cover.on_own(frame(STOP))
        cover.on_own(frame(UP))                             # by hand
        self.seconds(cover, 30)
        cover.on_own(frame(STOP))
        self.seconds(cover, 5)
        self.assertEqual((self.commands(), self.last("state")), ([UP, DOWN], "open"))

    def test_a_button_when_the_impulse_has_just_ended(self):
        # Its stop is on the way, and the motor stands for a moment: that is
        # not the end of the travel.
        cover = self.blind()
        cover.set_tilt(0)
        cover.on_own(frame(DOWN))
        self.rec.advance(0.55)
        cover.on_command(cover.command_topic, "CLOSE")
        cover.on_own(frame(STOP))
        self.assertIsNone(self.last("state"))
        cover.on_own(frame(DOWN))
        self.assertEqual(self.last("state"), "closing")

    def test_somebody_at_the_wall_right_after_the_impulse(self):
        # What the motor says then still counted as the impulse, and to the
        # question after it a basic actuator had no answer.
        cover = self.blind(travel_time=25)
        cover.set_tilt(0)
        cover.on_own(frame(DOWN))
        self.rec.advance(0.6)
        cover.on_own(frame(STOP))
        cover.on_own(frame(DOWN))
        self.rec.advance(cover_module.TILT_SETTLE)
        self.assertEqual(self.rec.sent[-1], "*#2*21##")
        cover.on_own(frame(DOWN))
        self.assertEqual(self.last("state"), "closing")

    def test_a_stop_at_the_wall_during_the_impulse(self):
        # The slats have turned as far as the motor ran, and no further.
        cover = self.blind(position_feedback=True)
        cover.tilt = 0
        cover.set_tilt(100)
        cover.on_own(frame(UP))
        self.rec.advance(0.4)
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("tilt"), "40")
        self.seconds(cover, 3)
        self.assertEqual(self.rec.sent, [UP, STOP, ASK], "nobody knows whose stop that was")
        self.assertEqual(self.last("tilt"), "40")

    def test_the_other_way_at_the_wall_during_the_impulse(self):
        # The stop of the impulse ended the travel of the wall switch.
        for config, moving in (({"position_feedback": True}, "*#2*21*10*12*58*001*0##"),
                               ({"travel_time": 25}, DOWN)):
            for pause, stops in ((0.1, 0), (0.5, 1)):       # before ours is due, or after
                with self.subTest(config=config, pause=pause):
                    cover = self.blind(**config)
                    cover.set_tilt(100)                     # half a second
                    cover.on_own(frame(UP))
                    self.rec.advance(0.3)
                    cover.on_own(frame(STOP))
                    self.rec.advance(pause)
                    cover.on_own(frame(DOWN))
                    self.rec.advance(1.0)
                    cover.on_own(frame(moving))             # the answer to the question after it
                    self.assertEqual((self.last("state"), self.last("tilt")), ("closing", "0"))
                    self.assertEqual(self.rec.sent.count(STOP), stops)

    def test_off_at_the_wall_right_after_the_impulse(self):
        # Its start was taken for a part of the impulse.  With the question after
        # that refused, "open" stayed for good.
        cover = self.blind()
        cover.on_own(frame(UP))
        self.seconds(cover, 5)
        cover.on_own(frame(STOP))
        self.seconds(cover, 3)
        self.assertEqual(self.last("state"), "open")
        cover.set_tilt(20)
        cover.on_own(frame(DOWN))
        self.rec.advance(0.9)
        cover.on_own(frame(STOP))
        self.rec.advance(0.3)
        cover.on_own(frame(DOWN))                           # by hand
        self.assertEqual(self.last("state"), "closing")
        self.seconds(cover, 20)
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("state"), "closed")
        self.assertEqual(self.commands(), [DOWN, STOP], "the travel was not ours to stop")

    def test_the_angle_survives_a_gateway_that_repeats_the_command(self):
        # The start after the turn passed for one of the wall switch.
        cover = self.blind(position_feedback=True)
        cover.on_own(frame(DOWN))
        self.seconds(cover, 10)
        cover.on_command(cover.command_topic, "OPEN")
        cover.set_tilt(50)
        cover.on_own(frame(UP))                             # the command once more
        cover.on_own(frame(STOP))
        self.rec.advance(0.5)
        cover.on_own(frame(UP))
        self.seconds(cover, 12)
        self.arrive(cover, 100)
        self.seconds(cover, 3)
        self.assertEqual(self.commands(), [UP, DOWN, STOP])
        self.assertEqual(self.last("tilt"), "50")

    def test_a_scene_during_the_impulse_behind_such_a_gateway(self):
        cover = self.blind(position_feedback=True)
        cover.set_tilt(100)
        cover.on_own(frame(UP))
        self.rec.advance(0.3)
        cover.on_command(cover.command_topic, "CLOSE")
        cover.set_tilt(50)
        cover.on_own(frame(DOWN))                           # the command once more
        cover.on_own(frame(STOP))
        self.rec.advance(0.5)
        cover.on_own(frame(DOWN))
        self.seconds(cover, 15)
        self.arrive(cover, 0)
        self.seconds(cover, 3)
        self.assertEqual((self.commands(), self.last("tilt")), ([UP, DOWN, UP, STOP], "50"))

    def test_the_late_word_of_a_short_impulse(self):
        # The gateway repeats start and stop at once, the actuator speaks up only
        # after both.  That passed for a travel, and a closed blind was "open" - for
        # good, if it cannot say where it is.
        cover = self.blind()
        cover.on_own(frame(DOWN))
        self.seconds(cover, 30)
        cover.on_own(frame(STOP))
        self.seconds(cover, 3)
        cover.set_tilt(20)                                  # 0.2 seconds
        for _ in range(2):
            cover.on_own(frame(UP))
            self.rec.advance(0.2)
            cover.on_own(frame(STOP))
            self.rec.advance(0.05)
        self.seconds(cover, 10)
        self.assertEqual((self.last("state"), self.last("tilt")), ("closed", "20"))

    def test_asked_while_the_relay_is_still_on(self):
        # It stands at the end, and the refresh round hears "moving".  That is
        # neither a new travel nor somebody at the wall switch.
        for button, raw, state, impulse in (("CLOSE", DOWN, "closing", UP),
                                            ("OPEN", UP, "opening", DOWN)):
            with self.subTest(button=button):
                self.rec.clear()
                cover = self.blind(travel_time=20)
                cover.on_command(cover.command_topic, button)
                cover.on_command(cover.set_tilt_topic, "50")
                cover.on_own(frame(raw))
                self.seconds(cover, 22)
                self.rec.published.clear()
                cover.on_own(frame(raw))
                self.seconds(cover, 5)
                self.assertNotIn(state, [payload for _topic, payload, _r in self.rec.published])
                cover.on_own(frame(STOP))
                self.seconds(cover, 3)
                self.assertEqual(self.commands(), [raw, impulse, STOP])


class TestImpulseOnABusyBus(CoverTestCase):
    """The start of an impulse waits its turn, and a busy gateway refuses it."""

    def setUp(self) -> None:
        super().setUp()
        # What waits for the bus: the frame, and who is told that it goes out
        # and what became of it.
        self.waiting: list[tuple[str, Callable[[], None], Outcome]] = []
        self.ctx = dataclasses.replace(
            self.ctx,
            send_impulse=lambda raw, impulse, done: self.waiting.append(
                (raw, impulse.begun, done)),
            send_now=lambda raw, done: self.waiting.append((raw, lambda: None, done)))

    def goes_out(self, raw: str, result: bool | None = True) -> None:
        """The next one goes out, and this is what the gateway says to it."""
        sent, begun, done = self.waiting.pop(0)
        self.assertEqual(sent, raw)
        begun()
        done(result)

    def running(self, target: int, **config) -> Cover:
        """A blind whose slats have just begun to turn, from the middle."""
        cover = self.make(tilt_time=2.0, **config)
        cover.set_tilt(target)
        raw = UP if target > 50 else DOWN
        self.goes_out(raw)
        cover.on_own(frame(raw))
        return cover

    def test_the_time_counts_from_the_moment_the_start_goes_out(self):
        # The same scene switches a few lights first: counted from the order,
        # the impulse was over before it had begun.
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        self.rec.advance(3.0)
        self.goes_out(UP)
        cover.on_own(frame(UP))
        self.rec.advance(0.4)
        self.assertEqual(self.waiting, [])
        self.rec.advance(0.2)
        self.goes_out(STOP)
        cover.on_own(frame(STOP))
        self.seconds(cover, 20)
        self.assertEqual((self.waiting, self.commands()), ([], []), "nothing was refused")
        self.assertEqual(self.last("tilt"), "100")

    def test_overtaken_while_it_waits_it_has_no_stop(self):
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        cover.on_command(cover.command_topic, "CLOSE")
        self.goes_out(UP)                               # nobody can call it back
        self.seconds(cover, 5)
        self.assertEqual((self.waiting, self.commands()), ([], [DOWN]))

    def test_stopped_while_it_waits_nothing_has_turned(self):
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        cover.on_command(cover.command_topic, "STOP")
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("tilt"), "50")

    def test_what_became_of_an_overtaken_impulse_is_of_no_interest(self):
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        _raw, begun, done = self.waiting.pop()
        begun()
        cover.on_command(cover.command_topic, "STOP")
        for newer in (False, True):
            with self.subTest(newer=newer):
                if newer:
                    cover.set_tilt(20)
                    self.assertEqual(self.waiting.pop()[0], DOWN)
                done(False)
                self.rec.advance(10)
                self.assertEqual(self.waiting, [])

    def test_refused_and_running_all_the_same(self):
        # Its start frame proves it.  Once more would turn the slats twice.
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        _raw, begun, done = self.waiting.pop()
        begun()
        cover.on_own(frame(UP))
        done(False)
        self.rec.advance(0.6)
        self.goes_out(STOP)
        cover.on_own(frame(STOP))
        self.seconds(cover, 20)
        self.assertEqual((self.waiting, self.last("tilt")), ([], "100"))

    def test_a_refused_start_is_repeated(self):
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        for pause in (0.2, 0.4, 0.8):
            self.goes_out(UP, False)
            self.rec.advance(pause - 0.05)
            self.assertEqual(self.waiting, [])
            self.rec.advance(0.1)
        self.goes_out(UP)
        cover.on_own(frame(UP))
        self.rec.advance(0.6)
        self.goes_out(STOP)
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("tilt"), "100")

    def test_refusals_of_the_start_do_not_count_against_the_angle(self):
        # Once it runs, its stop comes a little later than ever - as always.
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        for _ in range(2):
            self.goes_out(UP, False)
            self.rec.advance(1)
        self.goes_out(UP)
        cover.on_own(frame(UP))
        self.rec.advance(0.5)
        self.goes_out(STOP)
        cover.set_tilt(70)                              # and then a little back
        self.rec.advance(0.3)
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("tilt"), "100")
        self.seconds(cover, 2)
        self.goes_out(DOWN)

    def test_every_impulse_has_the_same_patience(self):
        cover = self.make(tilt_time=1.0)
        for _ in range(2):
            cover.set_tilt(100)
            for _ in range(cover_module.TILT_REPEATS + 1):
                self.goes_out(UP, False)
                self.rec.advance(10)
            self.assertEqual(self.waiting, [])
        # And now with a stop somebody hears of, or nobody does.
        for target, raw, heard in ((70, UP, True), (30, DOWN, False), (70, UP, False)):
            self.rec.clear()
            cover.set_tilt(target)
            self.goes_out(raw)
            cover.on_own(frame(raw))
            self.rec.advance(0.5)
            self.goes_out(STOP)
            if heard:
                cover.on_own(frame(STOP))
            self.rec.advance(60)
            self.assertEqual(self.commands(), [] if heard else [STOP] * cover_module.TILT_STOPS)

    def test_refused_for_good_the_old_angle_is_shown(self):
        # The new one was, and to order it again did nothing: there the slats
        # seemed to be already.
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        for _ in range(cover_module.TILT_REPEATS + 1):
            self.goes_out(UP, False)
            self.rec.advance(10)
        self.assertEqual((self.waiting, self.last("tilt")), ([], "50"))
        cover.set_tilt(100)
        self.goes_out(UP)

    def test_without_a_link_it_is_not_tried_again(self):
        # The gateway waits fifteen seconds for the link, as with every command.
        # Five times over the slats turned 74 seconds after the order.
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        _raw, _begun, done = self.waiting.pop()
        self.rec.advance(15)
        done(None)                                      # it never went out
        self.seconds(cover, 120)
        self.assertEqual((self.commands(), self.waiting, self.last("tilt")), ([], [], "50"))
        cover.set_tilt(100)
        self.goes_out(UP)
        self.rec.advance(0.6)
        self.goes_out(STOP)

    def test_an_answer_that_does_not_come_is_no_refusal(self):
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        self.goes_out(UP, None)
        self.rec.advance(0.6)
        self.goes_out(STOP, None)
        self.seconds(cover, 20)
        self.assertEqual((self.waiting, self.last("tilt")), ([], "100"))

    def test_a_position_does_not_wait_for_a_refused_impulse(self):
        cover = self.make(tilt_time=1.0, position_feedback=True)
        cover.set_tilt(100)
        cover.set_position(30)
        self.assertEqual(self.rec.sent, [])
        self.goes_out(UP, False)
        self.assertEqual(self.rec.sent, ["*#2*21*#11#001#1*30##"])
        self.seconds(cover, 2)
        self.assertEqual((self.waiting, self.last("tilt")), ([], "50"))

    def test_another_angle_replaces_a_refused_one(self):
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        cover.set_tilt(0)
        self.goes_out(UP, False)
        self.seconds(cover, 1)
        self.goes_out(DOWN)
        cover.on_own(frame(DOWN))
        self.rec.advance(0.6)                           # from 50 %, half a turn
        self.goes_out(STOP)
        self.assertEqual(self.last("tilt"), "0")

    def test_somebody_at_the_wall_was_faster(self):
        # ... while the start waits for the bus, and after it was refused.
        for refused in (False, True):
            with self.subTest(refused=refused):
                self.rec.clear()
                self.rec.scheduled.clear()
                self.waiting.clear()
                cover = self.make(tilt_time=1.0)
                cover.set_tilt(100)
                if refused:
                    self.goes_out(UP, False)
                cover.on_own(frame(DOWN))
                self.assertEqual((self.last("state"), self.last("tilt")), ("closing", "0"))
                if not refused:
                    self.goes_out(UP, False)
                self.seconds(cover, 10)
                self.assertEqual((self.waiting, self.commands()), ([], []))
                self.assertEqual((self.last("state"), self.last("tilt")), ("closing", "0"))
                cover.on_own(frame(STOP))
                self.seconds(cover, 3)
                cover.set_tilt(100)
                self.goes_out(UP)

    def test_the_wall_a_moment_before_the_impulse(self):
        # Both at once: the actuator sets off for the wall switch, hears our start
        # and turns round.  From there on it is ours, and nobody else will stop it.
        for config in ({"position_feedback": True}, {"travel_time": 25}, {}):
            with self.subTest(config=config):
                self.waiting.clear()
                cover = self.make(tilt_time=1.0, **config)
                cover.set_tilt(100)
                self.goes_out(UP)
                cover.on_own(frame(DOWN))               # by hand
                cover.on_own(frame(STOP))
                self.rec.advance(0.3)
                cover.on_own(frame(UP))
                self.rec.advance(0.3)
                self.goes_out(STOP, False)              # nor does a refusal count as one
                self.rec.advance(0.3)
                self.goes_out(STOP)

    def test_off_again_the_same_way_during_the_impulse(self):
        # Whose start that was, nobody can tell.  One stop too many is nothing, one
        # too few takes the blind to the end.
        cover = self.make(tilt_time=1.0, position_feedback=True)
        cover.set_tilt(100)
        self.goes_out(UP)
        cover.on_own(frame(UP))
        self.rec.advance(0.1)
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("tilt"), "60")
        self.rec.advance(0.2)
        cover.on_own(frame(UP))
        self.assertEqual(self.last("tilt"), "80")           # what is left of the time
        self.rec.advance(0.2)
        self.goes_out(STOP, False)                          # and that is a little more
        self.rec.advance(0.1)
        self.assertEqual(self.waiting, [])
        self.rec.advance(0.1)
        self.goes_out(STOP)
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("tilt"), "100")
        self.seconds(cover, 5)
        self.assertEqual((self.waiting, self.commands()), ([], []))

    def test_a_tap_at_the_wall_after_the_impulse_was_given_up(self):
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        self.goes_out(UP, False)
        cover.on_own(frame(DOWN))
        self.rec.advance(0.3)                           # the repeat: somebody is faster
        self.assertEqual(self.waiting, [])
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("tilt"), "20")
        for raw, seconds, stands in ((UP, 5, "100"), (DOWN, 0.3, "70")):
            cover.on_own(frame(raw))
            self.rec.advance(seconds)
            cover.on_own(frame(STOP))
            self.assertEqual(self.last("tilt"), stands)

    def test_a_tap_at_the_wall_while_the_impulse_waits(self):
        # The impulse cannot be called back, and it starts from where the tap
        # has left the slats.  Shown was the angle after the tap.
        for refused, tap, after_it, at_the_end in ((0, DOWN, "20", "70"), (3, DOWN, "20", "70"),
                                                   (0, UP, "80", "100")):
            with self.subTest(refused=refused, tap=tap):
                cover = self.make(tilt_time=1.0)
                cover.set_tilt(100)
                for pause in (0.25, 0.45, 0.1)[:refused]:
                    self.goes_out(UP, False)
                    self.rec.advance(pause)
                cover.on_own(frame(tap))
                self.rec.advance(0.3)
                cover.on_own(frame(STOP))
                self.assertEqual(self.last("tilt"), after_it)
                self.rec.advance(1)
                self.goes_out(UP)
                self.assertEqual(self.last("tilt"), at_the_end)
                cover.on_own(frame(UP))
                self.rec.advance(0.55)
                self.goes_out(STOP)
                cover.on_own(frame(STOP))
                self.rec.advance(5)
                self.assertEqual((self.waiting, self.last("tilt")), ([], at_the_end))

    def test_after_a_tap_at_the_wall_the_stop_is_late(self):
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(70)
        cover.on_own(frame(DOWN))
        self.rec.advance(0.3)
        cover.on_own(frame(STOP))
        self.goes_out(UP)
        cover.on_own(frame(UP))
        self.assertEqual(self.last("tilt"), "40")
        self.rec.advance(0.2)
        self.goes_out(STOP, False)
        self.rec.advance(0.2)
        self.goes_out(STOP)
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("tilt"), "60")

    def test_refused_while_somebody_is_at_the_wall(self):
        # Whoever is there has the last word - even if it was only a tap.
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        cover.on_own(frame(DOWN))
        self.goes_out(UP, False)
        self.rec.advance(0.1)
        cover.on_own(frame(STOP))
        self.rec.advance(10)
        self.assertEqual((self.waiting, self.last("tilt")), ([], "40"))

    def test_refused_only_after_the_tap_at_the_wall(self):
        # What the tap has turned stays, whatever becomes of the impulse.
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        cover.on_own(frame(DOWN))
        _raw, begun, done = self.waiting.pop()
        begun()
        self.rec.advance(0.1)
        cover.on_own(frame(STOP))
        done(False)
        self.assertEqual(self.last("tilt"), "40")

    def test_a_tap_at_the_wall_and_then_refused_for_good(self):
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        cover.on_own(frame(DOWN))
        self.rec.advance(0.3)
        cover.on_own(frame(STOP))
        for _ in range(cover_module.TILT_REPEATS + 1):
            self.goes_out(UP, False)
            self.rec.advance(10)
        self.assertEqual((self.waiting, self.last("tilt")), ([], "20"))

    def test_the_refresh_round_asks_while_a_refused_start_waits(self):
        # "It stands" - and the slats have not turned since the refusal.
        cover = self.make(tilt_time=1.0)
        cover.set_tilt(100)
        for _ in range(3):
            self.goes_out(UP, False)
            self.rec.advance(0.1)
            cover.on_own(frame(STOP))
            self.assertEqual(self.last("tilt"), "50")
            self.rec.advance(1)
        self.goes_out(UP)
        self.assertEqual(self.last("tilt"), "100")

    def test_the_travel_at_the_wall_ends_like_any_other(self):
        # The impulse went out all the same, and what stops now is that travel.
        cover = self.make(tilt_time=1.0, position_feedback=True)
        cover.set_tilt(100)
        cover.on_own(frame(DOWN))
        self.goes_out(UP)
        cover.on_own(frame(STOP))
        self.assertEqual(self.rec.sent, [ASK])

    def test_a_refused_stop_is_repeated_at_once(self):
        # 50 -> 30 % is 0.4 s; it was 0.6 s, and that is what is shown.
        cover = self.running(30)
        self.rec.advance(0.4)
        self.goes_out(STOP, False)
        self.rec.advance(0.2)
        self.goes_out(STOP)
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("tilt"), "20")
        self.seconds(cover, 20)
        self.assertEqual((self.waiting, self.commands()), ([], []))

    def test_a_button_while_the_stop_is_refused(self):
        for target, button, raw, state in ((30, "CLOSE", DOWN, "closing"),
                                           (70, "OPEN", UP, "opening")):
            with self.subTest(button=button):
                self.rec.clear()
                cover = self.running(target, travel_time=25)
                self.rec.advance(0.4)
                self.goes_out(STOP, False)
                cover.on_command(cover.command_topic, button)
                self.assertEqual(self.last("state"), state)
                self.seconds(cover, 5)
                self.assertEqual((self.waiting, self.commands()), ([], [raw]))

    def test_a_button_once_the_stop_is_on_its_way(self):
        # From here on the motor has to start anew, and will say so itself -
        # unless the gateway refuses the button.
        for after, heard in ((1.0, False), (1.0, True), (0.5, True)):
            with self.subTest(after=after, heard=heard):
                self.rec.clear()
                cover = self.running(100, travel_time=25)
                self.rec.advance(after)
                if after == 1.0:                        # else somebody else stopped it
                    self.goes_out(STOP)
                if heard:
                    cover.on_own(frame(STOP))
                cover.on_command(cover.command_topic, "OPEN")
                self.assertNotEqual(self.last("state"), "opening")

    def test_a_button_after_a_stop_nobody_heard_of(self):
        cover = self.running(70, travel_time=25)
        for pause in (0.4, 0.2, 0.4, 0.8, 1.6, 3.2):
            self.rec.advance(pause + 0.01)
            self.goes_out(STOP, False)
        self.rec.advance(60)
        cover.on_command(cover.command_topic, "OPEN")
        self.assertNotEqual(self.last("state"), "opening")

    def test_a_refused_stop_nobody_needs_any_more(self):
        # The blind travels, or stands already: a second stop would only harm.
        for overtaken in (True, False):
            with self.subTest(overtaken=overtaken):
                self.rec.clear()
                cover = self.running(30)
                self.rec.advance(0.4)
                raw, _begun, done = self.waiting.pop()
                self.assertEqual(raw, STOP)
                if overtaken:
                    cover.on_command(cover.command_topic, "CLOSE")
                else:
                    cover.on_own(frame(STOP))
                done(False)
                self.rec.advance(20)
                self.assertEqual((self.waiting, self.commands()),
                                 ([], [DOWN] if overtaken else []))

    def test_a_late_stop_that_is_heard_twice(self):
        # Some gateways say everything on both sessions.
        cover = self.running(30)
        self.rec.advance(0.4)
        self.goes_out(STOP, False)
        self.rec.advance(0.2)
        self.goes_out(STOP)
        for _ in range(2):
            cover.on_own(frame(STOP))
            self.assertEqual(self.last("tilt"), "20")
            self.rec.advance(0.3)

    def test_a_stop_nobody_heard_of_is_repeated(self):
        # An acknowledgement proves nothing.  But maybe only its frame got lost:
        # that says nothing about the angle.
        cover = self.running(30)
        self.rec.advance(0.4)
        self.goes_out(STOP)
        self.seconds(cover, 1)
        self.assertEqual(self.commands(), [STOP])
        cover.on_own(frame(STOP))
        self.seconds(cover, 20)
        self.assertEqual((self.commands(), self.last("tilt")), ([STOP], "30"))

    def test_how_often_the_stop_is_repeated(self):
        # For good without an answer; and "stopped" in the refresh round, minutes
        # later, says nothing about the angle.
        cover = self.running(30)
        self.rec.advance(0.4)
        self.goes_out(STOP)
        self.rec.advance(0.05)
        for count, pause in enumerate((0.6, 1.2, 2.4), 1):
            self.rec.advance(pause - 0.1)
            self.assertEqual(self.commands(), [STOP] * (count - 1))
            self.rec.advance(0.1)
            self.assertEqual(self.commands(), [STOP] * count)
        self.rec.advance(60)
        self.assertEqual(self.rec.sent, [STOP] * 3 + ["*#2*21##"])
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("tilt"), "30")

    def test_a_gateway_that_refuses_everything_does_not_block_the_slats(self):
        cover = self.running(30)
        for pause in (0.4, 0.2, 0.4, 0.8, 1.6, 3.2):
            self.rec.advance(pause - 0.01)
            self.assertEqual(self.waiting, [])
            self.rec.advance(0.02)
            self.goes_out(STOP, False)
        self.seconds(cover, 20)
        self.assertEqual((self.waiting, self.commands()), ([], [STOP] * cover_module.TILT_STOPS))
        cover.set_tilt(100)
        self.goes_out(UP)


class TestTapAtTheWall(CoverTestCase):
    """A short tap on the wall switch turns the slats a little, no more.

    It was taken for a travel, after which they are open or closed - and the
    next angle from Home Assistant was off by as much.
    """

    def test_the_slats_have_turned_only_so_far(self):
        for config in ({}, {"travel_time": 25}, {"position_feedback": True}):
            with self.subTest(config=config):
                cover = self.make(tilt_time=1.0, **config)
                for raw, seconds, stands in ((UP, 0.2, "70"), (DOWN, 0.4, "30"), (DOWN, 5, "0"),
                                             (UP, 0.1, "10")):
                    cover.on_own(frame(raw))
                    self.assertEqual(self.last("tilt"), "100" if raw == UP else "0")
                    self.rec.advance(seconds)
                    cover.on_own(frame(STOP))
                    self.assertEqual(self.last("tilt"), stands)

    def test_a_long_press_opens_or_closes_them(self):
        cover = self.make(tilt_time=1.0)
        for raw, stands in ((UP, "100"), (DOWN, "0")):
            cover.on_own(frame(raw))
            self.rec.advance(3)
            cover.on_own(frame(STOP))
            self.assertEqual(self.last("tilt"), stands)

    def test_what_the_gateway_says_twice(self):
        for raw, stands in ((UP, "80"), (DOWN, "20")):
            with self.subTest(raw=raw):
                cover = self.make(tilt_time=1.0)
                for _ in range(2):
                    cover.on_own(frame(raw))
                    self.rec.advance(0.15)
                cover.on_own(frame(STOP))
                self.assertEqual(self.last("tilt"), stands)
                # And what the refresh round hears from now on is no news.
                for _ in range(2):
                    self.rec.advance(300)
                    cover.on_own(frame(STOP))
                    self.assertEqual(self.last("tilt"), stands)

    def test_only_the_position_says_that_it_stands(self):
        cover = self.make(tilt_time=1.0, position_feedback=True)
        cover.on_own(frame(UP))
        self.rec.advance(0.2)
        self.says(cover, "10*40")                       # its stop frame got lost
        self.assertEqual(self.last("tilt"), "70")

    def test_the_next_angle_starts_from_there(self):
        cover = self.make(tilt_time=1.0)
        cover.on_own(frame(UP))
        self.rec.advance(0.2)
        cover.on_own(frame(STOP))
        self.seconds(cover, 3)
        cover.set_tilt(40)
        self.rec.advance(0.25)
        self.assertEqual(self.commands(), [DOWN])
        self.rec.advance(0.1)
        self.assertEqual(self.commands(), [DOWN, STOP])

    def test_an_answer_may_be_older_than_the_start(self):
        # Asked a moment before: "stopped".  The stop frame has the last word.
        cover = self.make(tilt_time=1.0, position_feedback=True)
        cover.on_own(frame(UP))
        self.rec.advance(0.05)
        self.says(cover, "10*40")
        self.rec.advance(0.45)
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("tilt"), "100")

    def test_a_start_nobody_saw_is_a_whole_travel(self):
        cover = self.make(tilt_time=1.0, position_feedback=True)
        self.says(cover, "11*40")
        self.rec.advance(0.2)
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("tilt"), "100")


class TestAfterARestart(CoverTestCase):
    """What the last run left in the broker, handed over at the start."""

    def restarted(self, state: str = "", position: str = "", tilt: str = "", **config) -> Cover:
        cover = self.make(**config)
        stored = {cover.state_topic: state, cover.position_topic: position,
                  cover.tilt_topic: tilt, "myhome/cover/22/state": "closing"}
        cover.recall({topic: payload for topic, payload in stored.items() if payload})
        self.assertEqual((self.rec.sent, self.rec.published), ([], []))
        return cover

    def test_a_travel_that_ended_meanwhile_does_not_go_on_for_ever(self):
        # Asked after the restart, a basic actuator says "stopped" - which says
        # nothing about a shutter at rest.  Home Assistant went on showing
        # "closing", and even its stop button changed nothing.
        for state, ended in (("closing", "closed"), ("opening", "open")):
            with self.subTest(state=state):
                cover = self.restarted(state)
                self.seconds(cover, 5)
                self.assertIsNone(self.last("state"))       # it may still be moving
                cover.on_own(frame(STOP))
                self.assertEqual(self.last("state"), ended)
                self.rec.published.clear()

    def test_a_travel_nobody_says_anything_about_ends_too(self):
        # Without a refresh round, and its stop frame came while we were away.
        cover = self.restarted("closing")
        self.seconds(cover, int(cover_module.TRACKING_TIMEOUT) + 2)
        self.assertEqual((self.last("state"), self.rec.sent), ("closed", []))

    def test_open_at_zero_percent_is_closed(self):
        # What the last run left in the broker does not always go together.
        cover = self.restarted("open", "0", travel_time=25)
        cover.publish_state()
        self.assertEqual(self.shown(), ("closed", "0"))

    def test_still_moving_it_ends_like_any_travel(self):
        cover = self.restarted("closing")
        cover.on_own(frame(DOWN))
        self.assertEqual(self.last("state"), "closing")
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("state"), "closed")

    def test_turned_round_meanwhile(self):
        cover = self.restarted("closing")
        cover.on_own(frame(UP))
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("state"), "open")

    def test_with_a_travel_time_the_travel_is_over(self):
        # 31 % was where the clock stood when the add-on stopped.
        for state, ended in (("closing", ("closed", "0")), ("opening", ("open", "100"))):
            with self.subTest(state=state):
                cover = self.restarted(state, "31", travel_time=25)
                self.seconds(cover, 1)
                self.assertEqual(self.shown(), ended)
                self.rec.published.clear()

    def test_with_a_travel_time_it_knows_where_it_stands(self):
        # Every restart put the clock back to 50 %, and the next position was
        # missed by as much as the shutter had been away from there.
        cover = self.restarted("open", "80", travel_time=50, position_control="software")
        cover.set_position(40)
        self.assertEqual(self.commands(), [DOWN])
        cover.on_own(frame(DOWN))
        seconds = 0
        while STOP not in self.rec.sent and seconds < 60:
            self.seconds(cover, 1)
            seconds += 1
        self.assertIn(seconds, (19, 20, 21))                # 40 % of 50 s

    def test_one_that_can_tell_is_asked_at_once(self):
        cover = self.restarted("closing", "99", position_feedback=True)
        cover.publish_state()
        self.assertEqual(self.shown(), ("closing", "99"), "claimed an end nobody has seen")
        self.seconds(cover, int(cover_module.PENDING_TIMEOUT) + 1)
        self.assertEqual(self.rec.sent, [ASK])
        cover.on_own(frame("*#2*21*10*10*0*001*0##"))
        self.assertEqual(self.shown(), ("closed", "0"))

    def test_one_that_never_answers_is_taken_for_closed(self):
        # "position_feedback" in the entry of a basic actuator.
        cover = self.restarted("closing", "99", position_feedback=True)
        self.seconds(cover, 60)
        self.assertEqual(self.shown(), ("closed", "0"))

    def test_at_rest_nothing_is_asked_and_the_state_is_known_again(self):
        for state in ("open", "closed"):
            with self.subTest(state=state):
                cover = self.restarted(state)
                self.seconds(cover, 60)
                self.assertEqual((self.rec.sent, self.rec.published), ([], []))
                cover.publish_state()
                self.assertEqual(self.last("state"), state)
                self.rec.published.clear()

    def test_the_slats_stand_where_they_stood(self):
        cover = self.restarted("open", tilt="0", tilt_time=1.0)
        cover.set_tilt(100)
        self.rec.advance(0.9)
        self.assertEqual(self.commands(), [UP], "half a turn, as if they had stood at 50 %")
        self.rec.advance(0.2)
        self.assertEqual(self.commands(), [UP, STOP])

    def test_nothing_or_nonsense_in_the_broker_changes_nothing(self):
        for stored in ({}, {"state": "None", "position": "x", "tilt": "?"}):
            with self.subTest(stored=stored):
                cover = self.restarted(**stored, travel_time=20, tilt_time=1.0)
                self.assertEqual((cover.position, cover.tilt), (50, 50))
                cover.publish_state()
                self.assertIsNone(self.last("state"))
                self.rec.published.clear()


class TestBasicActuator(CoverTestCase):
    def test_without_feedback_a_full_travel_is_assumed(self):
        cover = self.make()
        cover.on_own(frame("*2*1*21##"))
        cover.on_own(frame("*2*0*21##"))
        self.assertEqual(self.last("state"), "open")
        cover.on_own(frame("*2*2*21##"))
        cover.on_own(frame("*2*0*21##"))
        self.assertEqual(self.last("state"), "closed")

    def test_the_answer_of_a_shutter_at_rest_does_not_close_it(self):
        # Every refresh round asks, and a shutter at rest answers "stopped".
        # That was taken for the end of a travel: whatever stood open turned
        # "closed" within five minutes.
        cover = self.make()
        cover.on_own(frame(UP))
        cover.on_own(frame(STOP))
        for _round in range(3):
            self.rec.advance(300.0)
            cover.on_own(frame(STOP))
        self.assertEqual(self.last("state"), "open")

    def test_a_lost_stop_frame_does_not_leave_it_travelling_for_good(self):
        # Without a refresh round nobody ever put that right.
        for config in ({}, {"position_feedback": True}):
            for raw, travelling, ended in ((UP, "opening", "open"), (DOWN, "closing", "closed")):
                with self.subTest(config=config, raw=raw):
                    self.rec.clear()
                    cover = self.make(**config)
                    cover.on_own(frame(raw))
                    self.seconds(cover, int(cover_module.TRACKING_TIMEOUT))
                    self.assertEqual(self.last("state"), travelling)
                    self.seconds(cover, 1)
                    self.assertEqual(self.last("state"), ended)
                    self.assertEqual(self.commands(), [])
                    cover.set_position(50)                  # it stands: this is carried out
                    self.seconds(cover, 8)
                    self.assertEqual(self.commands()[:1], [DOWN if raw == UP else UP])

    def test_what_waited_for_a_lost_stop_frame_is_not_carried_out_minutes_later(self):
        # After three minutes it is taken for closed.  A position ordered on
        # the way down is as old by then: it must not set off out of the blue.
        for ordered_after, carried_out in ((5, False), (140, False), (170, True)):
            with self.subTest(ordered_after=ordered_after):
                self.rec.clear()
                cover = self.make(position_feedback=True)
                cover.on_own(frame(DOWN))
                self.seconds(cover, ordered_after)
                cover.set_position(50)
                self.seconds(cover, 300)
                self.assertEqual(UP in self.rec.sent, carried_out)

    def test_a_late_stop_frame_changes_nothing(self):
        cover = self.make()
        cover.on_own(frame(UP))
        self.seconds(cover, int(cover_module.TRACKING_TIMEOUT) + 1)
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("state"), "open")

    def test_a_slow_one_with_a_travel_time_is_given_its_time(self):
        cover = self.make(travel_time=400)
        cover.on_own(frame(UP))
        self.seconds(cover, 190)
        self.assertEqual(self.last("state"), "opening")
        self.seconds(cover, 20)
        self.assertEqual(self.shown(), ("open", "100"))

    def test_before_the_first_travel_nothing_is_claimed(self):
        # Neither "stopped" nor a restart of Home Assistant makes us know more:
        # the state the broker kept from before our start stays as it is.
        for config in ({}, {"travel_time": 25}):
            with self.subTest(config=config):
                self.rec.clear()
                cover = self.make(**config)
                cover.on_own(frame(STOP))
                cover.publish_state()
                self.assertEqual(self.rec.published, [])
                cover.on_own(frame(DOWN))
                self.assertEqual(self.last("state"), "closing")

    def test_with_a_travel_time_the_stop_counts_at_once(self):
        # A basic actuator refuses the position; waiting for it kept the
        # shutter "closing" for eight seconds after every stop.
        cover = self.make(travel_time=20)
        cover.on_own(frame(DOWN))
        for _ in range(5):
            self.rec.advance(1.0)
            cover.tick()
        cover.on_own(frame(STOP))
        self.assertEqual(self.rec.sent, [])
        self.assertEqual((self.last("state"), self.last("position")), ("open", "25"))

    def test_with_a_travel_time_it_is_asked_what_it_can_answer(self):
        # Asked for its position alone it refused every round, and after the
        # third the address counted as dead: "unavailable" after ten minutes.
        cover = self.make(travel_time=20)
        self.assertEqual(cover.poll_frames(), ("*#2*21##", ASK))
        cover.on_own(frame("*#2*21*10*10*40*001*0##"))      # this one does know it
        self.assertEqual(cover.poll_frames(), (ASK,))

    def by_the_clock(self, **config) -> Cover:
        """A basic actuator with a travel time, closed and at rest."""
        cover = self.make(**{"travel_time": 50, **config})
        cover.on_own(frame(DOWN))
        self.seconds(cover, 60)
        cover.on_own(frame(STOP))
        self.assertEqual(self.last("state"), "closed")
        self.rec.clear()
        return cover

    def test_with_a_travel_time_it_sets_off_at_once(self):
        # It refuses the position command and the question that followed: the
        # shutter set off eight seconds after the slider.
        for config in ({}, {"advanced": False}, {"position_control": "software"}):
            with self.subTest(config=config):
                cover = self.by_the_clock(**config)
                cover.set_position(60)
                self.assertEqual(self.rec.sent, [UP, ASK])
                # Asked in a round and still no answer: it will not give one now
                # either, and the stop must not wait for that.
                cover.on_own(frame(UP))
                cover.poll_frames()
                self.rec.clear()
                cover.set_position(80)
                self.assertEqual(self.rec.sent, [UP])

    def test_with_a_travel_time_an_end_position_is_ordered_again_too(self):
        for target, raw, shown in ((100, UP, ("open", "100")), (0, DOWN, ("closed", "0"))):
            with self.subTest(target=target):
                cover = self.by_the_clock()
                cover.poll_frames()
                self.rec.clear()
                cover.set_position(target)
                self.seconds(cover, 4)
                self.assertEqual(self.commands(), [raw, raw])
                cover.on_own(frame(raw))
                self.seconds(cover, 200)
                self.assertEqual((self.commands(), self.shown()), ([raw, raw], shown))
                # The slider at the end it is at already: one frame too many is nothing.
                self.rec.clear()
                cover.set_position(target)
                self.assertEqual(self.commands(), [raw])

    def test_with_a_travel_time_nothing_is_repeated_against_the_wall(self):
        # Closed already and told to close it does not start - and a moment later
        # somebody opens it by hand.  The repeated order sent it back.
        cover = self.by_the_clock()
        cover.set_position(0)
        self.seconds(cover, 2)
        cover.on_own(frame(UP))
        self.seconds(cover, 60)
        self.assertEqual((self.commands(), self.shown()), ([DOWN], ("open", "100")))
        cover.on_own(frame(STOP))
        cover.set_position(0)                               # the next one is, as always
        self.seconds(cover, 4)
        self.assertEqual(self.commands(), [DOWN] * 3)

    def test_with_a_travel_time_at_the_end_already(self):
        # Its relay is still switched on.  Asked whether it has set off it says
        # so - and was ordered once more every three seconds, for minutes.
        cover = self.make(travel_time=20)
        cover.on_own(frame(UP))
        self.seconds(cover, 25)
        self.rec.clear()
        cover.set_position(100)
        self.seconds(cover, 4)
        cover.on_own(frame(UP))
        self.seconds(cover, 60)
        self.assertEqual((self.commands(), self.last("state")), ([UP, UP], "open"))

    def test_with_a_travel_time_somebody_opens_it_though_it_is_open(self):
        # At the end already, but the motor does run: that is what is shown.
        cover = self.make(travel_time=20)
        cover.on_own(frame(UP))
        self.seconds(cover, 25)
        cover.on_own(frame(STOP))
        cover.on_own(frame(UP))
        self.assertEqual(self.last("state"), "opening")
        cover.on_own(frame(STOP))
        self.assertEqual((self.last("state"), self.last("position")), ("open", "100"))

    def test_with_a_travel_time_nothing_is_repeated_after_a_stop(self):
        for target in (60, 100):
            with self.subTest(target=target):
                cover = self.by_the_clock()
                cover.set_position(target)
                cover.on_command(cover.command_topic, "STOP")
                self.seconds(cover, 60)
                self.assertEqual(self.commands(), [UP, STOP])

    def test_with_a_travel_time_a_new_target_counts_during_the_travel(self):
        # It ran on to the end and came back from there.
        for target, answers in ((60, [UP]), (20, [STOP, DOWN])):
            with self.subTest(target=target):
                cover = self.by_the_clock()
                cover.on_command(cover.command_topic, "OPEN")
                cover.on_own(frame(UP))
                self.seconds(cover, 20)                     # 40 %
                self.rec.clear()
                cover.set_position(target)
                self.assertEqual(self.rec.sent, [answers[-1], ASK])
                for raw in answers:
                    cover.on_own(frame(raw))
                self.seconds(cover, 10)
                self.assertEqual(self.commands(), [answers[-1], STOP])

    def test_one_that_knows_better_gets_the_position_command(self):
        cover = self.by_the_clock()
        cover.on_own(frame("*#2*21*10*10*0*001*0##"))
        cover.set_position(60)
        self.assertEqual(self.rec.sent, ["*#2*21*#11#001#1*60##"])
        cover = self.by_the_clock(position_control="native")
        cover.set_position(60)
        self.assertEqual(self.rec.sent, ["*#2*21*#11#001#1*60##"])

    def test_next_to_nothing_is_closed(self):
        # "Open, 0 %" is what Home Assistant showed.
        cover = self.by_the_clock()
        cover.on_own(frame(UP))
        self.rec.advance(0.2)
        cover.on_own(frame(STOP))
        self.assertEqual(self.shown(), ("closed", "0"))

    def test_every_fraction_of_a_second_counts(self):
        cover = self.by_the_clock(travel_time=10)
        cover.on_own(frame(UP))
        self.seconds(cover, 4)
        self.rec.advance(0.9)                               # 49 %, last shown at 40
        cover.set_position(45)
        self.assertEqual(self.commands(), [DOWN])
        cover.on_own(frame(DOWN))                           # turned round without a stop
        self.rec.advance(0.9)
        cover.on_own(frame(STOP))
        self.assertEqual(self.shown(), ("open", "40"))
        # The same at the wall switch.
        cover.on_own(frame(UP))
        self.rec.advance(0.9)
        cover.on_own(frame(DOWN))
        self.rec.advance(1.9)
        cover.on_own(frame(STOP))
        self.assertEqual(self.shown(), ("open", "30"))

    def test_one_percent_is_open(self):
        cover = self.by_the_clock()
        cover.on_own(frame(UP))
        self.rec.advance(0.5)
        cover.on_own(frame(STOP))
        self.assertEqual(self.shown(), ("open", "1"))

    def test_already_there_the_slider_goes_back(self):
        cover = self.by_the_clock()
        cover.on_own(frame(UP))
        self.seconds(cover, 20)
        cover.on_own(frame(STOP))
        self.rec.published.clear()
        cover.set_position(41)
        self.assertEqual((self.rec.sent, self.shown()), ([], ("open", "40")))

    def test_with_a_travel_time_one_that_never_sets_off_is_given_up(self):
        cover = self.by_the_clock()
        cover.set_position(60)
        with self.assertLogs(cover_module._LOGGER, "WARNING"):
            self.seconds(cover, 200)
        self.assertEqual((self.commands()[-1], cover._target), (STOP, None))

    def test_with_a_travel_time_an_order_without_a_start_is_repeated(self):
        # Refused by a busy gateway, or the start frame got lost: then the
        # shutter ran to the end, and Home Assistant showed it closed.
        cover = self.by_the_clock()
        cover.set_position(60)
        self.seconds(cover, 4)
        self.assertEqual(self.rec.sent, [UP, ASK, UP, "*#2*21##"])
        cover.on_own(frame(UP))
        self.seconds(cover, 31)
        self.assertEqual(self.commands(), [UP, UP, STOP])

    def test_every_order_has_a_start_of_its_own(self):
        # Three targets in one breath.  The start of the second was taken for a
        # hand at the wall switch, and the third ended at the bottom.
        cover = self.by_the_clock()
        cover.on_own(frame(UP))
        self.seconds(cover, 20)
        cover.on_own(frame(STOP))                           # 40 %
        self.rec.clear()
        for target in (20, 80, 30):
            cover.set_position(target)
        self.assertEqual(self.commands(), [DOWN, UP, DOWN])
        for raw in (DOWN, STOP, UP, STOP, DOWN):
            cover.on_own(frame(raw))
        self.seconds(cover, 5)
        self.assertEqual(self.commands(), [DOWN, UP, DOWN, STOP])

    def test_with_a_travel_time_a_position_is_reached_by_the_clock(self):
        # There is nobody to ask, so nothing ever counted as progress: every
        # drive was given up and stopped after ten seconds, wherever it was.
        cover = self.by_the_clock()
        cover.set_position(60)
        cover.on_own(frame(UP))
        seconds = 0
        while STOP not in self.rec.sent and seconds < 60:
            self.rec.advance(1.0)
            cover.tick()
            seconds += 1
        self.assertIn(seconds, (29, 30, 31))                # 60 % of 50 s
        cover.on_own(frame(STOP))
        self.assertAlmostEqual(float(self.last("position")), 60, delta=3)

    def test_with_a_travel_time_the_wall_has_the_last_word_too(self):
        cover = self.by_the_clock()
        cover.set_position(60)
        cover.on_own(frame(UP))
        for _ in range(10):
            self.rec.advance(1.0)
            cover.tick()
        cover.on_own(frame(STOP))                           # by hand, at 20 %
        self.rec.clear()
        self.seconds(cover, 200)
        self.assertEqual(self.rec.sent, [], "it was stopped again, minutes later")
        cover.on_own(frame(UP))                             # and on, to the top
        for _ in range(60):
            self.rec.advance(1.0)
            cover.tick()
        self.assertEqual((self.rec.sent, self.last("state")), ([], "open"))

    def test_with_a_travel_time_behind_a_gateway_that_repeats_the_command(self):
        cover = self.by_the_clock(travel_time=25)
        cover.on_command(cover.command_topic, "OPEN")
        cover.on_own(frame(UP))
        self.seconds(cover, 10)                             # 40 %
        cover.set_position(20)
        cover.on_own(frame(DOWN))                           # the command once more
        cover.on_own(frame(STOP))
        self.seconds(cover, 1)                              # it takes a second to turn round
        cover.on_own(frame(DOWN))
        self.seconds(cover, 4)
        self.assertEqual(self.commands(), [UP, DOWN])
        self.seconds(cover, 2)
        self.assertEqual(self.commands(), [UP, DOWN, STOP])

    def test_with_a_travel_time_a_stop_at_the_wall_frees_the_slats(self):
        cover = self.by_the_clock(tilt_time=1.0)
        cover.set_position(60)
        cover.on_own(frame(UP))
        self.seconds(cover, 10)
        cover.on_own(frame(STOP))
        self.seconds(cover, 2)
        self.rec.clear()
        cover.set_tilt(0)
        self.assertEqual(self.commands(), [DOWN])

    def test_travel_time_estimates_the_position(self):
        cover = self.make(travel_time=20)
        self.assertEqual(cover.position, 50)
        cover.on_own(frame("*2*1*21##"))
        self.rec.advance(5.0)
        cover.tick()
        self.assertEqual(self.last("position"), "75")
        self.rec.advance(10.0)
        cover.tick()
        self.assertEqual((self.last("position"), self.last("state")), ("100", "open"))


class TestCommands(CoverTestCase):
    def test_what_is_understood_is_not_complained_about(self):
        cover = self.make(tilt_time=1.0)
        with self.assertNoLogs(cover_module._LOGGER, "WARNING"):
            cover.on_command(cover.set_tilt_topic, "STOP")
            cover.on_command(cover.set_tilt_topic, "40")
            cover.on_command(cover.set_position_topic, "40")

    def test_open_close_stop(self):
        cover = self.make()
        for payload in ("OPEN", "close", " STOP "):
            cover.on_command(cover.command_topic, payload)
        self.assertEqual(self.rec.sent, [UP, DOWN, STOP])

    def test_garbage_is_refused_with_a_warning(self):
        cover = self.make(tilt_time=1.0)
        with self.assertLogs(cover_module._LOGGER, "WARNING"):
            cover.on_command(cover.command_topic, "UP")
            for payload in ("abc", "nan", "inf", ""):
                cover.on_command(cover.set_position_topic, payload)
                cover.on_command(cover.set_tilt_topic, payload)
        self.assertEqual(self.rec.sent, [])

    def test_positions_are_clamped(self):
        cover = self.make()
        cover.on_command(cover.set_position_topic, "150")
        cover.on_command(cover.set_position_topic, "-3")
        cover.on_command(cover.set_position_topic, "42.7")
        self.assertEqual(self.rec.sent, ["*#2*21*#11#001#1*100##", "*#2*21*#11#001#1*0##",
                                         "*#2*21*#11#001#1*42##"])


if __name__ == "__main__":
    unittest.main()
