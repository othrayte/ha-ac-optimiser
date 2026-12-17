"""Turns the engine's plan into commands for the heads, safely.

The engine decides *what* each head should be doing; this decides *whether to send
anything*, and protects against the things that go wrong with real hardware:

- Only differences are sent, and never more than `max_per_hour` commands per head.
- A head whose room has no temperature, or that is unavailable, is left alone (the
  plan says "off" for those zones, but switching a head off because a sensor dropped
  out would be worse than doing nothing).
- If someone changes a head by hand, control pauses for the whole system (the heads
  share one outdoor unit) for `manual_pause`, then resumes.
- Turning control off sends nothing; the heads stay as they are.

Manual changes are detected by comparing a head with what we last asked of it, once
the command has had time to land (cloud-controlled heads report back slowly). The
setpoint the head settles on is taken as the reference, because heads snap a request
to their own valid list for the new mode (Sensibo rounds up to the next allowed
value); only changes after that count as manual. Turning a head off is never blocked
by the hourly cap.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

SETPOINT_MODES = ("heat", "cool")  # modes where we also send a temperature (not dry: many heads ignore it)
IGNORED_STATES = (None, "unavailable", "unknown")


@dataclass(slots=True)
class HeadNow:
    mode: str | None
    setpoint: float | None
    available: bool = True
    modes: tuple[str, ...] = ()
    step: float = 1.0


@dataclass(slots=True)
class Want:
    """What the plan asks of one head this cycle (from the engine's ZonePlan)."""

    mode: str
    setpoint: float | None
    has_room_temp: bool


@dataclass(slots=True)
class Command:
    zone_id: str
    mode: str | None  # None = leave the mode alone
    setpoint: float | None  # None = leave the setpoint alone

    def as_dict(self) -> dict[str, Any]:
        return {"zone": self.zone_id, "mode": self.mode, "setpoint": self.setpoint}


@dataclass
class ControlSettings:
    manual_pause: timedelta = timedelta(hours=2)
    settle: timedelta = timedelta(minutes=10)
    max_per_hour: int = 6


@dataclass
class Expectation:
    mode: str
    setpoint: float | None  # what we expect the head to report (adopted from the head once it settles)
    since: datetime
    sent_setpoint: float | None = None  # what we asked for
    confirmed: bool = False
    before: float | None = None  # the head's setpoint when we asked
    retried: bool = False  # asked again because the first request didn't land


@dataclass
class Controller:
    enabled: bool = False
    paused_until: datetime | None = None
    pause_reason: str | None = None
    expected: dict[str, Expectation] = field(default_factory=dict)
    sent_at: dict[str, list[datetime]] = field(default_factory=dict)
    log: list[dict[str, Any]] = field(default_factory=list)  # recent commands and outcomes, newest last
    notes: dict[str, str] = field(default_factory=dict)  # per zone: why nothing was sent, this cycle

    # -- state ------------------------------------------------------------------
    def set_enabled(self, on: bool, now: datetime) -> None:
        self.enabled = on
        self.expected.clear()  # start fresh: don't treat what happened while off as a manual change
        self.paused_until = None
        self.pause_reason = None
        self.notes.clear()
        self._log(now, "control on" if on else "control off")

    def resume(self, now: datetime) -> None:
        self.paused_until = None
        self.pause_reason = None
        self.expected.clear()
        self._log(now, "resumed")

    def status(self, now: datetime) -> str:
        if not self.enabled:
            return "off"
        if self.paused_until and now < self.paused_until:
            return "paused"
        return "active"

    # -- the cycle --------------------------------------------------------------------
    def plan(self, now: datetime, wants: dict[str, Want], heads: dict[str, HeadNow], s: ControlSettings) -> list[Command]:
        self.notes = {}
        if not self.enabled:
            return []
        if self.paused_until and now >= self.paused_until:
            self.resume(now)

        manual = self._detect_manual(now, heads, s)
        if manual:
            self.paused_until = now + s.manual_pause
            self.pause_reason = manual
            self.expected.clear()
            self._log(now, f"paused: {manual}")
        if self.status(now) == "paused":
            return []

        commands = []
        for zone_id, want in wants.items():
            head = heads.get(zone_id)
            note = self._skip_reason(want, head)
            if note:
                self.notes[zone_id] = note
                continue
            assert head is not None
            send_mode = want.mode if head.mode != want.mode else None
            send_sp = None
            if (
                want.mode in SETPOINT_MODES
                and want.setpoint is not None
                and (head.setpoint is None or send_mode is not None or abs(head.setpoint - want.setpoint) >= head.step / 2)
            ):
                send_sp = want.setpoint
            exp = self.expected.get(zone_id)
            want_sp = want.setpoint if want.mode in SETPOINT_MODES else None
            if (
                send_mode is None
                and send_sp is not None
                and exp is not None
                and exp.confirmed
                and exp.mode == want.mode
                and exp.sent_setpoint == want_sp
                and exp.setpoint is not None
                and head.setpoint is not None
                and abs(head.setpoint - exp.setpoint) < head.step / 2
            ):
                send_sp = None  # the head already turned this exact request into its own value; asking again changes nothing
            pending = exp and now - exp.since < s.settle and exp.mode == want.mode and exp.sent_setpoint == want_sp
            if (send_mode or send_sp is not None) and pending:
                self.notes[zone_id] = "waiting for the head to confirm the last command"
                continue
            if send_mode is None and send_sp is None:
                # Already right (maybe it was before we started): remember it so later changes are noticed.
                if zone_id not in self.expected:
                    self.expected[zone_id] = Expectation(want.mode, want_sp, now - s.settle, want_sp, confirmed=True)
                continue
            recent = [t for t in self.sent_at.get(zone_id, []) if now - t < timedelta(hours=1)]
            self.sent_at[zone_id] = recent
            if len(recent) >= s.max_per_hour and want.mode != "off":  # never block stopping a head
                self.notes[zone_id] = f"rate limited: {len(recent)} commands in the last hour"
                continue
            commands.append(Command(zone_id, send_mode, send_sp))
        return commands

    def sent(self, now: datetime, cmd: Command, want: Want, before: float | None = None) -> None:
        """``before``: the head's setpoint when the command was sent."""
        self.sent_at.setdefault(cmd.zone_id, []).append(now)
        want_sp = want.setpoint if want.mode in SETPOINT_MODES else None
        last = self.expected.get(cmd.zone_id)
        again = last is not None and not last.confirmed and last.mode == want.mode and last.sent_setpoint == want_sp
        self.expected[cmd.zone_id] = Expectation(want.mode, want_sp, now, want_sp, before=before, retried=again)
        self._log(now, "sent", cmd)

    def failed(self, now: datetime, cmd: Command, error: str) -> None:
        # Counts toward the rate limit (so a failing head isn't hammered) but sets no expectation.
        self.sent_at.setdefault(cmd.zone_id, []).append(now)
        self.expected.pop(cmd.zone_id, None)
        self._log(now, f"failed: {error}", cmd)

    # -- helpers ----------------------------------------------------------------------
    @staticmethod
    def _skip_reason(want: Want, head: HeadNow | None) -> str | None:
        if head is None or not head.available or head.mode in IGNORED_STATES:
            return "head unavailable: leaving it as is"
        if not want.has_room_temp:
            return "no room temperature: leaving the head as is"
        if head.modes and want.mode not in head.modes:
            return f"head doesn't support {want.mode}"
        return None

    def _detect_manual(self, now: datetime, heads: dict[str, HeadNow], s: ControlSettings) -> str | None:
        for zone_id, exp in self.expected.items():
            head = heads.get(zone_id)
            if head is None or not head.available or head.mode in IGNORED_STATES:
                continue
            if now - exp.since < s.settle:
                continue  # our command may not have landed yet
            if head.mode != exp.mode:
                return f"{zone_id} changed to {head.mode} by hand (expected {exp.mode})"
            if not exp.confirmed:
                if (
                    not exp.retried
                    and exp.sent_setpoint is not None
                    and exp.before is not None
                    and head.setpoint is not None
                    and abs(head.setpoint - exp.before) < head.step / 2
                    and abs(head.setpoint - exp.sent_setpoint) >= head.step / 2
                ):
                    # Still the setpoint it had before we asked: the request was lost (Sensibo can
                    # put the old one back after a mode change), so it is asked again once.
                    self._log(now, f"{zone_id} kept {head.setpoint:g}°: asking again")
                    continue
                # First settled report after our command: take the head's setpoint as the reference.
                if exp.setpoint is not None and head.setpoint is not None:
                    exp.setpoint = head.setpoint
                exp.confirmed = True
                continue
            if exp.setpoint is not None and head.setpoint is not None and abs(head.setpoint - exp.setpoint) >= head.step / 2:
                return f"{zone_id} setpoint changed to {head.setpoint:g}° by hand (expected {exp.setpoint:g}°)"
        return None

    def _log(self, now: datetime, what: str, cmd: Command | None = None) -> None:
        entry: dict[str, Any] = {"time": now.isoformat(), "event": what}
        if cmd:
            entry.update(cmd.as_dict())
        self.log = [*self.log[-19:], entry]

    # -- persistence --------------------------------------------------------------------
    def as_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "paused_until": self.paused_until.isoformat() if self.paused_until else None,
            "pause_reason": self.pause_reason,
            "expected": {
                z: {
                    "mode": e.mode, "setpoint": e.setpoint, "since": e.since.isoformat(), "sent": e.sent_setpoint,
                    "confirmed": e.confirmed, "before": e.before, "retried": e.retried,
                }
                for z, e in self.expected.items()
            },
            "log": self.log,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Controller:
        c = cls()
        if not data:
            return c
        try:
            c.enabled = bool(data.get("enabled", False))
            if data.get("paused_until"):
                c.paused_until = datetime.fromisoformat(data["paused_until"])
            c.pause_reason = data.get("pause_reason")
            for z, e in (data.get("expected") or {}).items():
                c.expected[z] = Expectation(
                    e["mode"], e.get("setpoint"), datetime.fromisoformat(e["since"]), e.get("sent", e.get("setpoint")),
                    bool(e.get("confirmed", False)), e.get("before"), bool(e.get("retried", False)),
                )
            c.log = list(data.get("log") or [])[-20:]
        except (KeyError, TypeError, ValueError):
            return cls(enabled=bool((data or {}).get("enabled", False)))
        return c
