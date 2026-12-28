"""Voice first (directive #9 B and C): spoken commands, what is said aloud, wording, spoken
approvals, echo handling and the turn-taking around them. Fake adapters; real recognition and the
real voice are measured by scripts/voice/ (docs/verification/d9/)."""

from __future__ import annotations

import asyncio
import itertools
import re
from typing import Any

import pytest

from tests.test_voice import FakeCore, FakeTts, Harness, frames, run
from vector.core import ChatCommand
from vector.kernel import persona, style
from vector.voice import commands, spoken
from vector.voice.approvals import ApprovalDesk, StepInfo
from vector.voice.commands import Command
from vector.voice.echo import same_words
from vector.voice.heard import to_request
from vector.voice.session import SessionConfig

# ---- commands -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "name", "args"),
    [
        ("Rotate it to the left.", "view.rotate", {"x": 0.0, "y": -45.0}),
        ("turn the arm right 90 degrees", "view.rotate", {"x": 0.0, "y": 90.0}),
        ("لف الموديل شمال شوية.", "view.rotate", {"x": 0.0, "y": -45.0}),
        ("لفه يمين 90 درجة", "view.rotate", {"x": 0.0, "y": 90.0}),
        ("zoom in", "view.zoom", {"factor": 1.4}),
        ("بعد شوية", "view.zoom", {"factor": 0.7}),
        ("explode the model", "view.explode", {"amount": 1.0}),
        ("فك الموديل", "view.explode", {"amount": 1.0}),
        ("put it back together", "view.explode", {"amount": 0.0}),
        ("play the motion", "motion.play", {}),
        ("شغل الحركة", "motion.play", {}),
        ("undo", "edit.undo", {}),
        ("تراجع", "edit.undo", {}),
        ("go back", "back", {}),
        ("ارجع لورا", "back", {}),
        ("close it", "close", {}),
        ("اقفل", "close", {}),
        ("open the studio", "open", {"view": "studio", "label": "studio.title"}),
        ("افتح الستوديو", "open", {"view": "studio", "label": "studio.title"}),
        ("روح للرئيسية", "home", {}),
        ("show the text", "text.show", {}),
        ("وريني الكلام", "text.show", {}),
        ("hide the chat", "text.hide", {}),
        ("stop talking", "speech.stop", {}),
        ("اسكت", "speech.stop", {}),
        ("more serious", "style.tune", {"tune": "serious"}),
        ("خليك جد", "style.tune", {"tune": "serious"}),
        ("talk less", "style.tune", {"tune": "brief"}),
        ("كلام أقل", "style.tune", {"tune": "brief"}),
        ("هزر أكتر", "style.tune", {"tune": "humour"}),
        ("light mode", "power.set", {"mode": "light"}),
        ("وضع خفيف", "power.set", {"mode": "light"}),
        ("go to sleep", "session.sleep", {}),
    ],
)
def test_spoken_commands(said: str, name: str, args: dict[str, Any]) -> None:
    assert commands.parse(said) == Command(name, args)
    assert name in commands.COMMANDS


@pytest.mark.parametrize(
    "said",
    [
        "rotate the arm and compute the stress",
        "design a robotic arm",
        "make it 20 mm longer",
        "what is the time",
        "run a stress analysis on the bracket",
        "start the motor design",
        "صمم دراع روبوت",
        "خلي الطول 300",
        "احسب الإجهاد على الدراع",
        "open a valve after ten seconds and measure the pressure",
        "explain how a gearbox reduces speed",
        "",
    ],
)
def test_requests_are_never_swallowed_as_commands(said: str) -> None:
    assert commands.parse(said) is None


def test_every_workspace_name_opens_something() -> None:
    names = commands.targets()
    assert len(names) > 60
    for words, target in names:
        assert "view" in target or "screen" in target
        got = commands.parse("open " + " ".join(words))
        assert got is not None and got.name in ("open", "home", "text.show"), words


# ---- words to numbers and back ------------------------------------------------------------------


def test_spoken_egyptian_numbers_reach_the_core_as_digits() -> None:
    assert to_request("خلي الطول تلتمية وعشرين ملي.") == "خلي الطول 320 مم."
    assert to_request("طوله ستمية ملي وحمولته خمسة كيلو") == "طوله 600 مم وحمولته 5 كجم"
    assert to_request("خمسة كيلو وات") == "5 كيلو وات"  # kilowatts, not kilograms
    assert to_request("واحد منهم كبير") == "واحد منهم كبير"
    same = "Design an arm with a 600 mm reach"
    assert to_request(same) == same


