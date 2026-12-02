"""What a user configures, and what survives a restart.

Nineteen settings, against the parent project's fifty. The ones that are gone
configure a career this app does not play: training weights, tactics, event
choice weights, motivation and rest thresholds, pal preferences, extra race
lists, Aoharu and Fujikiseki. In Independent Training the game plays the
career, so there is nothing for them to influence.

Two rules govern every field here, and both were paid for in the parent
project.

**Read with a default, always** - `data.get(key, default)`, never `data[key]`.
Tasks saved before a field existed are restored from disk without it, and a
KeyError here is not a visible error: the loader catches it, drops the task,
and the next save writes the shortened list back. That is how a task list
becomes empty, and it has happened.

**Anything needing continuity lives here, not on the run context.** The process
soft-restarts after every career, so `loops_done` is only correct because it is
a task field - serialized with the task and reloaded at boot. The run context
is rebuilt from nothing every time.
"""
import time
from enum import Enum

from bot.base.task import Task, TaskExecuteMode, TaskStatus
from bot.base.task import EndTaskReason as BotEndTaskReason
import bot.base.log as logger

from uma_it.define import ScenarioType

log = logger.get_logger(__name__)

APP_NAME = "uma-it"

# Failed careers in a row before the loop stops itself. Three, because a single
# failure is usually a recoverable screen mishap and the run after it succeeds,
# while a real cause - no TP, a game update, a changed screen - fails every
# time and would otherwise retry until someone noticed.
MAX_CONSECUTIVE_FAILURES = 3

# Total time the loop may spend waiting for TP without a career completing.
# Waiting is the right answer to an account that is a few points short, but an
# account that is short for a whole working day is short for some other reason
# - the run was spent elsewhere, the game changed - and the loop should stop
# and say so rather than retry into the evening.
MAX_TP_WAIT_SECONDS = 8 * 3600


