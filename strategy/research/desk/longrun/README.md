# Long-run desk

Eleven well-known investment rules on up to 100 years of US stocks, industries, developed markets and Treasuries, each
judged after costs and after the sample of its own paper. The crypto desk one folder up has nine years
of data; this one has 1929, 1987, 2008 and 2020. **Simulation only:** no account, no key, no order.

| File | Purpose |
|---|---|
| `registry/PREREGISTRATION.md` | data, split, costs and gate, committed before any result |
| `registry/strategies.json` | rule, mechanism, falsifier, variants, status, evidence |
| `registry/experiments.json` | every result, failures included |
| `registry/research.json` | papers: what they claim, the caveat, how far we checked, what we found |
| `registry/datasets.json` | sources, terms, survivorship; also the sources we left out and why |
| `registry/books.json` | frozen forward books |
| `lr_data.py` | download, vintages, parsing, quality checks, revisions |
| `lr_engine.py` | features, rules, simulator with costs by era |
| `lr_stats.py` | performance, Newey-West alpha, drawdown risk, VaR tests |
| `lr_calibrate.py` | the gate on worlds where the answer is known |
| `lr_round.py`, `lr_report.py` | the round and its report |
| `lr_risk.py` | four value-at-risk models on every trading day since 1930 |
| `lr_forward.py` | hash-chained journal of next month's weights, scored when the data comes |

```bash
python3 lr_data.py                                  # fetch and check, about 15 seconds
python3 lr_calibrate.py --out /tmp/lr               # before a round: 200 worlds
python3 lr_risk.py --out /tmp/lr
python3 lr_round.py --out /tmp/lr && python3 lr_report.py --out /tmp/lr
python3 lr_forward.py                               # the timer runs this
python3 tests/longrun_test.py                       # 38 tests, no network
python3 tests/recompute.py                          # three families again in pandas (needs pandas)
```

## Rules that do not bend

- No monthly or daily row of the Kenneth French files goes into this repository, only statistics. The licence says so.
- A decision is written before its month starts. The code cannot name another month, and a changed entry breaks the chain.
- A verdict changes only through new forward months. A new idea is a new strategy id and a new trial.
- Round LR1 has seen all months to 2026-10. A new rule on the same data can be judged only on later months.
- `candidate` is a statement about evidence, not advice. Real money is the owner's decision.

The timer is `infra/systemd/quant-desk-longrun.{service,timer}`.