def test_numbers_are_said_as_people_say_them() -> None:
    assert spoken.say_number(39.8956) == "39.9"
    assert spoken.say_number(332798) == "333000"
    assert spoken.say_number(0.000309) == "0.000309"
    assert spoken.number_ar("152") == "مية واتنين وخمسين"
    assert spoken.number_ar("23300") == "تلاتة وعشرين ألف وتلتمية"
    assert spoken.number_ar("1.46") == "واحد فاصلة ستة وأربعين"
    assert spoken.number_ar("2.5") == "اتنين ونص"
    assert spoken.number_ar("1.05") == "واحد فاصلة صفر خمسة"
    said = spoken.summary("The wire needs 0.000309019 metres and 332798 W at 39.8956 N*m.", "en")
    assert said == "The wire needs 0.309 millimetres and 333 kilowatts at 39.9 newton metres."


# ---- what is said of a result ------------------------------------------------------------------

REPORT = """Lightweight arm (engine: forge, tool forge.design)

The arm weighs 5.7134 kg and reaches 600 mm. The lowest safety factor is 1.462 at the elbow.
✓ s1 forge.design (compute): completed; tool verification: numerically_verified
| part | mass |
|------|------|
| base | 1.2 kg |
{"job": "fj_3516c97be71c4b06"}
Files: arm6_render.png, /home/user/x/arm.step, sha256:0011223344556677
Verification: passed (3 checks)
Planned by provider/model · 3 steps · verified"""


def test_a_report_becomes_one_to_three_plain_sentences() -> None:
    said = spoken.summary(REPORT, "en")
    assert "5.71 kilograms" in said and "1.46" in said
    assert 1 <= len(re.findall(r"[.!?](?:\s|$)", said)) <= 3
    for hidden in ("fj_", "png", "step", "sha256", "|", "{", "✓", "forge.", "Planned", "/home"):
        assert hidden not in said
    assert not spoken.failed_check(REPORT)
    assert spoken.failed_check("x\nPlanned by a/b · 1 steps · NOT verified")


# ---- wording -----------------------------------------------------------------------------------


def test_lines_vary_and_every_moment_exists_in_both_languages() -> None:
    for moment, langs in style.LINES.items():
        assert langs["en"] and langs["ar"], moment
        assert all(re.search("[؀-ۿ]", x) for x in langs["ar"]), moment
    s = style.Speaker(seed=1)
    settings = persona.OwnerSettings(humour="off")
    said = [s.line("start", "ar", settings) for _ in range(12)]
    assert all(a != b for a, b in itertools.pairwise(said))
    assert len(set(said)) == len(style.LINES["start"]["ar"])


def test_humour_never_reaches_a_failure_an_approval_or_a_safety_line() -> None:
    assert not set(style.NEVER_LIGHT) & set(style.LIGHT)
    s = style.Speaker(seed=3)
    lively = persona.OwnerSettings(humour="more")
    sober = persona.OwnerSettings(humour="off")
    light = {x for m in style.LIGHT.values() for lines in m.values() for x in lines}
    assert any(s.line("start", "en", lively) in light for _ in range(20))
    assert not any(s.line("start", "en", sober) in light for _ in range(40))
    for moment in style.NEVER_LIGHT:
        got = s.line(moment, "en", lively, why="x", what="y")
        assert got not in light


def test_tone_changes_by_voice_are_owner_settings() -> None:
    d = persona.DEFAULT
    assert (d.humour, d.talk) == ("dry", "short")
    assert style.tuned(d, "serious").humour == "off"
    assert style.tuned(d, "humour").humour == "more"
    assert style.tuned(d, "brief").talk == "minimal"
    assert style.tuned(d, "talkative").talk == "full"
    assert "read aloud" in style.clause(d, spoken=True)
    assert "read aloud" not in style.clause(d)
    assert "Egyptian Arabic" in style.clause(d)


# ---- the session ------------------------------------------------------------------------------


