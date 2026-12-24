# Where the model departs from the spec

The Python model in `nbasim/` follows `nba-model-spec-doc.md` (v2.0) except as listed here.
Evidence comes from ESPN box scores and betting lines. "Training" means the 2024-25 and 2025-26
regular seasons (2,462 games). Every setting was chosen on those seasons only.

## Corrections to formulas

| Spec | Problem | What the model does | Where |
|---|---|---|---|
| Possessions = 0.5 × (FGA + 0.475·FTA − OReb + TO) per team | Gives 51.5 possessions and an efficiency of 223 per 100 in training | Drops the 0.5, then averages the two teams | `history.possessions` |
| Home gets the full home-minus-away gap, away loses the full gap | Applies the measured home advantage twice | One home effect, split evenly between the teams | `model.CONTEXT` |
| DEF EPM: "positive = worse" | In the downloaded EPM file, the best defenders have the highest DEPM and the worst the lowest. The team file's `drtg` works the same way | Positive is good for offense and defense everywhere | `sources.py` |
| Offense and opposing defense each get a full game's standard deviation | Simulated margins vary by about 24 points. Actual misses vary by about 14 | Uses the size of the model's own past misses, including how the two teams' scores and pace move together | `sim.simulate` |
| Rest days = date difference, back-to-back = 0 | A back-to-back gives 1, so it is never detected (891 team-games in training) | Counts days off between games | `State.rest_days` |
| Tempo centered on 100 | Used directly as possessions, it is off by the gap between 100 and real pace | Tempo stays in real possessions | `State.team_ratings` |
| Tempo Bayesian update with variance 25 | The newest game can get about half the weight | Decayed estimate with the spec's 15-game half-life, solved for all teams at once | `State.team_ratings` |
| Baseline rotation averages only games a player appeared in | A long-injured star stays in the baseline of a rating built without them, so the absence is deducted twice | Missed games count as zero minutes in the baseline | `State.baseline_minutes` |
| Projected minutes scaled equally to 240 | Cuts stars' minutes whenever a team has extra depth | Bench minutes absorb most of the change. Training margin RMSE 14.08 against 14.10 | `history.fit_minutes` |
| Rest and travel effects from raw averages | They absorb home court and opponent strength | Estimated together from what the ratings failed to predict | `model.fit` |
| CLV formula compares misses with the final score | Does not measure closing line value | Measures whether the line moves toward the model after opening | `backtest._line_move` |

## Choices the spec left to backfitting

| Question | Result on training seasons | Choice |
|---|---|---|
| Offense against defense | Average margin miss: spec's simple average 11.75, multiplicative 11.23, additive 11.22 | Additive. It ties multiplicative, and the ratings are fitted additively |
| Tempo | Average miss in possessions: simple average 3.32, faster team dictates 3.35, weighted by strength 3.47, defensive focus 3.55 | Simple average |
| Half-life for ratings | 10, 15, 20, 30, 45 and 60 games tested. 15 and 20 are nearly tied, the rest are worse | 15, as in the spec |
| Team-specific home advantage | A team's home edge one season does not predict the next (correlation 0.02) | Same home edge for every team |
| Team-specific randomness | A team's last-30-game spread does not predict its next miss (correlation 0.00) | Same spread for every team |
| Time zones | No consistent pattern by zones or direction | Left out |
| Rest | Back-to-back costs about 1 point per 100 on offense and 1 on defense | Included |

## Additions

- **Box-score ratings** stand in for DunksAndThrees in the backtest, because its downloads are
  one-day snapshots and using them on past games would leak later results.
- **Player values** in box-score mode are fitted from how team scoring changed when lineups changed.
- **Scoring drift**: totals are shifted by half this season's average miss over the last 150 games.
  On training this helped 2025-26 and made no difference in 2024-25.
- **Overtime** is played out when a simulated game is tied.

## Not built

Minutes projections from a paid provider, Phase 2 (NBA Cup, playoffs) and Phase 3 (props, halves,
quarters).
