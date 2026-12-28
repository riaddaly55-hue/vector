import asyncio
import logging
from pathlib import Path

import pytest

from vector.kernel.capabilities import CapabilityRegistry, Maturity
from vector.kernel.errors import RegistryError
from vector.kernel.events import Event, EventBus, topic_matches
from vector.kernel.hardware import detect, recommend
from vector.kernel.logging import configure_logging
from vector.kernel.redaction import REDACTED, redact, redact_text

# ---- events ---------------------------------------------------------------


def test_topic_matching() -> None:
    assert topic_matches("*", "a.b")
    assert topic_matches("guardian", "guardian.decision")
    assert topic_matches("guardian.decision", "guardian.decision")
    assert not topic_matches("guardian", "guardianx.decision")


def test_invalid_topic_rejected() -> None:
    with pytest.raises(ValueError):
        Event(topic="Bad Topic")


def test_handlers_and_failure_isolation(bus: EventBus, caplog: pytest.LogCaptureFixture) -> None:
    seen: list[str] = []

    def boom(_: Event) -> None:
        raise RuntimeError("handler bug")

    bus.on("x", boom)
    off = bus.on("x", lambda e: seen.append(e.topic))
    bus.emit("x.y")
    assert seen == ["x.y"]
    assert "handler failed" in caplog.text
    off()
    bus.emit("x.z")
    assert seen == ["x.y"]


def test_subscription_drops_oldest_when_full(bus: EventBus) -> None:
    async def run() -> None:
        sub = bus.subscribe("t", maxsize=2)
        for i in range(5):
            bus.emit("t", {"i": i})
        assert sub.dropped == 3
        assert (await sub.get()).payload["i"] == 3
        assert (await sub.get()).payload["i"] == 4
        sub.close()
        assert bus.subscriber_count == 0

    asyncio.run(run())


def test_history_bounded_and_filtered() -> None:
    bus = EventBus(history_size=3)
    for t in ("a", "b", "a.c", "a"):
        bus.emit(t)
    assert [e.topic for e in bus.history()] == ["b", "a.c", "a"]
    assert [e.topic for e in bus.history("a")] == ["a.c", "a"]


# ---- redaction ------------------------------------------------------------


@pytest.mark.parametrize(
    "secret",
    [
        "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123",
        "sk-proj-abcdefghijklmnopqrstuvwxyz",
        "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        "AKIAABCDEFGHIJKLMNOP",
        "Bearer abcdefghijklmnopqrstuvwx",
    ],
)
def test_redact_text(secret: str) -> None:
    out = redact_text(f"key is {secret} ok")
    assert secret not in out and REDACTED in out


def test_redact_nested_sensitive_keys() -> None:
    data = {"api_key": "x", "nested": [{"password": "p", "note": "fine"}], "n": 3}
    assert redact(data) == {
        "api_key": REDACTED,
        "nested": [{"password": REDACTED, "note": "fine"}],
        "n": 3,
    }