class TaskDetail:
    """The settings, as read off the task payload.

    Handlers read these through `ctx.task.detail`. They are deliberately not
    copied onto the run context: in the parent project every setting existed in
    both places, and adding one meant editing four files with the copy step the
    easy one to forget. Here a setting exists once.
    """
    # -- the career to start ------------------------------------------------
    scenario: ScenarioType
    follow_support_card_name: str
    use_last_parents: bool
    # No `follow_support_card_level`. It gated the borrow on a level OCR'd off
    # the card row, and that read gave 150 for a card that caps at 50 - so it
    # passed everything, and would have passed a low card misread the same way.
    # The name match selects the card; see find_support_card.

    # -- the loop -----------------------------------------------------------
    loop_count: int          # 0 = run until stopped
    loops_done: int          # durable; see the module docstring
    # Runs that ended FAILED, since the last one that did not. Durable for the
    # same reason `loops_done` is, and it exists because the two counters mean
    # different things: a career that never started is not a career the user
    # asked for. See `UmaItTask.end_task`.
    consecutive_failures: int
    # Epoch seconds before which no career may start: set when the game asks
    # for TP the task will not pay for, so the loop waits for it to regenerate
    # instead of failing. Durable - the scheduler reads it after the restart -
    # and cleared when a run starts. `tp_waited_seconds` is how long has been
    # spent waiting since the last career completed; see MAX_TP_WAIT_SECONDS.
    resume_after: int
    # When the loop first went short of TP after the last completed career,
    # and how long that has been. Elapsed, not the sum of the waits it
    # planned: a wait cut short - by a team trials session, or by a restart -
    # used to be counted in full, which had the eight-hour cap arriving two
    # hours early on 19 Sep.
    tp_wait_since: int
    tp_waited_seconds: int
    # Team trials spend RP, which nothing else here uses and which stops
    # accruing once it caps at 5. Run only inside a TP wait, so they never
    # delay a career. `tt_pending` says a session is owed and is durable: the
    # scheduler starts the task for it even though the TP wait still stands.
    team_trials_while_waiting: bool
    tt_pending: bool
    # When RP last ran out. Durable, because the loop restarts between careers
    # and RP takes 90 minutes a point: without it every career would walk to
    # the Race tab to be told there is nothing to spend.
    tt_last_empty_at: int
    # 0 never restores TP, so a career fails rather than being paid for.
    # Higher values authorise spending, carats included - which is real
    # currency, so the default stays 0.
    allow_recover_tp: int

    # -- skill buying, off by default ---------------------------------------
    skip_learn_skill: bool
    learn_skill_list: list[list[str]]
    learn_skill_blacklist: list[str]
    learn_skill_only_user_provided: bool
    # No `learn_skill_threshold`. In the parent it gates mid-career buying on
    # the per-turn skill point total, and there are no turns here: skills are
    # only ever bought at the end of a run.
    # No `manual_purchase_at_end`. It exists in the parent to pause the bot
    # while the user buys skills by hand, through a flow that blocks the bot
    # thread polling the web server, with a bare input() as its fallback.
    # Neither the flow nor the flag is ported.

    # -- spark reroll, off by default ---------------------------------------
    # Targets map a spark name to its own minimum star count. Mode 'and'
    # requires a hit in both the blue and pink groups, 'or' in either.
    spark_reroll_enabled: bool
    spark_reroll_targets: dict[str, int]
    spark_reroll_mode: str
    spark_reroll_min_stars: int
    stop_at_spark_reroll: bool
    # White sparks - skills, races, scenarios - as requirement rows. Every row
    # must be satisfied, and any one entry satisfies its row:
    #
    #   [[{'name': 'URA Finale', 'stars': 2}],
    #    [{'name': 'Corner Recovery', 'stars': 2},
    #     {'name': 'Swinging Maestro', 'stars': 1}]]
    #
    # reads "URA Finale, and either Corner Recovery or Swinging Maestro".
    #
    # Rows rather than a chain of AND/OR operators because the structure *is*
    # the precedence - there is nothing to disambiguate, and both degenerate
    # cases fall out: one entry per row is a pure AND, one row holding
    # everything is a pure OR. Measured on 140 captured rolls, a specific pair
    # of skills co-occurs in about 2-4% of them while "any of five" lands near
    # 56%, so the arrangement people need most often is the cheap one here.
    spark_skill_targets: list
    # Blue sparks kept on sight at 3*, whatever the rules above say. Blue 3* is
    # rare - 6.8% of 281 logged sets hold one at all, ~1.4% for a named stat -
    # so a roll that has one is worth keeping even when it misses everything
    # that was actually being farmed for. Checked before the rest of the rule
    # rather than folded into it: as another target it would still have to
    # survive the AND with the white requirement rows, which is the opposite
    # of an override.
    spark_keep_3star: list[str]
    # Runs whose kept sparks met every requirement, since the loop was last
    # started fresh (Run again clears it with loops_done). Durable for the same
    # reason loops_done is; counted at the spark decision, in `uma_it/spark.py`,
    # because that is where the result is known.
    spark_goal_runs: int
    # The race counts read off the start dialog of the last career the bot
    # started - {'scheduled', 'g1', 'g2', 'g3'}, or {} before the first. Shown
    # on the dashboard, because a wrong agenda costs fans silently: six careers
    # ran an 8-race agenda on 29 Oct before anyone looked at the log.
    agenda_races: dict
    # No `spark_reroll_use_carats`. In the parent that flag authorises a
    # 66-line flow that drives the in-game shop to buy TP with carats, and it
    # is not ported: carats are real currency, `allow_recover_tp` already
    # defaults to refusing to spend, and a flag whose behaviour does not exist
    # is worse than no flag. Declining the reroll keeps the original sparks,
    # which costs nothing - the career is already over by then.


class EndTaskReason(Enum):
    TP_NOT_ENOUGH = "Not enough TP to start a run"
    TP_WAIT = "Waiting for TP to regenerate"
    TEAM_TRIALS_DONE = "Team trials finished; on to the next career"
    STOP_AT_SPARK_REROLL = "Stopped at the spark reroll screen"
    NO_LEGACY_BORROWS = "A legacy slot is empty - out of daily legacy borrows"
    APP_UPDATE_REQUIRED = "The game must be updated through Google Play"


