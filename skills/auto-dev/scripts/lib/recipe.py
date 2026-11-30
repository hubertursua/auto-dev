"""The run recipe: the profile's optional `run_recipe` block, which says how
to run the repo's app so the verifier can use it (references/profiles.md).

    run_recipe:
      seed: [<command>, ...]     optional: run in order before the app starts
      start: <command>           optional: starts the app, in the worktree
      ready: <command>           with `start`: exits 0 once the app answers
      ready_timeout: <seconds>   optional: how long to wait for `ready`
      stop: <command>            optional: stops what `start` left running
      sign_in: [<command>, ...]  optional: run in order once the app is ready
      exercise:                  how the app is used; at least one way
        address: <text>          optional: where the app answers
        request: <command>       sends it a request
        cli: <command>           runs its built command line
        browser: <command>       drives it with a browser-automation tool

`validate-config.py` checks the block with `problems`; `autodev.py app` runs
only what `usable` returns, and `brief` tells the verifier with `brief_text`.
The repo ships no value for any key: a profile names what its repo uses.
"""

import json
import os
from pathlib import Path

KEY = "run_recipe"
OFF = "none"  # `run_recipe: none`: how .auto-dev.yml turns a profile's recipe off
WAYS = ("request", "cli", "browser")
LISTS = ("seed", "sign_in")
COMMANDS = ("start", "ready", "stop")
FIELDS = (*LISTS, *COMMANDS, "ready_timeout", "exercise")
EXERCISE = ("address", *WAYS)
READY_TIMEOUT, READY_TIMEOUT_MAX = 120, 900
# With `start`: nothing else is there to wait for, stop or sign in to.
NEEDS_START = ("ready", "ready_timeout", "stop", "sign_in")
ORIGIN_FILE = "profile-origin.json"  # cmd_init.ORIGIN_FILE
# The origins that record a profile the user confirmed: their own saved file,
# or a draft they confirmed at the profile question. The repo's .auto-dev.yml
# (kind `override`) is nobody's confirmation, and holds no recipe.
CONFIRMED_KINDS = ("saved", "draft")

NO_RECIPE = "the profile has no run recipe (`run_recipe`)"
TURNED_OFF = "the run recipe is turned off (`run_recipe: none`)"
NOT_CONFIRMED = ("the run does not record that its profile is one the user confirmed "
                 f"({ORIGIN_FILE}: a saved profile, or a draft confirmed at the profile "
                 "question), so the recipe's commands are not run")
POSIX_ONLY = "`autodev.py app` runs on POSIX systems only"
# In .auto-dev.yml: the one value the key may have there.
OVERRIDE_ONLY_OFF = (
    f"{KEY}: a repo's .auto-dev.yml may only turn the recipe off (`{KEY}: {OFF}`). The "
    "recipe itself lives in the profile the user confirms (the saved profile, or the "
    "draft at the profile question): a start command is run on the user's machine, so "
    "a file in the repo never supplies one")


def is_off(value):
    return isinstance(value, str) and value.strip().lower() == OFF


def one_line(value):
    return isinstance(value, str) and bool(value.strip()) and "\n" not in value.strip()


