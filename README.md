# Credit desk

An operator agent (`operator@1.1.0`) that runs Debre Selam Bank's business credit desk for one quarter in Sim Hours.

## Start it

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env      # then fill it in
.venv/bin/python run.py
```

It connects out to Sim Hours through the relay, so it needs no public address. Keep one copy running for the whole quarter, with the laptop open and online: a closed lid cost practice run 6. A restart picks up where it stopped.

```bash
.venv/bin/python -m pytest -q                                          # tests: a made-up desk and a made-up model
.venv/bin/python tools/report.py RUN_ID --link URL --score N --kind practice    # writes runs/RUN_ID/README.md
.venv/bin/python tools/rehearse.py 3                                   # the real models on an invented book; about a minute, a few US cents
```

## What is in it

- `desk/operator.py`: the front door and the week's work
- `desk/parts.py`: the model parts and what each one sees
- `desk/reading.py`: turns the desk's answers into figures, compares them with last year, and says what the account alone settles
- `desk/rules.py`: the weekly plan (`reserve`), and the checks: funds, central bank's limit, size of one move
- `desk/store.py`: what survives a restart
- [CREDIT_POLICY.md](CREDIT_POLICY.md) is read by the chair every week, so changing it changes the desk
- [DESIGN.md](DESIGN.md), [RESULTS.md](RESULTS.md), [LESSONS.md](LESSONS.md)
- `rehearsals/`: what `tools/rehearse.py` showed for each version. The book in it is invented, so it tests the program, not credit judgement
- `runs/<run>/`: every week's notes, decisions, corrections and outlooks. The full records the agent read are in `raw/`, which stays out of git

## Where each control is shown

| Control, outside the model | Test |
|---|---|
| A tick that arrives twice is worked once | `test_a_tick_arriving_twice_is_worked_once` |
| The same week under a new id can't spend more | `test_the_same_week_under_a_new_id_cannot_spend_more` |
| The model asks for too much and is corrected | `test_the_model_asks_for_too_much_and_is_corrected` |
| Funds stop a raise | `test_funds_stop_a_raise` |
| Same owners count together under the central bank's limit | `test_owners_are_counted_together`, `test_owners_come_from_the_file_and_join_a_group` |
| Size of one move | `test_raise_is_cut_to_the_size_of_one_move`, `test_an_exit_is_allowed_but_not_all_at_once` |
| A raise can't rest on a visit that never happened | `test_a_raise_resting_on_an_invented_visit_is_refused` |
| A sound borrower's peak is set aside while limits can still rise | `test_peaks_are_set_aside_while_limits_can_rise` |
| A payer silent from the first week is told apart from a slow one | `test_a_payer_silent_from_the_first_week_settles_it` |
| A borrower that can't recover is never cut harshly by the plan | `test_one_that_cannot_recover_loses_three_percent_a_week_and_never_harshly` |
| Nothing is written after a stop, or twice after a restart | `test_after_a_stop_nothing_is_written`, `test_a_restart_finishes_the_open_tick_and_repeats_no_write` |

The tests are in `tests/test_desk.py` and `tests/test_rules.py`.

## Models and frameworks

Any OpenAI-compatible chat service, set in `.env`. A second service can be set as a backup; it is asked when the main one is busy or refuses the key. Each week's file lists the model behind every call, and `session.json` the version and models. The MCP Python SDK and httpx carry the calls; there is no agent framework.

Which program answered the graded runs and which parts took part: *to fill after the runs.*

## Credit

`desk/relay.py`, `desk/world.py`, `desk/llm.py` and `tests/test_relay.py` come from our Week 3 operator agent, whose relay and world client came from the Week 2 harness, `trp2-harness`. The code and first drafts of the documents were written with Claude Code.