class UmaItTaskType(Enum):
    UNKNOWN = 0
    CAREER = 1


class UmaItTask(Task):
    detail: TaskDetail

    def end_task(self, status, reason) -> None:
        """Count the finished run here, not in the scheduler.

        The process soft-restarts immediately after each execution, so the
        scheduler's polling loop may never observe the finished status.
        end_task runs before the task list is written, which is the only point
        where incrementing the counter and persisting it are guaranteed to
        happen in that order.

        **Only a career that completed counts.** A FAILED run used to increment
        `loops_done` as well, which made "2 of 2 runs" true of two careers that
        never started: on 11 Sep a two-run loop reported itself finished in
        thirty seconds, both runs having died on the TP prompt before the
        career began. A user asking for two careers is asking for two careers.

        The counter was doing a second job, though - it was also the only thing
        stopping a loop that fails instantly from retrying forever, which is
        what an out-of-TP account would do. So failures are still counted,
        separately: `MAX_CONSECUTIVE_FAILURES` in a row stops the scheduler,
        and the flag is persisted by the same end-of-run save that writes this
        counter, so the soft restart does not resume it.
        """
        try:
            detail = getattr(self, 'detail', None)
            if detail is not None and reason is EndTaskReason.NO_LEGACY_BORROWS:
                # Not a failed career and not a run: nothing started. But
                # nothing will start until the borrows reset either, and
                # retrying is what looped the bot on the Legacy Select screen.
                # So the loop stops, and stays stopped across the restart.
                log.error("Legacy Select has an empty slot and Next is locked - "
                          "the daily legacy borrows have run out. Stopping the "
                          "loop; start it again once the borrows reset.")
                from bot.engine.scheduler import scheduler
                scheduler.stop()
            elif detail is not None and reason is EndTaskReason.APP_UPDATE_REQUIRED:
                # Nothing past this dialog works until a person updates the
                # game. On 7 Oct the bot cleared it ~1,000 times and reopened
                # the game every 29 seconds for 45 minutes; each reopen brought
                # it straight back. Not a run and not a failed career.
                log.error("The game says a new version is out and must be "
                          "updated through Google Play. Stopping the loop; "
                          "update the game, then start it again.")
                from bot.engine.scheduler import scheduler
                scheduler.stop()
            elif detail is not None and reason is BotEndTaskReason.DEVICE_LOST:
                # The engine's screen watchdog gave up on a device that stopped
                # returning screenshots, and has already stopped the loop and
                # logged why. Not a failed career: the one in the game runs on,
                # and the next Start collects it.
                pass
            elif detail is not None and reason is EndTaskReason.TEAM_TRIALS_DONE:
                # Neither a career nor an attempt at one: the loop filled a gap
                # in the TP wait, which still stands and still holds it back.
                pass
            elif detail is not None and reason is EndTaskReason.TP_WAIT:
                # Not a failure: the career never started, and the only thing
                # missing regenerates on its own. Counted as a failure it took
                # three attempts - 25 seconds - to stop a healthy loop.
                waiting = max(0, int(getattr(detail, 'resume_after', 0) or 0)
                              - int(time.time()))
                since = getattr(detail, 'tp_wait_since', 0) or 0
                if not since:
                    since = int(time.time())
                    detail.tp_wait_since = since
                detail.tp_waited_seconds = max(0, int(time.time()) - since)
                log.info("Not enough TP - holding the loop for %d min "
                         "(%d min short of TP since the last career); not "
                         "counted as a run or a failure"
                         % (round(waiting / 60), round(detail.tp_waited_seconds / 60)))
                if detail.tp_waited_seconds >= MAX_TP_WAIT_SECONDS:
                    log.error("Waited %d hours for TP without a career starting "
                              "- stopping the loop. Check the account's TP, then "
                              "start it again from the dashboard."
                              % round(detail.tp_waited_seconds / 3600))
                    from bot.engine.scheduler import scheduler
                    scheduler.stop()
            elif detail is not None and status == TaskStatus.TASK_STATUS_SUCCESS:
                detail.consecutive_failures = 0
                detail.tp_waited_seconds = 0
                detail.tp_wait_since = 0
                detail.loops_done = (getattr(detail, 'loops_done', 0) or 0) + 1
                limit = getattr(detail, 'loop_count', 0) or 0
                log.info("Loop run %d/%s finished"
                         % (detail.loops_done, limit if limit else "unlimited"))
            elif detail is not None and status == TaskStatus.TASK_STATUS_FAILED:
                failures = (getattr(detail, 'consecutive_failures', 0) or 0) + 1
                detail.consecutive_failures = failures
                done = getattr(detail, 'loops_done', 0) or 0
                limit = getattr(detail, 'loop_count', 0) or 0
                log.warning("Career failed (%s) - run %d/%s not counted, "
                            "%d consecutive failure(s)"
                            % (getattr(reason, 'value', reason), done + 1,
                               limit if limit else "unlimited", failures))
                if failures >= MAX_CONSECUTIVE_FAILURES:
                    log.error("%d careers failed in a row without one completing "
                              "- stopping the loop rather than retrying. Fix the "
                              "cause, then start it again from the dashboard."
                              % failures)
                    from bot.engine.scheduler import scheduler
                    scheduler.stop()
        except Exception:
            pass
        super().end_task(status, reason)

    def start_task(self) -> None:
        """Decide what this run is before it begins: a session, or a career.

        Team trials go here because "before a new loop" is exactly this point,
        and because the flag has to be set before the first frame is
        dispatched - the manifest hands every frame to the session while it is
        set, and Home is where the session needs to start from.
        """
        detail = getattr(self, 'detail', None)
        if detail is None:
            super().start_task()
            return
        if getattr(detail, 'tt_pending', False):
            # This run *is* the session, so whatever was holding the loop back
            # still holds: a TP wait that cleared itself here would send the
            # bot at a career the game is about to refuse, and the refusal
            # starts the wait over.
            log.info("Starting a team trials session before the next career")
            super().start_task()
            return
        # A run is starting, so whatever TP wait was outstanding is over.
        detail.resume_after = 0
        try:
            from uma_it import team_trials
            if team_trials.due_for(detail):
                # Spend the RP first. The session ends by ending this run; the
                # scheduler comes straight back, and by then this is false.
                detail.tt_pending = True
        except Exception as e:
            # A career must start even if this cannot be decided.
            log.warning("Could not check whether team trials are due: %s" % e)
        super().start_task()