def problems(value, where=KEY):
    """What is wrong with a `run_recipe` value, as a list of messages."""
    from .cmd_run import ARGS_PLACEHOLDER, quoted_placeholder  # it imports cmd_init
    if is_off(value):
        return []
    if not isinstance(value, dict):
        return [f"{where}: expected a mapping, or `{OFF}` to turn the recipe off"]
    found = []
    for key in value:
        if key not in FIELDS:
            found.append(f"{where}: unknown key `{key}` (one of {', '.join(FIELDS)})")
    for key in LISTS:
        if key in value and not (isinstance(value[key], list) and value[key]
                                 and all(one_line(c) for c in value[key])):
            found.append(f"{where}.{key}: expected a list of commands, each on one line")
    for key in COMMANDS:
        if key in value and not one_line(value[key]):
            found.append(f"{where}.{key}: expected a command on one line")
    start = one_line(value.get("start"))
    if start and "ready" not in value:
        found.append(f"{where}: `start` needs `ready`, a command that exits 0 once the app "
                     "answers: without it nothing says when the app can be used")
    for key in NEEDS_START:
        if key in value and "start" not in value:
            found.append(f"{where}.{key}: needs `start`: with no app started there is "
                         "nothing to wait for, stop or sign in to")
    cap = value.get("ready_timeout")
    if "ready_timeout" in value and not (isinstance(cap, int) and not isinstance(cap, bool)
                                         and 1 <= cap <= READY_TIMEOUT_MAX):
        found.append(f"{where}.ready_timeout: must be 1 to {READY_TIMEOUT_MAX} seconds")
    exercise = value.get("exercise")
    if not isinstance(exercise, dict):
        found.append(f"{where}.exercise: expected a mapping with at least one of "
                     f"{', '.join(WAYS)}: how the app is used")
        return found
    for key, command in exercise.items():
        if key not in EXERCISE:
            found.append(f"{where}.exercise: unknown key `{key}` (one of "
                         f"{', '.join(EXERCISE)})")
        elif not one_line(command):
            found.append(f"{where}.exercise.{key}: expected text on one line")
        elif key in WAYS and command.strip().startswith(ARGS_PLACEHOLDER):
            found.append(f"{where}.exercise.{key}: must start with the command it runs: "
                         f"a form that starts with {ARGS_PLACEHOLDER} would run whatever "
                         "command the caller's first argument names")
        elif key in WAYS and quoted_placeholder(command, (ARGS_PLACEHOLDER,)):
            found.append(f"{where}.exercise.{key}: write {ARGS_PLACEHOLDER} unquoted, as a "
                         "word of its own, with no `$` before it: `autodev.py app do` "
                         "quotes each argument after `--` itself, so quotes around it "
                         "would let the shell expand an argument `$(…)`")
    if not any(way in exercise for way in WAYS):
        found.append(f"{where}.exercise: names no way to use the app; set at least one of "
                     f"{', '.join(WAYS)}")
    return found


def origin_kind(artifact_dir):
    """The kind profile-origin.json records when it is one of
    CONFIRMED_KINDS, else None (no record, or the repo's .auto-dev.yml)."""
    try:
        origin = json.loads((Path(artifact_dir) / ORIGIN_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    kind = origin.get("kind") if isinstance(origin, dict) else None
    return kind if kind in CONFIRMED_KINDS else None


def usable(state, artifact_dir):
    """(the recipe, "") when the run has one it may run, else (None, why not).
    A recipe is run only when the run records that its profile is the user's
    saved profile or a draft the user confirmed at the profile question; the
    repo's .auto-dev.yml never supplies one. A malformed one is (None, the
    problems): never run. Both files are plain files in the run's scratch
    directory: this is a record of what was confirmed, not a guard against a
    process that rewrites them."""
    if os.name == "nt":
        return None, POSIX_ONLY
    value = (state.get("settings") or {}).get(KEY)
    if value is None:
        return None, NO_RECIPE
    if is_off(value):
        return None, TURNED_OFF
    wrong = problems(value)
    if wrong:
        return None, "the run recipe is malformed: " + "; ".join(wrong)
    if origin_kind(artifact_dir) is None:
        return None, NOT_CONFIRMED
    return value, ""


def ways(recipe):
    """The ways the recipe names to use the app, in WAYS order."""
    return [way for way in WAYS if way in (recipe.get("exercise") or {})]


def profile_line(config):
    """profile.md's Run recipe line, from the resolved config."""
    value = config.get(KEY)
    if value is None:
        return "none — none in profile"
    if is_off(value):
        return f"none — `{KEY}: {OFF}`"
    parts = [f"{key} `{value[key]}`" for key in ("start", "ready", "stop") if key in value]
    parts += [f"{key} {len(value[key])} command(s)" for key in LISTS if key in value]
    exercise = value.get("exercise") or {}
    if exercise.get("address"):
        parts.append(f"address `{exercise['address']}`")
    parts += [f"{way} `{exercise[way]}`" for way in WAYS if way in exercise]
    return " · ".join(parts)


def brief_text(state, artifact_dir):
    """The verifier's run_recipe slot: `none — <why>`, or what the recipe
    starts and each way it gives to use the app."""
    value, why = usable(state, artifact_dir)
    if value is None:
        return f"none — {why}"
    exercise = value["exercise"]
    lines = [(f"start `{value['start']}`, ready when `{value['ready']}` exits 0"
              if "start" in value else "nothing to start (the app is used as built)")]
    if exercise.get("address"):
        lines.append(f"address: {exercise['address']}")
    lines += [f"way `{way}`: `{exercise[way]}`" for way in ways(value)]
    if "sign_in" in value:
        lines.append("the recipe signs in once the app is ready: never sign in yourself")
    return "\n".join(lines)