class ToolCore(FakeCore):
    """A request that runs tools: events first, then the whole report."""

    def __init__(self, report: str = REPORT, delay: float = 0.0, end: dict[str, Any] | None = None):
        super().__init__([report], delay)
        self.end = end or {"type": "chat.complete"}

    async def handle(self, cmd: ChatCommand, emit: Any) -> None:
        self.commands.append(cmd)
        try:
            await emit({"type": "plan.proposed", "plan": {"steps": [{}, {}, {}]}})
            await emit({"type": "plan.step", "state": "run", "step": "s1"})
            await asyncio.sleep(self.delay)
            if self.end["type"] == "chat.complete":
                await emit({"type": "chat.delta", "text": self.parts[0]})
            await emit(self.end)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise


def quick(**kw: Any) -> SessionConfig:
    return SessionConfig(partial_interval_s=0, ack_delay_s=0.01, **kw)


async def ready(h: Harness) -> None:
    await h.session.start()
    await h.session.set_mic(True)


def said(h: Harness) -> list[str]:
    return [text for _, text in h.tts.spoken]


def test_a_command_is_sent_to_the_interface_and_the_core_never_sees_it() -> None:
    async def go() -> None:
        h = Harness(["Rotate it to the left.", "Open the studio."], config=quick())
        await ready(h)
        h.session.view.model_open = True
        await h.utter()
        await h.settle(lambda: "ui.command" in h.kinds())
        cmd = next(e for e in h.events if e["type"] == "ui.command")
        assert cmd == {
            "type": "ui.command",
            "command": "view.rotate",
            "args": {"x": 0.0, "y": -45.0},
        }
        assert h.tts.spoken == []  # the movement is the answer
        await h.utter()
        await h.settle(lambda: len(h.tts.spoken) == 1)
        assert h.core.commands == []
        await h.session.close()

    run(go())


def test_a_view_command_without_an_open_model_says_so() -> None:
    async def go() -> None:
        h = Harness(["zoom in"], config=quick())
        await ready(h)
        await h.utter()
        await h.settle(lambda: len(h.tts.spoken) == 1)
        assert "ui.command" not in h.kinds()
        assert said(h) == [style.LINES["nothing_open"]["en"][0]]
        await h.session.close()

    run(go())


def test_a_report_is_acknowledged_and_summed_up_not_read_out() -> None:
    async def go() -> None:
        core = ToolCore(delay=0.2)
        h = Harness(["Design a light robotic arm"], core=core, config=quick())
        await ready(h)
        await h.utter()
        await h.settle(lambda: "tts.end" in h.kinds())
        text = said(h)
        assert text[0] in style.LINES["start"]["en"] + style.LIGHT["start"]["en"]
        assert "5.71 kilograms" in " ".join(text[1:])
        assert not re.search(r"fj_|\.png|forge\.|[|{]", " ".join(text))
        assert len(text) <= 5
        assert core.commands[0].spoken is True
        # the interface got the whole report
        assert any(REPORT in str(e.get("text")) for e in h.events if e["type"] == "chat.delta")
        await h.session.close()

    run(go())


def test_long_work_gets_a_progress_line_and_a_command_does_not_stop_it() -> None:
    async def go() -> None:
        core = ToolCore(delay=1.2)
        h = Harness(
            ["Design a light robotic arm", "zoom in"], core=core, config=quick(progress_s=(0.15,))
        )
        await ready(h)
        h.session.view.model_open = True
        await h.utter()
        await h.settle(lambda: any("of 3" in t for t in said(h)))
        await h.utter()
        await h.settle(lambda: "ui.command" in h.kinds())
        await h.settle(lambda: any("5.71" in t for t in said(h)))
        assert core.cancelled == 0 and len(core.commands) == 1
        await h.session.close()

    run(go())


def test_a_failure_is_said_first_and_plainly() -> None:
    async def go() -> None:
        end = {"type": "chat.failed", "error": {"message": "The mesh has no elements."}}
        h = Harness(["Compute the stress"], core=ToolCore(end=end), config=quick())
        await ready(h)
        await h.utter()
        await h.settle(lambda: "tts.end" in h.kinds())
        assert any("The mesh has no elements." in t for t in said(h))
        assert not any(t in style.LINES["done"]["en"] for t in said(h))
        await h.session.close()

    run(go())


