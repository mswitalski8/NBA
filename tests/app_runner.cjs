// Runs app/engine.js on games given as JSON on stdin, for test_app.py.
const S = require('../app/engine.js');
const {state, games, teams, epm} = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const L = S.prepare(state);
const src = teams ? S.dntSource(L, S.readRatings(teams), S.readRatings(epm)) : S.boxSource(L);
const lineup = o => o && {out: new Set(o.out), fixed: new Map(o.fixed), extra: o.extra || []};
console.log(JSON.stringify(games.map(g => {
  const p = S.predict(L, src, {...g, homeLineup: lineup(g.homeLineup), awayLineup: lineup(g.awayLineup)});
  const r = S.simulate(p, L.params.cov, g.n || 1000, 7), margin = r.home.map((h, i) => h - r.away[i]);
  return {eff_home: p.effHome, eff_away: p.effAway, tempo: p.tempo, rest: [p.home.rest, p.away.rest],
          minutes: Object.fromEntries(p.home.minutes), margin: S.describe(margin),
          total: S.describe(r.home.map((h, i) => h + r.away[i])), win: S.chance(margin, 0), overtime: r.overtime};
})));
