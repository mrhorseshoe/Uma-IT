"""What the router actually does with a frame.

Drives `script_dialog` with a fake controller and a scripted title, and asserts
on the clicks it records. No emulator, no screenshots - the title read is the
only input that matters, so it is supplied directly.

The cases here are the ones where being wrong is expensive: the TP decision
that ends the loop, the screens the parent deliberately does not click, and the
career-start dialogs whose handlers are not written yet and must therefore stay
still.
"""
import os, sys
os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())

import numpy as np

import uma_it.dialogs as dialogs
from uma_it.asset.point import (ESCAPE, RESTORE_NO, TO_RECOVER_TP, SPARKS_CLOSE,
                                CULTIVATE_FINISH_RETURN_CONFIRM,
                                TO_CULTIVATE_PREPARE_NEXT,
                                EXIT_WITHOUT_LEARNING_SKILLS_OK)
from uma_it.context import CareerContext
from uma_it.task import build_task, EndTaskReason
from bot.base.task import TaskExecuteMode, TaskStatus

dialogs.time.sleep = lambda *_: None   # the router sleeps 1s after each click

failures = []


def check(label, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'}  {label}{'' if cond else '   ' + detail}")
    if not cond:
        failures.append(label)


class FakeCtrl:
    def __init__(self):
        self.clicks = []

    def get_screen(self, to_gray=False):
        return np.zeros((1280, 720, 3), np.uint8)

    def click_by_point(self, point):
        self.clicks.append(getattr(point, 'desc', point))

    def click(self, x, y, name):
        self.clicks.append((x, y, name))


class FakeCtx:
    def __init__(self, **settings):
        self.ctrl = FakeCtrl()
        self.career = CareerContext()
        self.current_screen = np.zeros((1280, 720, 3), np.uint8)
        self.task = build_task(TaskExecuteMode.TASK_EXECUTE_MODE_LOOP, 1,
                               "check", None, settings)
        self.ended = []
        self.task.end_task = lambda status, reason: self.ended.append((status, reason))


def route(title, body='', **settings):
    """Run one frame through the router with the title read already decided.

    `body` matters only for 'Confirm', the one title the game reuses across
    unrelated prompts.
    """
    ctx = FakeCtx(**settings)
    dialogs.read_title = lambda _ctx: title
    dialogs.read_body = lambda _ctx, _pos: body
    ctx.career.dialog_header_pos = ((8, 391), (136, 440))
    dialogs.script_dialog(ctx)
    return ctx


NAME = lambda p: getattr(p, 'desc', p)

print("screens the parent cleared blindly, now named")
for title in ('Perks', 'Borrow Card', 'Follow Trainer', 'Notices', 'New Scenario'):
    ctx = route(title)
    check(f"{title!r} makes exactly the fallback's click",
          ctx.ctrl.clicks == [NAME(ESCAPE)], str(ctx.ctrl.clicks))

# The shop offer that stopped a team trials session on 20 Sep: nothing matched
# it, the session clicked nothing, and the screen sat still until the watchdog
# restarted the game. The user's rule is Cancel, always - so what is pinned
# here is that it never confirms, on any of the shapes the dialog can take.
print("\nthe Daily Sale offer is always declined")
green = dialogs.find_green_button
try:
    dialogs.find_green_button = lambda *_a: (498, 906)
    ctx = route('Daily Sale')
    check("Cancel is the mirror of the green button",
          ctx.ctrl.clicks == [(222, 906, "Daily Sale - Cancel")], str(ctx.ctrl.clicks))

    # A single centred button is its own mirror, so mirroring it would click
    # the purchase it is meant to decline. Clear the popup instead.
    dialogs.find_green_button = lambda *_a: (362, 906)
    ctx = route('Daily Sale')
    check("a lone centred button is never mirrored into itself",
          ctx.ctrl.clicks == [NAME(ESCAPE)], str(ctx.ctrl.clicks))

    dialogs.find_green_button = lambda *_a: None
    ctx = route('Daily Sale')
    check("  and a popup with no green button is cleared, not left up",
          ctx.ctrl.clicks == [NAME(ESCAPE)], str(ctx.ctrl.clicks))

    dialogs.find_green_button = lambda *_a: (_ for _ in ()).throw(RuntimeError("boom"))
    ctx = route('Daily Sale')
    check("  and a failed search does not leave the bot sitting on it",
          ctx.ctrl.clicks == [NAME(ESCAPE)], str(ctx.ctrl.clicks))
    # The Daily Carat Pack is the same two-button shape, and its green button
    # spends real money. Verified against the frame captured on 24 Sep: the
    # router reads the title, finds Purchase Carats at (518, 832) and presses
    # (202, 832), where the text reads 'Cancel'.
    dialogs.find_green_button = lambda *_a: (518, 832)
    ctx = route('Daily Carat Pack')
    check("'Daily Carat Pack' presses Cancel, the mirror of Purchase Carats",
          ctx.ctrl.clicks == [(202, 832, "Daily Carat Pack - Cancel")], str(ctx.ctrl.clicks))

    # Mirroring is only safe while the green button is on the right. If a
    # layout ever put it on the left, its mirror would be the purchase itself -
    # so that case is cleared instead, never mirrored.
    dialogs.find_green_button = lambda *_a: (202, 832)
    for title in ('Daily Carat Pack', 'Daily Sale'):
        ctx = route(title)
        check(f"  a green button on the left is never mirrored ({title})",
              ctx.ctrl.clicks == [NAME(ESCAPE)], str(ctx.ctrl.clicks))
finally:
    # Restoring matters: a leaked patch here silently rewrote later checks
    # twice while this suite was being written.
    dialogs.find_green_button = green

# 441 bounces in 2h41m on 23 Sep, and 322 game restarts by the click guard,
# because the blind fallback's corner point at (5, 715) is *inside* this
# dialog. The frame the router kept shows one button: Close, OCR'd at
# (218-500, 1145-1220). Naming the screen is the fix; removing the fallback
# click is not - that was tried upstream and hung the bot.
print("\nthe legacy Sparks list, which has to be closed by its own button")
ctx = route('Sparks')
check("'Sparks' clicks Close, not the corner",
      ctx.ctrl.clicks == [NAME(SPARKS_CLOSE)], str(ctx.ctrl.clicks))
check("  and that is not the fallback click", NAME(SPARKS_CLOSE) != NAME(ESCAPE))

# 7 Oct, 04:16: the game wanted a new version. The router did not know the
# title, cleared it ~1,000 times and reopened the game for 45 minutes.
print("\nthe game demanding an update")
ctx = route('Application Updated')
check("'Application Updated' clicks nothing - its only button leaves for the store",
      ctx.ctrl.clicks == [], str(ctx.ctrl.clicks))
check("  and ends the run as an update stop",
      [r for _, r in ctx.ended] == [EndTaskReason.APP_UPDATE_REQUIRED], str(ctx.ended))

# And without the router: whatever screen a frame was matched as, the dialog's
# title is checked first. Against the real 7 Oct pixels.
print("\nthe update dialog is caught on every frame, against real pixels")
import cv2 as _cv2
_band = _cv2.imread('resource/uma_it/fixture/app_updated_band.png')
check("the update fixture loads", _band is not None)
if _band is not None:
    _frame = np.zeros((1280, 720, 3), np.uint8)
    _frame[380:450, :] = _band
    ctx = route('Daily Sale')           # any context with a task that records ends
    ctx.ctrl.clicks.clear(); ctx.ended.clear()
    ctx.current_screen = _frame
    check("the dialog stops the loop", dialogs.stop_if_update_required(ctx) is True)
    check("  as an update stop, clicking nothing",
          [r for _, r in ctx.ended] == [EndTaskReason.APP_UPDATE_REQUIRED]
          and ctx.ctrl.clicks == [], str((ctx.ended, ctx.ctrl.clicks)))
    ctx.ended.clear()
    ctx.current_screen = np.zeros((1280, 720, 3), np.uint8)
    check("  and a frame without it goes on as normal",
          dialogs.stop_if_update_required(ctx) is False and ctx.ended == [],
          str(ctx.ended))

# 15 Oct: a trainer event asks "Return to the event home screen?" after
# Career Complete. Its green button leaves for the event.
print("\nthe event's return prompt")
ctx = route('Event Home')
check("'Event Home' is declined with the corner click",
      ctx.ctrl.clicks == [NAME(ESCAPE)], str(ctx.ctrl.clicks))

print("\nending a career")
ctx = route('Career Complete')
check("'Career Complete' cancels the return prompt",
      ctx.ctrl.clicks == [NAME(CULTIVATE_FINISH_RETURN_CONFIRM)], str(ctx.ctrl.clicks))

print("\nthe TP decision, which now holds the loop instead of stopping it")
import time as _time
ctx = route('Confirm', body='You need 2 more TP to start a Career Scenario.',
            allow_recover_tp=0)
# The prompt is modal, so declining is not optional: a run that ends with it
# still up leaves the game behind a popup nothing else can get past.
check("declines when allow_recover_tp is 0",
      ctx.ctrl.clicks == [NAME(RESTORE_NO)], str(ctx.ctrl.clicks))
check("  and ends the run", [s for s, _ in ctx.ended] == [TaskStatus.TASK_STATUS_FAILED],
      str(ctx.ended))
# As TP_NOT_ENOUGH this counted as a failure, and three in a row stop the loop:
# on 19 Sep that ended a session while the game was asking for one more TP.
check("  as a TP wait, not a failure",
      [r for _, r in ctx.ended] == [EndTaskReason.TP_WAIT], str(ctx.ended))
waited = ctx.task.detail.resume_after - int(_time.time())
check("  and holds the next run for the shortfall (2 TP -> ~21 min)",
      1200 <= waited <= 1320, str(waited))

ctx = route('Confirm', allow_recover_tp=2)
check("accepts when the task authorises spending",
      ctx.ctrl.clicks == [NAME(TO_RECOVER_TP)], str(ctx.ctrl.clicks))
check("  and does not end the career", ctx.ended == [], str(ctx.ended))

# 'Confirm' is also the skill screen's exit prompt, raised by the Back click
# `skills._leave` makes itself. Reading that as a TP offer ended every career of
# the 11 Sep run the moment its skills were bought - three loops in three
# minutes, each re-entering the skill screen the last had never left. The title
# was matched correctly; a title is simply not enough to tell them apart.
print("\n'Confirm' is two prompts, told apart by body text")
ctx = route('Confirm', body='Exit without learning skills?', allow_recover_tp=0)
check("the skill exit prompt is confirmed",
      ctx.ctrl.clicks == [NAME(EXIT_WITHOUT_LEARNING_SKILLS_OK)], str(ctx.ctrl.clicks))
check("  and the career is not failed over it", ctx.ended == [], str(ctx.ended))

ctx = route('Confirm', body='Exit without learning skills?', allow_recover_tp=2)
check("  nor is it mistaken for TP with spending on",
      ctx.ctrl.clicks == [NAME(EXIT_WITHOUT_LEARNING_SKILLS_OK)], str(ctx.ctrl.clicks))

ctx = route('Confirm', body='Restore TP?', allow_recover_tp=0)
check("a 'Confirm' that is not about skills still ends the loop",
      [s for s, _ in ctx.ended] == [TaskStatus.TASK_STATUS_FAILED], str(ctx.ended))

print("\nand the screen behind the prompt is driven, not left sitting")
# This is where the parent stops: its handler for the Recover TP screen is
# commented out, so its logs carry 332 'Recover TP' frames with nothing acting
# on them. Here both the prompt and the screen go to the same stepper.
ctx = route('Recover TP', allow_recover_tp=2)
check("'Recover TP' with spending on takes a step",
      ctx.ctrl.clicks == [NAME(TO_RECOVER_TP)], str(ctx.ctrl.clicks))
ctx = route('Recover TP', allow_recover_tp=0)
check("  and clicks nothing with spending off", ctx.ctrl.clicks == [],
      str(ctx.ctrl.clicks))

print("\na screen the parent knows and deliberately does not click")
ctx = route('Items Selected')
check("'Items Selected' clicks nothing", ctx.ctrl.clicks == [], str(ctx.ctrl.clicks))

print("\nthe parents picker")
ctx = route('Auto Select', use_last_parents=True)
check("'Auto Select' keeps the last parents when asked",
      ctx.ctrl.clicks == [NAME(TO_CULTIVATE_PREPARE_NEXT)], str(ctx.ctrl.clicks))
ctx = route('Auto Select', use_last_parents=False)
check("  and lets the game choose otherwise",
      ctx.ctrl.clicks == [(214, 832, "Auto Select")], str(ctx.ctrl.clicks))

print("\nthe event start dialog is always backed out of")
# The only one of the career-start group that acts here rather than in
# start.py. Confirming it would begin an event career with no way out.
ctx = route('Start Event')
check("'Start Event' clears the dialog", ctx.ctrl.clicks == [NAME(ESCAPE)],
      str(ctx.ctrl.clicks))

print("\nthe career-start titles reach start.py")
# What those handlers then do is check_start.py's business; this pins only that
# the router hands them over rather than clearing them like a stray dialog.
import uma_it.start as start_mod

reached = []
for title in ('Final Confirmation', 'Independent Training', 'Choose Career Mode'):
    original = dialogs.DIALOGS[title]
    dialogs.DIALOGS[title] = lambda _ctx, _t=title: reached.append(_t)
    route(title)
    dialogs.DIALOGS[title] = original
check("all three dispatch into start.py",
      reached == ['Final Confirmation', 'Independent Training', 'Choose Career Mode'],
      str(reached))

# The pending-run handler needs the dialog header's position to bound its
# colour search. read_title stashes it; a wrong shape here would send the
# search at the whole screen, where Delete Data lives.
seen = []
original = dialogs.DIALOGS['Independent Training']
start_mod.script_independent_training_pending = lambda _ctx, pos: seen.append(pos)
ctx = FakeCtx()
ctx.career.dialog_header_pos = ((8, 391), (136, 440))
dialogs.read_title = lambda _ctx: 'Independent Training'
dialogs.DIALOGS['Independent Training'](ctx)
check("the pending-run handler is given the header position",
      seen == [((8, 391), (136, 440))], str(seen))

print("\nthe agenda titles reach the picker")
# What the picker then does is check_agenda.py's business. This pins only that
# the router hands these three to it, rather than clearing them like a stray
# dialog - which would abandon the flow mid-way and start the run on whatever
# schedule the game happened to have.
import uma_it.agenda as agenda_mod

reached = []
for title, fn in (('Agenda', 'script_agenda'),
                  ('My Agendas', 'script_my_agendas'),
                  ('Overwrite', 'script_agenda_overwrite')):
    original = dialogs.DIALOGS[title]
    dialogs.DIALOGS[title] = lambda _ctx, _t=title: reached.append(_t)
    route(title)
    dialogs.DIALOGS[title] = original
    check(f"{title!r} is routed to agenda.py",
          getattr(original, '__module__', '') == agenda_mod.__name__,
          getattr(original, '__module__', '?'))
check("  and all three were dispatched",
      reached == ['Agenda', 'My Agendas', 'Overwrite'], str(reached))

# A screen the blind click cannot advance is a trap: the clicks trip the
# repetitive-click guard, the guard restarts the game, and the game comes back
# to the same screen. On 19 Sep a team trials session left the bot on one and
# it clicked for five hours, freed only by a daily-reset dialog it knew.
print("\nthe blind fallback has a way out of a screen it cannot advance")
from uma_it.asset.point import HOME_TAB
ctx = route('nothing-matches-this-title')
ctx.ctrl.clicks.clear()
ctx.career.unknown_frames = dialogs.UNKNOWN_FRAMES_BEFORE_HOME - 1
dialogs.script_not_found_ui(ctx)
check("a minute of unrecognised frames presses Home",
      ctx.ctrl.clicks == [NAME(HOME_TAB)], str(ctx.ctrl.clicks))
ctx.ctrl.clicks.clear()
dialogs.script_not_found_ui(ctx)
check("  and not on every frame after that",
      NAME(HOME_TAB) not in ctx.ctrl.clicks, str(ctx.ctrl.clicks))

print("\nan unknown title")
ctx = route('Qwerty Nonsense Title')
check("still gets the load-bearing fallback click",
      ctx.ctrl.clicks == [NAME(ESCAPE)], str(ctx.ctrl.clicks))

print("\nthe repeat counter, which tells a stuck dialog from stacked prompts")
ctx = FakeCtx()
dialogs.read_title = lambda _ctx: 'Perks'
for _ in range(3):
    dialogs.script_dialog(ctx)
check("counts consecutive frames of the same dialog", ctx.career.dialog_repeat == 3,
      str(ctx.career.dialog_repeat))
dialogs.read_title = lambda _ctx: 'Notices'
dialogs.script_dialog(ctx)
check("  and resets when a different dialog appears", ctx.career.dialog_repeat == 1,
      str(ctx.career.dialog_repeat))

# 24 Sep: 24 click-guard restarts across 11 turnovers, and no way to see why -
# the fallback's clicks log at debug level and leave no picture. So a streak
# of unrecognised frames that reaches five gets one photograph, before the
# guard's eleven takes the screen away.
print("\nthe blind fallback photographs a screen that is sticking")
kept = []
real_capture = dialogs._capture_unrecognised_frame
dialogs._capture_unrecognised_frame = lambda _ctx, streak: kept.append(streak)
try:
    ctx = FakeCtx()
    for _ in range(12):
        dialogs.script_not_found_ui(ctx)
    check("one frame is kept, at the fifth in a row",
          kept == [dialogs.UNKNOWN_CAPTURE_AFTER], str(kept))
    kept.clear()
    ctx.career.unknown_frames = 0          # a recognised screen resets the streak
    for _ in range(3):
        dialogs.script_not_found_ui(ctx)
    check("  and a short streak keeps nothing", kept == [], str(kept))
finally:
    dialogs._capture_unrecognised_frame = real_capture

# Per process, because the process restarts after every career: a handful of
# examples a run, not a film of every stuck second.
written = []
real_imwrite, real_count = dialogs.cv2.imwrite, dialogs._unknown_captures
dialogs.cv2.imwrite = lambda path, _img: written.append(path) or True
try:
    dialogs._unknown_captures = 0
    ctx = FakeCtx()
    for _ in range(dialogs.MAX_UNKNOWN_CAPTURES + 3):
        dialogs._capture_unrecognised_frame(ctx, 5)
    check("  at most a few per run", len(written) == dialogs.MAX_UNKNOWN_CAPTURES,
          str(len(written)))
    check("  written beside the other debug captures",
          all(p.startswith('screenshot/unknown/') for p in written), str(written[:1]))
finally:
    dialogs.cv2.imwrite, dialogs._unknown_captures = real_imwrite, real_count

print("\nthe blind fallback for a frame matching no screen")
ctx = FakeCtx()
dialogs.script_not_found_ui(ctx)
check("clicks the corner under a fixed name",
      ctx.ctrl.clicks == [(719, 1, "Default fallback click")], str(ctx.ctrl.clicks))

print(f"\n{len(failures)} failed")
sys.exit(1 if failures else 0)