def test_tone_by_voice_changes_what_is_said_next() -> None:
    async def go() -> None:
        saved: list[persona.OwnerSettings] = []
        h = Harness(["talk less"], config=quick())
        h.session._settings = lambda: saved[-1] if saved else persona.DEFAULT
        h.session._save_settings = saved.append
        await ready(h)
        await h.utter()
        await h.settle(lambda: "tts.end" in h.kinds())
        assert saved[-1].talk == "minimal" and h.session._limit == 1
        await h.session.close()

    run(go())


# ---- its own voice ------------------------------------------------------------------------------


def test_words_vector_just_said_are_not_a_request() -> None:
    assert same_words("the lowest safety factor is 1.46", ["The lowest safety factor is 1.46."])
    assert not same_words("make it longer please", ["The lowest safety factor is 1.46."])

    async def go() -> None:
        core = FakeCore(parts=["The lowest safety factor is one point four."])
        h = Harness(["What is it?", "safety factor is one point four"], core=core, config=quick())
        await ready(h)
        await h.utter()
        await h.settle(lambda: "tts.chunk" in h.kinds())
        await h.session.on_playback(True)
        await h.feed(frames(290, True) + frames(1400, False))  # too short to be a barge-in
        await h.settle(lambda: h.session.stats.echoes == 1)
        assert len(core.commands) == 1
        await h.session.close()

    run(go())


# ---- approvals ----------------------------------------------------------------------------------

LOW = StepInfo("ap1", "ex1", None, "research.search", 2, False, "search")


class FakePort:
    def __init__(self, step: StepInfo | None = LOW) -> None:
        self.info = step
        self.decisions: list[bool] = []
        self.ran = 0

    def step(self, execution_id: str, run_id: str | None) -> StepInfo | None:
        return self.info

    def decide(self, step: StepInfo, approve: bool) -> bool:
        self.decisions.append(approve)
        return True

    async def run(self, step: StepInfo) -> dict[str, Any]:
        self.ran += 1
        return {"type": "chat.complete", "text": "Found 12 sources."}


ERR = {"cause": "awaiting_approval", "execution_id": "ex1"}


def test_yes_counts_only_with_the_word_on_the_screen() -> None:
    now = [0.0]
    desk = ApprovalDesk(FakePort(), clock=lambda: now[0])
    ask = desk.begin(ERR, "en")
    assert ask is not None and ask.by_voice and ask.word
    assert desk.answer("yes", near_speech=False) == "again"
    assert desk.answer(f"yes {ask.word}", near_speech=True) == "again"  # while VECTOR talks
    assert desk.answer(f"yes, {ask.word}", near_speech=False) == "yes"
    assert desk.answer(f"no, not {ask.word}", near_speech=False) == "no"
    assert desk.answer("design an arm", near_speech=False) == "none"
    now[0] = 100.0
    assert desk.answer(f"yes {ask.word}", near_speech=False) == "card"  # too late


def test_a_recording_of_yes_runs_out_of_tries() -> None:
    desk = ApprovalDesk(FakePort())
    assert desk.begin(ERR, "ar") is not None
    assert desk.answer("أيوه", near_speech=False) == "again"
    assert desk.answer("أيوه موافق", near_speech=False) == "card"


@pytest.mark.parametrize(
    "step",
    [
        StepInfo("a", "e", None, "home.control_sensitive", 4, False),
        StepInfo("a", "e", None, "programming.run", 3, False),
        StepInfo("a", "e", None, "research.search", 2, True),  # asked for by outside content
    ],
)
def test_higher_risk_stays_on_the_card(step: StepInfo) -> None:
    desk = ApprovalDesk(FakePort(step))
    ask = desk.begin(ERR, "en")
    assert ask is not None and not ask.by_voice
    assert ask.event()["word"] is None
    assert desk.open is None
    assert desk.answer(f"yes {ask.word}", near_speech=False) == "none"


