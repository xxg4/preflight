# The evaluation runs

Every run of Agents 4 and 5 that `evaluation/harness/run_eval.py` and `evaluation/harness/run_final.py` score, saved before anything is scored,
so `--score` regenerates every number in `evaluation/REPORT.md` without calling a model. The model is not deterministic at
temperature 0, so a rerun would not reproduce these; the files are the record, on the rule Agent 3 set.

Each label is **one measured system**, and the labels are never mixed:

- **`before/`** — the system as first measured on 2026-09-22: Agent 4 at `d3fc884`, Agent 5 at `77b11b1`, Agent 3
  at `agent3-complete`. Five runs a repo, fifteen states.
- **`after/`** — the same design, run after two fixes made **in response to** the first measurement: the gate's
  payload no longer presents a topic the founder answered as unknown, and Agent 3's search excludes the Law's
  scope articles at the source (`application_scope`). Because the fixes were chosen after seeing `before`, the two
  labels are not independent samples of one system; `evaluation/REPORT.md` says so where it puts them side by side.
- **`third/`** — the same three repos after the last round of changes before the freeze: two evidence gaps closed in
  Agent 3 and a per-point re-search scope. Chosen after seeing `after`, so it is labelled tuned twice. Agents 4 and 5
  were frozen after it.
- **`realworld/`** — the first unseen repo, gothinkster/flask-realworld-example-app: five runs of the frozen agents
  from `preflight/tests/fixtures/realworld/flask_realworld.agent3.json`, read by `run_final.py`.
- **`hospital/`** — the second unseen repo, PrajwalDataScientist/REST-API, a clinic API: five runs of the frozen
  agents from `preflight/tests/fixtures/hospital/rest_api.agent3.json`, read by `run_final.py --fixture hospital`.
- **`fourth/`** — the three repos after the six principled fixes the clinic repo prompted (2026-09-23), from
  `evaluation/inputs/fourth/`: the scored states with their evidence rebuilt by today's code (`rebuild_inputs.py`) and
  their search held as recorded. **The first label whose inputs carry Agent 3's changes**: the earlier three read
  the scored states, which were never regenerated. So `fourth` differs from `third` in the fixes and in the two
  third-round attachments that had never reached a run.
- **`hospital_seen/`** — the clinic repo again after the same fixes, from a fresh Agents 1–3 run. **A seen repo
  now**: a post-hoc check of the fixes, not evidence of catching breaches on unseen code.
- **`hospital_management/`** — the third unseen repo, Amulya-Reddy/Hospital-Management-System, a hospital appointment
  app: five runs from `preflight/tests/fixtures/hospital_management/hospital_management.agent3.json`, made after the key was
  signed, read by `run_final.py --fixture hospital_management`. The first unseen runs under the severity rule adopted
  on 2026-09-23.

Nothing in these files is new evidence about a founder: every answer in them is already committed, under
`agent3/tests/fixtures/scored/` for the three repos and `preflight/tests/fixtures/<fixture>/` for the unseen ones, which is also
the input every run starts from. The unseen repos' answers are the assistant's, chosen as a plausible founder.

Read one label with `run_eval.py --label <name> --score`; read two beside each other with `--against <other>`. Read an unseen repo
with `run_final.py --fixture <name> --score`.
