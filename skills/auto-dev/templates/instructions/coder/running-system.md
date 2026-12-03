<!-- auto-dev: part of the coder's instructions (_Verify your work_): step 9's pass against the running app. `autodev.py brief` puts everything below this comment into the brief's `part_running_system` line when the profile has a run recipe (`run_recipe` does not start with `none`); otherwise that line is `none`. Moved from the verifier's instructions when the coder took over its work (6.0), word for word where the rule still applies; the coder's agent file's double-braced `part_running_system` line marks where it goes. -->
   Otherwise:
   a. Choose the conditions: each one that describes behavior a user or
      caller of the running system sees (a page, a response, a command's
      output, a message that is sent), and each whose Verify by is
      end-to-end. Test only what the conditions name: no other feature, no
      exploring the app.
   b. For each, write down one flow and the outcome you expect before the app
      is up: the condition's Example, done as a user or caller would do it.
      One primary flow per condition. This pass is not exhaustive coverage;
      the checks and probes are.
   c. Start the app, with that Bash call's timeout set to 300000 ms:
        python3 {{skill_dir}}/scripts/autodev.py app up --dir {{artifact_dir}}
      It runs the recipe's own commands and waits until the app answers.
      - `UP`: go on. Its `way:` lines are the commands step d can run, and
        `address:` where the app answers.
      - `STARTING` (exit 4): run the same command again.
      - `NOT_STARTED` (exit 2): the app would not start, and what was started
        is stopped. When the blocker that line names is in your change (the
        app fails on code you wrote), fix the code and start again at step 1.
        Otherwise the pass is not run; its reason is that blocker, in a
        sentence (it and the output lines under it come from the script's
        transcript). Never fix the recipe or the environment to get past it,
        and never start the app another way.
      - `NO_RECIPE` (exit 6): not run, with its reason.
      - `STOP_FAILED` (exit 5): an app an earlier stop left may still be
        running, so nothing was started. The pass is not run, with that as
        the reason; list its message and its `fix:` line under Unresolved,
        and write them above the result block.
      - `STOPPING` (exit 4): an app left up on other code is still being
        stopped; run the same command again.
      - `ERROR:` naming a mutation run: wait for it with `mutants wait`, then
        run `app up` again. `ERROR:` naming a run on the old code: wait for it
        with `run wait`, then run `app up` again. Any other `ERROR:` (exit 2): not run, with that
        line as the reason.
   d. Exercise each chosen condition once, through the script:
        python3 {{skill_dir}}/scripts/autodev.py app do --dir {{artifact_dir}} --condition <id> --expect "<the outcome you wrote down>" --via <request | cli | browser> -- <arguments>
      It records your expectation, then runs the recipe's command for that
      way with your arguments, each as one word, and prints `RAN:` with the
      command, its exit code and what came back (`TIMED_OUT`, exit 3: the
      flow was not observed).
      - Use the app only this way: through the interface a user or caller
        has. Never call the app's code, read its data store or its files, or
        run a command of your own against it.
      - Repeated steps such as signing in or loading data belong to the
        recipe, which ran them before `UP`. When a flow needs a step the
        recipe does not provide, do not improvise it: the condition is not
        verified against the running system, and the reason names the
        missing step.
      - A condition that needs a way the recipe lacks (a page, and no
        `browser` way) is not verified against the running system, with that
        reason.
      - A file a flow needs (a script for the browser tool, a request body)
        goes in {{artifact_dir}}/tmp/probes/, under step 7's rules. A command
        may leave a file for the condition, such as a screenshot, in the
        folder the environment variable AUTO_DEV_EVIDENCE_DIR names; `RAN`
        lists it under `files:`.
      - Judge what came back against the outcome you wrote down. An exit
        code of 0 shows only that the command ran. Do not explain away a
        result you did not expect. A run whose arguments never reach the
        behavior the condition names proves nothing about it, whatever the
        transcript records: such a condition is not verified against the
        running system.
      - Save each run as one more Expected / Command / Result / Output group
        in evidence/<id>.txt, with the command as printed after `RAN:`.
      The app stops by itself 900 seconds after it became ready (the time
      `app up`'s `stops:` line names), unless `app down` runs first; when
      `app do` says the app is not up, run `app up` once more and go on.
   e. Stop the app, always, before anything else: after step d, after an
      error in it, and before a `blocked` or `failed` return too:
        python3 {{skill_dir}}/scripts/autodev.py app down --dir {{artifact_dir}}
      - `DOWN`: the app is stopped and the tree is as `app up` found it.
      - `STOPPING` (exit 4): run it again.
      - `NOT_STARTED` (exit 2) after a `NOT_STARTED` from `app up`: nothing
        is left to stop.
      - `STOP_FAILED` (exit 5): something the recipe started may still be
        running on the user's machine. List its message and its `fix:` line
        under Unresolved, and write them above the result block.
      - `TREE_CHANGED` (exit 7): files in the tree changed while the app was
        up. The script put back each one that was changed or deleted
        (`restored:`) and left each new one where it is (`appeared:`); it
        never deletes a file, and neither do you. This is never a fault of
        the build: list it under Unresolved with the files it names, and
        treat every condition exercised in that
        session as not verified against the running system (reason: files in
        the tree changed while the app was up, naming them). A new file left
        in place is recorded: it is no part of the change set or of the tree
        hash, so `verify tree` does not count it, and the run asks the user
        about it before the next commit.
