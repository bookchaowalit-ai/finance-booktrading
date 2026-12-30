# Quant desk

Research on daily crypto strategies with rules written down before the result, and a paper broker that follows them
forward. **Simulation only:** no exchange account, no key and no order endpoint in this folder. A test looks for them.

| File | Purpose |
|---|---|
| `registry/PREREGISTRATION.md` | split, universe, costs and gate of a round, committed before its results |
| `registry/strategies.json` | strategy registry: rule, mechanism, what would prove it false, variants, status, evidence |
| `registry/experiments.json` | every experiment, failures included; also the trial count of the next round |
| `registry/models.json` | mathematical models: equation, source, assumptions, test |
| `registry/datasets.json` | data sources with their terms and whether the rows may be passed on |
| `registry/products.json` | products and the sales that have proof |
| `registry/books.json` | frozen paper books |
| `registry/backlog.json` | blockers and next hypotheses |
| `collect.py` | public market data into SQLite, delisted pairs included |
| `models.py` | the models, standard library only |
| `engine.py`, `rules.py` | portfolio engine and the registered rules |
| `round1.py` | runs round 1 and writes its report |
| `round2.py` | past-data numbers of the round 2 rules, as information without a verdict |
| `paper.py`, `risk.py` | paper broker with ledger, reconciliation and latched kill switch; exposure and stress |
| `drill.py` | runs the broker through a historic crash |
| `daily.py` | the daily run and its report |

```bash
python3 collect.py --db ~/.local/share/quant-desk/market.db     # first run: about 5 minutes
python3 round1.py  --db ~/.local/share/quant-desk/market.db --out /tmp/round1
python3 round2.py  --db ~/.local/share/quant-desk/market.db --out /tmp/round2
python3 drill.py   --db ~/.local/share/quant-desk/market.db
python3 daily.py   --state ~/.local/share/quant-desk
```

## Adding a strategy

1. Write the hypothesis, mechanism, falsifier, variants and gate, and commit them. No result may exist yet.
2. Add the rule to `rules.py`. The look-ahead test covers it as soon as it is in the registry.
3. Run it once. Add the experiment row whatever the outcome.
4. The holdout of round 1 has been seen. A new idea built on it can only be judged on days after 2026-12-24.
   Such a strategy has the status `forward`: a paper book and no verdict (`S11` and `S12`, round 2).

## Rules that do not bend

- A verdict is changed by new forward evidence, never by editing a rule or a book.
- The kill switch of a book cannot be released. A new trial is a new book id.
- `paper` and `validated` are statements about evidence. Real money is the owner's decision (repository RUNBOOK).
- Exchange rows are for research on this machine: never commit, publish or sell them, or a signal made from them.

The timer is `infra/systemd/quant-desk.{service,timer}`.