def test_logging_redacts(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", json_output=True)
    logging.getLogger("t").info("token sk-ant-api03-SECRETSECRETSECRET123 here")
    err = capsys.readouterr().err
    assert "SECRETSECRET" not in err and REDACTED in err
    configure_logging("INFO", json_output=False)


# ---- hardware -------------------------------------------------------------


def test_detect_with_fake_proc(tmp_path: Path) -> None:
    (tmp_path / "self").mkdir()
    (tmp_path / "meminfo").write_text("MemTotal:  2867200 kB\nMemAvailable: 1433600 kB\n")
    (tmp_path / "cpuinfo").write_text(
        "model name\t: Intel(R) Celeron(R) N4020\nflags\t\t: sse sse2 sse4_2\n"
    )
    (tmp_path / "self" / "status").write_text("VmRSS:\t  51200 kB\n")
    hw = detect(tmp_path, proc=tmp_path)
    assert hw.mem_total_mb == 2800 and hw.mem_available_mb == 1400
    assert hw.cpu_model and "Celeron" in hw.cpu_model
    assert hw.has_avx2 is False
    assert hw.process_rss_mb == 50.0
    assert hw.recommended_hud_tier == "balanced"
    assert hw.recommended_max_heavy_jobs == 1
    assert hw.local_llm_feasible is False


def test_detect_without_proc(tmp_path: Path) -> None:
    hw = detect(None, proc=tmp_path / "missing")
    assert hw.mem_total_mb is None and hw.recommended_hud_tier == "low"


@pytest.mark.parametrize(
    ("total", "avail", "tier"),
    [
        (2800, 500, "static"),
        (2800, 1000, "low"),
        (2800, 2000, "balanced"),
        (16000, 12000, "ultra"),
    ],
)
def test_recommend_tiers(total: int, avail: int, tier: str) -> None:
    assert recommend(total, avail)[0] == tier


def test_detect_real_machine() -> None:
    hw = detect()
    assert hw.cpu_count >= 1 and hw.python


# ---- capability registry --------------------------------------------------


def test_packaged_registry_loads_and_is_honest() -> None:
    reg = CapabilityRegistry.load()
    assert reg.get("guardian.policy") is not None
    # Nothing may claim tested/production maturity until verified on target hardware.
    assert all(c.maturity not in (Maturity.M4, Maturity.M5) for c in reg.all())
    assert reg.at_least("kernel.config", Maturity.M3)
    # implemented V0 engines are "implementation started", never "completed" ...
    for built in (
        "simulation.engine",
        "engineering.intelligence",
        "scicomp.engine",
        "discovery.engine",
    ):
        assert reg.at_least(built, Maturity.M2) and not reg.at_least(built, Maturity.M3)
    # ... while deferred capabilities with no implementation stay at "approved design"
    for deferred in ("simulation.earth_twin", "guardian.sandbox"):
        assert not reg.at_least(deferred, Maturity.M2)
    assert sum(reg.summary().values()) == len(reg.all())


def test_registry_rejects_duplicates_and_bad_data() -> None:
    dup = "capabilities:\n- {id: a, name: A, phase: 1, maturity: M0}\n- {id: a, name: B, phase: 1, maturity: M0}\n"
    with pytest.raises(RegistryError):
        CapabilityRegistry.from_yaml_text(dup)
    with pytest.raises(RegistryError):
        CapabilityRegistry.from_yaml_text(
            "capabilities:\n- {id: a, name: A, phase: 1, maturity: M9}\n"
        )
    with pytest.raises(RegistryError):
        CapabilityRegistry.from_yaml_text("nothing: here\n")


ROADMAP_ADDITIONS = [
    "interaction.gestures",
    "identity.personality_engine",
    "proactive.engine",
    "perception.vision_advanced",
    "voice.conversation",
    "explain.interactive3d",
    "knowledge_graph.explorer",
    "research.workspace",
    "lab.digital",
    "autopilot.project",
    "interface.universal",
    "learning.engine",
]


def test_roadmap_additions_fully_classified() -> None:
    reg = CapabilityRegistry.load()
    for cap_id in ROADMAP_ADDITIONS:
        cap = reg.get(cap_id)
        assert cap is not None, cap_id
        assert cap.depends_on and cap.feasibility and cap.complexity and cap.priority
        assert cap.hardware and cap.security and cap.notes
    # Existing requirements were preserved, not replaced.
    for cap_id in (
        "tools.vision",
        "voice.layer",
        "evolution.engine",
        "hud.proactive",
        "identity.persona",
    ):
        assert reg.get(cap_id) is not None
    assert "evolution.engine" in reg.dependencies("learning.engine")
    assert reg.dependencies("lab.digital").index("research.engine") < reg.dependencies(
        "lab.digital"
    ).index("research.workspace")


def test_registry_rejects_unknown_and_cyclic_dependencies() -> None:
    unknown = "capabilities:\n- {id: a, name: A, phase: 1, maturity: M0, depends_on: [zz]}\n"
    with pytest.raises(RegistryError, match="unknown"):
        CapabilityRegistry.from_yaml_text(unknown)
    cycle = (
        "capabilities:\n- {id: a, name: A, phase: 1, maturity: M0, depends_on: [b]}\n"
        "- {id: b, name: B, phase: 1, maturity: M0, depends_on: [a]}\n"
    )
    with pytest.raises(RegistryError, match="cycle"):
        CapabilityRegistry.from_yaml_text(cycle)
    with pytest.raises(RegistryError, match="itself"):
        CapabilityRegistry.from_yaml_text(
            "capabilities:\n- {id: a, name: A, phase: 1, maturity: M0, depends_on: [a]}\n"
        )
    with pytest.raises(RegistryError):
        CapabilityRegistry.from_yaml_text(
            "capabilities:\n- {id: a, name: A, phase: 1, maturity: M0, priority: P9}\n"
        )


def test_metrics_sampler_cpu_delta_and_memory(tmp_path):
    from vector.kernel.metrics import MetricsSampler

    proc = tmp_path
    (proc / "meminfo").write_text("MemTotal: 1000 kB\nMemAvailable: 250 kB\n")
    (proc / "stat").write_text("cpu  100 0 100 800 0 0 0 0 0 0\n")
    sampler = MetricsSampler(proc)
    # busy +150, idle +50 -> 75 %
    (proc / "stat").write_text("cpu  200 0 150 850 0 0 0 0 0 0\n")
    m = sampler.sample()
    assert m.cpu_percent == 75.0
    assert m.mem_percent == 75.0
    assert m.gpu_percent is None  # never guessed


def test_metrics_sampler_degrades_without_proc(tmp_path):
    from vector.kernel.metrics import MetricsSampler

    m = MetricsSampler(tmp_path / "missing").sample()
    assert m.cpu_percent is None
    assert m.mem_percent is None


def test_metrics_history_is_bounded(tmp_path):
    from vector.kernel.metrics import MetricsSampler

    (tmp_path / "stat").write_text("cpu  100 0 100 800 0 0 0 0 0 0\n")
    sampler = MetricsSampler(tmp_path, history=3)
    for i in range(5):
        (tmp_path / "stat").write_text(f"cpu  {200 + i * 100} 0 100 {800 + i * 100} 0 0 0 0 0 0\n")
        sampler.record()
    assert len(sampler.cpu_history()) == 3
    assert sampler.latest().cpu_percent == 50.0


def test_roadmap_counts_match_the_registry() -> None:
    import re
    from pathlib import Path

    roadmap = Path(__file__).resolve().parents[2] / "docs" / "roadmap.md"
    m = re.search(r"\*\*(\d+) × M3, (\d+) × M2, (\d+) × M1, none at M4\*\*", roadmap.read_text())
    assert m, "the roadmap must state the registry counts"
    summary = CapabilityRegistry.load().summary()
    assert (int(m[1]), int(m[2]), int(m[3])) == (summary["M3"], summary["M2"], summary["M1"])


def test_a_cad_worker_waits_ready_only_where_there_is_room(tmp_path: Path) -> None:
    from vector.kernel.hardware import roomy

    (tmp_path / "meminfo").write_text("MemTotal:        8021504 kB\n")
    assert roomy(tmp_path, 4) and not roomy(tmp_path, 1)
    (tmp_path / "meminfo").write_text("MemTotal:        3906250 kB\n")
    assert not roomy(tmp_path, 4)
    assert not roomy(tmp_path / "nothing", 4)
