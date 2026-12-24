/* The model's prediction and simulation steps, for the browser.
   Mirrors nbasim/model.py, sources.py and sim.py. tests/test_app.py checks that both agree,
   so change them together. */
const NBASim = (() => {
  const ROTATION_MIN = 12;
  const ALIASES = {GSW:'GS', NOP:'NO', NYK:'NY', SAS:'SA', UTA:'UTAH', WAS:'WSH', BRK:'BKN', PHO:'PHX', CHO:'CHA'};
  const team = a => { a = String(a).trim().toUpperCase(); return ALIASES[a] || a; };

  /* ---- DunksAndThrees files ---- */
  function parseCSV(text) {
    const rows = []; let row = [], cell = '', quoted = false;
    text = text.replace(/^\uFEFF/, '');
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (quoted) {
        if (c !== '"') cell += c;
        else if (text[i + 1] === '"') { cell += '"'; i++; }
        else quoted = false;
      } else if (c === '"') quoted = true;
      else if (c === ',') { row.push(cell); cell = ''; }
      else if (c === '\n') { row.push(cell.replace(/\r$/, '')); rows.push(row); row = []; cell = ''; }
      else cell += c;
    }
    if (cell || row.length) { row.push(cell.replace(/\r$/, '')); rows.push(row); }
    const head = (rows.shift() || []).map(h => h.trim());
    return {head, rows: rows.filter(r => r.length === head.length)
      .map(r => Object.fromEntries(head.map((h, i) => [h, r[i]])))};
  }

  function nameKey(name) {
    const s = name.normalize('NFKD').replace(/[^\x00-\x7f]/g, '').toLowerCase()
      .replace(/-/g, ' ').replace(/[^a-z ]/g, '').trim();
    return s.replace(/ (jr|sr|ii|iii|iv|v)$/, '');
  }

  const num = (v, what) => {
    const n = v === '' || v == null ? NaN : Number(v);
    if (!Number.isFinite(n)) throw Error(`The file has a missing or unreadable ${what}`);
    return n;
  };

  /* Recognise a download by its columns and check it. Throws with a reason. */
  function readRatings(text) {
    const {head, rows} = parseCSV(text), has = (...c) => c.every(x => head.includes(x));
    if (has('team_alias', 'ortg', 'drtg', 'date')) {
      const teams = {};
      for (const r of rows) teams[team(r.team_alias)] = {off: num(r.ortg, 'team rating'), def: num(r.drtg, 'team rating')};
      if (Object.keys(teams).length !== 30) throw Error(`This team file lists ${Object.keys(teams).length} teams, not 30`);
      const date = rows.map(r => r.date).sort().pop();
      if (!/^\d{4}-\d\d-\d\d$/.test(date)) throw Error('The team file has no readable date');
      return {kind: 'teams', date, teams, season: Number(rows[0].season) || null};
    }
    if (has('name', 'oepm', 'depm', 'p_mpg')) {
      const seen = new Set(), players = [];
      for (const r of rows) {
        const key = nameKey(r.name);
        if (seen.has(key)) continue;
        seen.add(key);
        players.push({key, name: r.name, team: r.team, mpg: num(r.p_mpg, 'minutes value'),
                      off: num(r.oepm, 'EPM value'), def: num(r.depm, 'EPM value')});
      }
      if (players.length < 300) throw Error(`This EPM file lists only ${players.length} players, so it looks incomplete`);
      return {kind: 'epm', players, season: Number(rows[0].season) || null};
    }
    throw Error('This is not a DunksAndThrees team ratings or EPM file');
  }

  /* ---- Ratings sources: both give team(t) and value(playerId) ---- */
  function boxSource(L) {
    return {level: L.params.level, team: t => L.teams[t], value: p => L.byId.get(p)};
  }

  function dntSource(L, teamFile, epmFile) {
    const ids = new Map(), epm = new Map(), unmatched = [];
    for (const p of L.players) if (p.team) { const k = nameKey(p.name); if (!ids.has(k)) ids.set(k, p.id); }
    for (const e of epmFile.players) ids.has(e.key) ? epm.set(ids.get(e.key), e) : unmatched.push(e);
    const bench = epmFile.players.filter(e => e.mpg < 12), avg = k => bench.reduce((s, e) => s + e[k], 0) / bench.length;
    const other = bench.length ? {off: avg('off'), def: avg('def')} : {off: 0, def: 0};
    return {level: L.params.level_no_lineup, unmatched, known: p => epm.has(p),
            team: t => ({...teamFile.teams[t], tempo: L.teams[t].tempo}), value: p => epm.get(p) || other};
  }

  /* ---- Minutes ---- */
  function fitMinutes(entries, total = 240) {
    entries = entries.filter(([, m]) => m > 0);
    if (!entries.length || total <= 0) return new Map();
    const x = entries.map(([, m]) => Math.min(m, 38) / 38);
    let lo = -0.95, hi = 20, g = 0;
    for (let i = 0; i < 40; i++) {
      g = (lo + hi) / 2;
      if (38 * x.reduce((s, v) => s + v ** (1 + g), 0) > total) lo = g; else hi = g;
    }
    const out = x.map(v => 38 * v ** (1 + g)), sum = out.reduce((a, b) => a + b, 0);
    return new Map(entries.map(([p], i) => [p, out[i] * total / sum]));
  }

  const roster = (L, t) => L.players.filter(p => p.team === t);

  /* `fixed` maps player id to minutes set by hand; everyone else fills what is left of 240. */
  function expectedMinutes(L, t, {out = new Set(), extra = [], fixed = new Map()} = {}) {
    const base = new Map(L.teams[t].base), rows = [];
    let left = 240;
    const add = new Set(extra), mins = new Map();
    for (const p of [...roster(L, t), ...extra.map(i => L.byId.get(i)).filter(p => p && p.team !== t)]) {
      if (out.has(p.id)) continue;
      if (fixed.has(p.id)) { mins.set(p.id, fixed.get(p.id)); left -= fixed.get(p.id); continue; }
      rows.push([p.id, p.min >= ROTATION_MIN || add.has(p.id) ? p.min : Math.min(p.min, base.get(p.id) || 0)]);
    }
    if (left < -0.01) throw Error(`${t}: the minutes you set add up to more than 240`);
    for (const [p, m] of fitMinutes(rows, left)) mins.set(p, m);
    const sum = [...mins.values()].reduce((a, b) => a + b, 0);
    if (!(sum > 0)) throw Error(`${t}: nobody is left to play`);
    for (const [p, m] of mins) mins.set(p, m * 240 / sum);
    return mins;
  }

  function lineup(L, src, t, mins) {
    const base = new Map(L.teams[t].base), r = {off: 0, def: 0};
    for (const p of new Set([...base.keys(), ...mins.keys()])) {
      const share = ((mins.get(p) || 0) - (base.get(p) || 0)) / 48, v = src.value(p);
      r.off += share * v.off; r.def += share * v.def;
    }
    return r;
  }

  /* ---- Prediction ---- */
  const dayNumber = d => Date.parse(d + 'T00:00:00Z') / 864e5;
  function restDays(L, t, day) {
    const prev = L.teams[t].days.filter(d => d < day).pop();
    return prev ? Math.min(3, dayNumber(day) - dayNumber(prev) - 1) : 3;
  }

  function predict(L, src, g) {
    const p = L.params, c = p.context, side = {};
    for (const [k, t] of [['home', g.home], ['away', g.away]]) {
      const o = g[k + 'Lineup'] || {}, minutes = expectedMinutes(L, t, o), r = src.team(t);
      side[k] = {team: t, off: r.off, def: r.def, tempo: r.tempo, minutes, lineup: lineup(L, src, t, minutes),
                 rest: g[k + 'Rest'] ?? restDays(L, t, g.date)};
    }
    const eff = (a, b, sign) => {
      a.venue = g.neutral ? 0 : c.home * sign;
      a.restEffect = c.own_b2b * (a.rest === 0) + c.opp_b2b * (b.rest === 0)
        + c.own_extra_rest * (a.rest >= 2) + c.opp_extra_rest * (b.rest >= 2);
      return L.league_eff + src.level + a.off + a.lineup.off - b.def - b.lineup.def + a.venue + a.restEffect;
    };
    const {home: h, away: a} = side;
    const tempo = (h.tempo + a.tempo) / 2 + p.tempo_level + p.tempo_b2b * ((h.rest === 0) + (a.rest === 0))
      + p.tempo_extra_rest * ((h.rest >= 2) + (a.rest >= 2));
    const shift = 50 * L.drift / tempo;
    return {effHome: eff(h, a, 1) + shift, effAway: eff(a, h, -1) + shift, tempo, home: h, away: a};
  }

  /* ---- Simulation ---- */
  function random(seed) {
    return () => {
      seed = seed + 0x6D2B79F5 | 0;
      let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
      t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
      return ((t ^ t >>> 14) >>> 0) / 4294967296;
    };
  }

  function simulate(x, cov, n, seed) {
    const u = random(seed), normal = () => Math.sqrt(-2 * Math.log(1 - u())) * Math.cos(2 * Math.PI * u());
    const a = Math.sqrt(cov[0][0]), b = cov[1][0] / a, c = Math.sqrt(cov[1][1] - b * b);
    const d = cov[2][0] / a, e = (cov[2][1] - d * b) / c, f = Math.sqrt(cov[2][2] - d * d - e * e);
    const home = new Int16Array(n), away = new Int16Array(n), p = x.tempo * 5 / 48;
    const sd = v => Math.sqrt(v * x.tempo / p) * p / 100;
    const extra = (eff, v) => Math.max(Math.round(eff * p / 100 + sd(v) * normal()), 0);
    let overtime = 0;
    for (let i = 0; i < n; i++) {
      const z1 = normal(), z2 = normal(), z3 = normal();
      const poss = Math.max(x.tempo + d * z1 + e * z2 + f * z3, 70);
      let h = Math.round(Math.max(x.effHome + a * z1, 40) * poss / 100);
      let w = Math.round(Math.max(x.effAway + b * z1 + c * z2, 40) * poss / 100);
      if (h === w) overtime++;
      while (h === w) { h += extra(x.effHome, cov[0][0]); w += extra(x.effAway, cov[1][1]); }
      home[i] = h; away[i] = w;
    }
    return {home, away, n, overtime: overtime / n};
  }

  function describe(values) {
    const s = Float64Array.from(values).sort(), mean = s.reduce((a, b) => a + b, 0) / s.length;
    const q = p => s[Math.min(s.length - 1, Math.floor(p * s.length))];
    return {mean, low: q(.1), high: q(.9), sd: Math.sqrt(s.reduce((a, b) => a + (b - mean) ** 2, 0) / s.length)};
  }

  function chance(values, line) {
    let over = 0, push = 0;
    for (const v of values) { if (v > line) over++; else if (v === line) push++; }
    return {over: over / values.length, push: push / values.length, under: 1 - (over + push) / values.length};
  }

  const payout = o => o < 0 ? 100 / -o : o / 100;
  const fairOdds = p => !(p > 0 && p < 1) ? null : Math.round(p >= .5 ? -100 * p / (1 - p) : 100 * (1 - p) / p);
  const expectedValue = (win, push, odds) => win * payout(odds) - (1 - win - push);

  /* Adds an id lookup to the exported state. */
  function prepare(L) { L.byId = new Map(L.players.map(p => [p.id, p])); return L; }

  return {ROTATION_MIN, team, parseCSV, nameKey, readRatings, boxSource, dntSource, fitMinutes, roster, expectedMinutes,
          restDays, predict, simulate, describe, chance, payout, fairOdds, expectedValue, prepare};
})();
if (typeof module !== 'undefined') module.exports = NBASim;
