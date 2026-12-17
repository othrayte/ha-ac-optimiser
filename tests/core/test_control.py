"""The controller's safety rules: what it sends, what it refuses to send, and when it backs off."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.ac_optimiser.core.control import Controller, ControlSettings, HeadNow, Want

T0 = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
S = ControlSettings()
MODES = ("cool", "heat", "dry", "fan_only", "heat_cool", "off")


def head(mode: str | None, sp: float | None = 21, **kw) -> HeadNow:
    return HeadNow(mode, sp, modes=MODES, **kw)


def on() -> Controller:
    c = Controller()
    c.set_enabled(True, T0)
    return c


def test_off_sends_nothing() -> None:
    c = Controller()
    assert c.plan(T0, {"lr": Want("cool", 22, True)}, {"lr": head("heat_cool")}, S) == []
    assert c.status(T0) == "off"


def test_sends_mode_and_setpoint_only_where_they_differ() -> None:
    c = on()
    wants = {"lr": Want("cool", 22, True), "bed": Want("cool", 23, True), "spare": Want("off", None, True)}
    heads = {"lr": head("heat_cool", 22), "bed": head("cool", 24), "spare": head("off")}
    cmds = {x.zone_id: (x.mode, x.setpoint) for x in c.plan(T0, wants, heads, S)}
    # A mode change always carries the setpoint (some heads keep a per-mode setpoint).
    assert cmds == {"lr": ("cool", 22), "bed": (None, 23)}


def test_dry_sends_mode_only() -> None:
    c = on()
    [cmd] = c.plan(T0, {"lr": Want("dry", 22, True)}, {"lr": head("cool")}, S)
    assert (cmd.mode, cmd.setpoint) == ("dry", None)


def test_leaves_head_alone_without_room_temperature_or_when_unavailable() -> None:
    c = on()
    wants = {"lr": Want("off", None, False), "bed": Want("cool", 22, True), "x": Want("cool", 22, True)}
    heads = {"lr": head("cool"), "bed": head("unavailable"), "x": head("cool", available=False)}
    assert c.plan(T0, wants, heads, S) == []
    assert "no room temperature" in c.notes["lr"]
    assert "unavailable" in c.notes["bed"] and "unavailable" in c.notes["x"]


def test_unsupported_mode_is_skipped() -> None:
    c = on()
    h = HeadNow("cool", 22, modes=("cool", "off"))
    assert c.plan(T0, {"lr": Want("heat", 22, True)}, {"lr": h}, S) == []
    assert "doesn't support heat" in c.notes["lr"]


def test_does_not_resend_while_waiting_for_the_head_to_confirm() -> None:
    c = on()
    want = {"lr": Want("cool", 22, True)}
    [cmd] = c.plan(T0, want, {"lr": head("heat_cool")}, S)
    c.sent(T0, cmd, want["lr"])
    # Five minutes later the cloud hasn't reported the change yet: no resend, no false "manual change".
    assert c.plan(T0 + timedelta(minutes=5), want, {"lr": head("heat_cool")}, S) == []
    assert c.status(T0 + timedelta(minutes=5)) == "active"
    assert "waiting" in c.notes["lr"]


def test_manual_change_pauses_everything_then_resumes() -> None:
    c = on()
    wants = {"lr": Want("cool", 22, True), "bed": Want("cool", 23, True)}
    heads = {"lr": head("cool", 22), "bed": head("cool", 23)}
    assert c.plan(T0, wants, heads, S) == []  # already right: remembered, nothing sent

    t = T0 + timedelta(minutes=20)
    heads["lr"] = head("cool", 25)  # someone turned the living room up
    assert c.plan(t, wants, heads, S) == []
    assert c.status(t) == "paused" and "setpoint changed to 25" in c.pause_reason
    # The whole system pauses, not just the head that was touched.
    heads["bed"] = head("cool", 26)
    assert c.plan(t + timedelta(hours=1), wants, heads, S) == []

    # After the pause it takes over again.
    cmds = c.plan(t + S.manual_pause + timedelta(minutes=1), wants, heads, S)
    assert {x.zone_id: x.setpoint for x in cmds} == {"lr": 22, "bed": 23}


def test_resume_ends_a_pause() -> None:
    c = on()
    want = {"lr": Want("cool", 22, True)}
    c.plan(T0, want, {"lr": head("cool", 22)}, S)
    c.plan(T0 + timedelta(minutes=20), want, {"lr": head("heat", 22)}, S)
    assert c.status(T0 + timedelta(minutes=20)) == "paused"
    c.resume(T0 + timedelta(minutes=21))
    [cmd] = c.plan(T0 + timedelta(minutes=21), want, {"lr": head("heat", 22)}, S)
    assert cmd.mode == "cool"


def test_mode_change_while_off_is_not_a_manual_change() -> None:
    """What happens while control is off (e.g. the old automations) must not pause it once turned on."""
    c = Controller()
    c.plan(T0, {"lr": Want("cool", 22, True)}, {"lr": head("heat")}, S)
    c.set_enabled(True, T0 + timedelta(hours=1))
    [cmd] = c.plan(T0 + timedelta(hours=1), {"lr": Want("cool", 22, True)}, {"lr": head("heat")}, S)
    assert cmd.mode == "cool"


def test_rate_limit_and_failed_commands() -> None:
    c = on()
    t = T0
    flip = ["cool", "heat"]
    for i in range(S.max_per_hour):
        want = {"lr": Want(flip[i % 2], 22, True)}
        [cmd] = c.plan(t, want, {"lr": head(flip[(i + 1) % 2], 22)}, S)
        c.failed(t, cmd, "cloud timeout") if i == 0 else c.sent(t, cmd, want["lr"])
        c.expected.clear()  # isolate the rate limit from manual-change detection
        t += timedelta(minutes=5)
    assert c.plan(t, {"lr": Want("cool", 22, True)}, {"lr": head("heat", 22)}, S) == []
    assert "rate limited" in c.notes["lr"]
    assert any(e["event"].startswith("failed") for e in c.log)
    # An hour later it's allowed again.
    assert c.plan(T0 + timedelta(hours=1, minutes=1), {"lr": Want("cool", 22, True)}, {"lr": head("heat", 22)}, S)


def test_round_trip() -> None:
    c = on()
    want = {"lr": Want("cool", 22, True)}
    c.plan(T0, want, {"lr": head("cool", 22)}, S)
    c.plan(T0 + timedelta(minutes=20), want, {"lr": head("heat", 22)}, S)
    back = Controller.from_dict(c.as_dict())
    assert back.enabled and back.status(T0 + timedelta(minutes=30)) == "paused"
    assert back.paused_until == c.paused_until and back.pause_reason == c.pause_reason
    assert Controller.from_dict(None).enabled is False
    assert Controller.from_dict({"enabled": True, "paused_until": "garbage"}).enabled is True


def test_setpoints_are_clean_numbers() -> None:
    from custom_components.ac_optimiser.core.decision import _round_setpoint

    assert _round_setpoint(20.43, None, 0.1, 7, 35, 0.3) == 20.4
    assert repr(_round_setpoint(20.43, None, 0.1, 7, 35, 0.3)) == "20.4"
    assert _round_setpoint(20.6, None, 1, 18, 30, 0.3) == 21


def test_head_rounding_its_setpoint_is_not_a_manual_change() -> None:
    """Sensibo snaps a request to the new mode's valid list (e.g. 16 -> 18 in cool); that's not someone at the remote."""
    c = on()
    want = {"lr": Want("cool", 16, True)}
    [cmd] = c.plan(T0, want, {"lr": head("heat", 21)}, S)
    c.sent(T0, cmd, want["lr"])
    t = T0 + timedelta(minutes=12)
    assert c.plan(t, want, {"lr": head("cool", 18)}, S) == []  # adopted, and not resent
    assert c.status(t) == "active"
    assert c.plan(t + timedelta(minutes=5), want, {"lr": head("cool", 18)}, S) == []
    # A real change afterwards still counts.
    t2 = t + timedelta(minutes=10)
    assert c.plan(t2, want, {"lr": head("cool", 24)}, S) == []
    assert c.status(t2) == "paused"
    # A different request is sent as normal.
    c.resume(t2)
    [cmd] = c.plan(t2, {"lr": Want("cool", 22, True)}, {"lr": head("cool", 18)}, S)
    assert cmd.setpoint == 22


def test_a_request_the_head_dropped_is_sent_once_more() -> None:
    """The head still shows the setpoint it had before (Sensibo put it back after a mode change)."""
    c = on()
    want = {"lr": Want("heat", 25, True)}
    [cmd] = c.plan(T0, want, {"lr": head("off", 18)}, S)
    c.sent(T0, cmd, want["lr"], 18)
    t = T0 + timedelta(minutes=12)
    [again] = c.plan(t, want, {"lr": head("heat", 18)}, S)
    assert (again.mode, again.setpoint) == (None, 25)
    assert c.status(t) == "active"
    c.sent(t, again, want["lr"], 18)
    t2 = t + timedelta(minutes=12)
    assert c.plan(t2, want, {"lr": head("heat", 18)}, S) == []  # only once: then it is the head's value
    assert c.status(t2) == "active"


def test_turning_off_is_never_rate_limited() -> None:
    c = on()
    c.sent_at["lr"] = [T0 - timedelta(minutes=i) for i in range(S.max_per_hour)]
    [cmd] = c.plan(T0, {"lr": Want("off", None, True)}, {"lr": head("cool", 22)}, S)
    assert cmd.mode == "off"
    assert c.plan(T0, {"lr": Want("heat", 22, True)}, {"lr": head("cool", 22)}, S) == []