def _skill_requirement_rows(value):
    """Coerce the white-spark requirement rows into their one valid shape.

    Read defensively because this arrives from a dashboard payload and from
    tasks saved before the field existed. Anything unrecognisable becomes an
    empty list, which means "no white requirement" - the safe reading, since a
    malformed rule that silently matched everything would keep bad rolls.
    """
    rows = []
    if not isinstance(value, list):
        return rows
    for row in value:
        # A bare string or dict is a row of one; people and older payloads
        # both write it that way.
        if isinstance(row, (str, dict)):
            row = [row]
        if not isinstance(row, list):
            continue
        entries = []
        for entry in row:
            if isinstance(entry, str):
                entry = {'name': entry}
            if not isinstance(entry, dict):
                continue
            name = str(entry.get('name') or '').strip()
            if not name:
                continue
            entries.append({'name': name,
                            'stars': _int(entry.get('stars'), 1, 1, 3)})
        if entries:
            rows.append(entries)
    return rows


def _blue_spark_names(value):
    """The 3* override list, kept to the five blue sparks.

    Anything else is dropped rather than stored: the override only ever
    consults blue rows, so a pink or misspelled name saved here would be a
    setting that reads as configured and can never fire.
    """
    from uma_it.parse import SPARK_BLUE_KEYS, SPARK_BLUE_NAMES
    if not isinstance(value, (list, tuple, set)):
        return []
    canonical = {n.lower(): n for n in SPARK_BLUE_NAMES}
    names = []
    for item in value:
        key = str(item or '').strip().lower()
        if key in SPARK_BLUE_KEYS and canonical[key] not in names:
            names.append(canonical[key])
    return names