def test_the_spoken_question_and_answer_run_the_step() -> None:
    async def go() -> None:
        end = {"type": "chat.blocked", "text": "waiting (execution ex1)", "error": ERR}
        port = FakePort()
        h = Harness(["Search the papers", "?", "?"], core=ToolCore(end=end), config=quick())
        h.session.desk = ApprovalDesk(port)
        await ready(h)
        await h.utter()
        await h.settle(lambda: "approval.ask" in h.kinds() and "tts.end" in h.kinds())
        ask = next(e for e in h.events if e["type"] == "approval.ask")
        assert ask["by_voice"] is True
        spoken_so_far = " ".join(said(h))
        assert ask["word"] not in spoken_so_far and "ex1" not in spoken_so_far
        h.stt.texts = [f"yes {ask['word']}"]
        h.session._quiet_since = 0.0
        await h.utter()
        await h.settle(lambda: any("12 sources" in t for t in said(h)))
        assert port.decisions == [True] and port.ran == 1
        assert ask["word"] not in str(h.audits)
        await h.session.close()

    run(go())


def test_a_spoken_no_refuses_and_runs_nothing() -> None:
    async def go() -> None:
        end = {"type": "chat.blocked", "text": "waiting", "error": ERR}
        port = FakePort()
        h = Harness(["ابحث في الأوراق", "لأ"], core=ToolCore(end=end), config=quick())
        h.session.desk = ApprovalDesk(port)
        await ready(h)
        await h.utter()
        await h.settle(lambda: "tts.end" in h.kinds())
        await h.utter()
        await h.settle(lambda: "approval.closed" in h.kinds())
        assert port.decisions == [False] and port.ran == 0
        await h.session.close()

    run(go())


def test_the_transcript_is_ready_before_the_pause_ends() -> None:
    async def go() -> None:
        h = Harness(["What is the status?"], tts=FakeTts(), config=quick())
        await ready(h)
        for f in frames(900, True):
            await h.session.on_frame(f)
        for f in frames(1000, False):
            await h.session.on_frame(f)
            await asyncio.sleep(0)
        await h.settle(lambda: len(h.core.commands) == 1)
        assert h.session.stats.early_hits == 1 and h.stt.calls == 1
        assert h.core.commands[0].content == "What is the status?"
        await h.session.close()

    run(go())


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("Make the upper arm 320 mm long.", {"reach_mm": 600.0, "upper_mm": 320.0}),
        ("make the reach 700 mm and the payload 2 kg", {"reach_mm": 700.0, "payload_kg": 2.0}),
        ("make the arm 50 mm longer", {"reach_mm": 650.0}),
        ("make the forearm 20 mm shorter", {"reach_mm": 580.0, "upper_mm": 330.0}),
        ("خلي العضد 320 مم", {"reach_mm": 600.0, "upper_mm": 320.0}),
        ("زود المدى 50 مم", {"reach_mm": 650.0}),
        ("خلي الدراع يشيل 2 كجم", {"reach_mm": 600.0, "payload_kg": 2.0}),
        ("don't make the arm 700 mm", None),
        ("what if the reach is 700 mm", None),
        ("set the upper arm to 600 mm", None),  # longer than the arm allows
        ("make the arm stronger", None),
    ],
)
def test_a_change_to_the_arm_just_designed(text: str, want: dict[str, float] | None) -> None:
    from vector.core import revise

    got = revise.read(text, "machine.arm", {"reach_mm": 600.0})
    assert (got.arguments if got else None) == want
    assert revise.read(text, "forge.fea", {"reach_mm": 600.0}) is None


@pytest.mark.parametrize(
    ("text", "args"),
    [
        ("صمم دراع روبوت طوله 600 ملي.", {"reach_mm": 600.0}),
        ("عايز اعمل دراع روبوت طوله 600 مم ويشيل 2 كجم", {"reach_mm": 600.0, "payload_kg": 2.0}),
        ("اعمل دراع روبوت يشيل كيلو", {"payload_kg": 1.0}),
    ],
)
def test_everyday_egyptian_designs_the_arm(text: str, args: dict[str, float]) -> None:
    from vector.core.engines import read_intent

    got = read_intent(text)
    assert got is not None and (got.tool_id, got.arguments) == ("machine.arm", args)


def test_the_label_of_the_tool_is_not_said() -> None:
    from vector.voice.spoken import summary

    said = summary(
        "Designing a robot arm (about a minute) (engine: arm design (CAD, solver), tool "
        "machine.arm)\n\nRobot arm, 600 mm reach: 5.9 kg. All 17 checks are met.",
        "en",
    )
    assert said == "Robot arm, 600 millimetres reach: 5.9 kilograms. All 17 checks are met."
