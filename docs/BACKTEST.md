# Backtest: 2026-27 season through December 23, 2026

453 regular-season games that were not used for fitting. Box-score ratings. Lines are the closing
lines in ESPN's feed. Reproduce with `python -m nbasim backtest` (later games will be included).

| | Model | Closing line |
|---|---|---|
| Average miss, margin | 11.03 | 10.91 |
| Average miss, total | 14.78 | 14.17 |
| Winner picked | 64.2% | 66.0% |
| Win probability error (Brier, lower is better) | 0.2129 | 0.2096 |

- **Margins** are close to the line: the 0.13-point gap is about one standard error (0.10).
- **Totals** are not. Scoring fell this season and the model ran 2.3 points high on average.
- **Randomness** is about right: simulated margins vary by 14.0 points, actual misses by 14.2.
- **No betting edge shown.** Betting whenever the model saw a 3-point probability edge went 93-86 on
  spreads (-0.6% return, standard error 7%) and 114-130 on totals (-10.8%, standard error 6%).

## Limits

- The backtest knows which rotation players sat out, but not their minutes. A bettor often learns
  this late. Without any lineup news, the average margin miss is 11.34.
- For the same reason, closing line value from the main backtest is flattering. Without lineup news,
  the line moved toward the model by 0.6 points on spreads where they differed by 2 or more.
- This season was scored before and after two fixes (scoring drift, bench minutes). Both were chosen
  on earlier seasons. The first version scored 11.07 on margins and 14.89 on totals.
- DunksAndThrees ratings have not been backtested. That needs files saved before each game.