def _int(value, default, low=None, high=None):
    """int(value) with a default, because payloads arrive from JSON and users."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    if low is not None:
        n = max(low, n)
    if high is not None:
        n = min(high, n)
    return n


def build_task(task_execute_mode: TaskExecuteMode, task_type: int,
               task_desc: str, cron_job_config: dict,
               attachment_data: dict) -> UmaItTask:
    """Build a task from a submitted or reloaded payload.

    Tolerates payloads written by the parent project: unknown keys are ignored
    and missing ones take their default, so a task exported from there loads
    here without translation.
    """
    data = attachment_data or {}
    td = TaskDetail()

    td.scenario = ScenarioType(_int(data.get('scenario'), 0, 0,
                                    max(s.value for s in ScenarioType)))
    td.follow_support_card_name = str(data.get('follow_support_card_name') or '')
    td.use_last_parents = bool(data.get('use_last_parents', False))

    td.loop_count = _int(data.get('loop_count'), 0, 0)
    td.loops_done = _int(data.get('loops_done'), 0, 0)
    td.consecutive_failures = _int(data.get('consecutive_failures'), 0, 0)
    td.resume_after = _int(data.get('resume_after'), 0, 0)
    td.tp_wait_since = _int(data.get('tp_wait_since'), 0, 0)
    td.tp_waited_seconds = _int(data.get('tp_waited_seconds'), 0, 0)
    td.team_trials_while_waiting = bool(data.get('team_trials_while_waiting', False))
    td.tt_pending = bool(data.get('tt_pending', False))
    td.tt_last_empty_at = _int(data.get('tt_last_empty_at'), 0, 0)
    td.allow_recover_tp = _int(data.get('allow_recover_tp'), 0, 0)

    td.skip_learn_skill = bool(data.get('skip_learn_skill', True))
    td.learn_skill_list = [list(x) for x in (data.get('learn_skill_list') or [])
                           if isinstance(x, (list, tuple))]
    td.learn_skill_blacklist = list(data.get('learn_skill_blacklist') or [])
    td.learn_skill_only_user_provided = bool(
        data.get('learn_skill_only_user_provided', False))

    td.spark_reroll_enabled = bool(data.get('spark_reroll_enabled', False))
    td.spark_reroll_min_stars = _int(data.get('spark_reroll_min_stars'), 3, 1, 3)
    targets = data.get('spark_reroll_targets', {})
    if isinstance(targets, dict):
        td.spark_reroll_targets = {
            str(k): _int(v, td.spark_reroll_min_stars, 1, 3)
            for k, v in targets.items()}
    elif isinstance(targets, (list, tuple)):
        # legacy payloads: a flat list sharing one global minimum
        td.spark_reroll_targets = {str(t): td.spark_reroll_min_stars for t in targets}
    else:
        td.spark_reroll_targets = {}
    td.spark_reroll_mode = 'and' if data.get('spark_reroll_mode') == 'and' else 'or'
    td.stop_at_spark_reroll = bool(data.get('stop_at_spark_reroll', False))
    td.spark_skill_targets = _skill_requirement_rows(data.get('spark_skill_targets'))
    td.spark_keep_3star = _blue_spark_names(data.get('spark_keep_3star'))
    td.spark_goal_runs = _int(data.get('spark_goal_runs'), 0, 0)
    races = data.get('agenda_races')
    td.agenda_races = ({k: _int(races.get(k), 0, 0) for k in ('scheduled', 'g1', 'g2', 'g3')}
                       if isinstance(races, dict) and races else {})

    task = UmaItTask(app_name=APP_NAME,
                     task_execute_mode=task_execute_mode,
                     task_type=UmaItTaskType(_int(task_type, 1, 0, 1)),
                     task_desc=task_desc)
    task.cron_job_config = cron_job_config
    task.detail = td
    return task
