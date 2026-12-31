# Credit desk

An operator agent (`operator@1.0.0`) that runs Debre Selam Bank's business credit desk for one quarter in Sim Hours.

## Start it

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env      # then fill it in
.venv/bin/python run.py
```

It connects out to Sim Hours through the relay, so it needs no public address. Keep one copy running for the whole quarter. A restart picks up where it stopped.

```bash
.venv/bin/python -m pytest -q                                          # tests: a made-up desk and a made-up model
.venv/bin/python tools/report.py RUN_ID --link URL --score N --kind practice    # writes runs/RUN_ID/README.md
```

## What is in it

- `desk/operator.py`: the front door and the week's work
- `desk/parts.py`: the model parts and what each one sees
- `desk/rules.py`: funds, central bank's limit, size of one move
- `desk/reading.py`: turns the desk's answers into figures
- `desk/store.py`: what survives a restart
- [CREDIT_POLICY.md](CREDIT_POLICY.md) is read by the chair every week, so changing it changes the desk
- [DESIGN.md](DESIGN.md), [RESULTS.md](RESULTS.md), [LESSONS.md](LESSONS.md)
- `runs/<run>/`: every week's notes, decisions, corrections and outlooks. The full records the agent read are in `raw/`, which stays out of git

## Models and frameworks

Any OpenAI-compatible chat service, set in `.env`. A second service can be set as a backup; it is asked when the main one is busy or refuses the key. Each week's file lists the model behind every call, and `session.json` the version and models. The MCP Python SDK and httpx carry the calls; there is no agent framework.

Which program answered the graded runs and which parts took part: *to fill after the runs.*

## Credit

`desk/relay.py`, `desk/world.py`, `desk/llm.py` and `tests/test_relay.py` come from our Week 3 operator agent, whose relay and world client came from the Week 2 harness, `trp2-harness`. The code and first drafts of the documents were written with Claude Code.
