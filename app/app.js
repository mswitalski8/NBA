/* Page logic. The model itself is in engine.js.
   Saved data: league/state (written by `nbasim export`), files/<kind>_<date> (what has been
   loaded) and ratings/<kind>_<date> (the CSV text). */
{
const S = NBASim, $ = id => document.getElementById(id);
const esc = v => String(v).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const TEAMS = {ATL:['Atlanta','#c8102e'],BOS:['Boston','#00703c'],BKN:['Brooklyn','#2b2b2b'],CHA:['Charlotte','#00718f'],CHI:['Chicago','#b80f30'],CLE:['Cleveland','#7a0035'],DAL:['Dallas','#0053bc'],DEN:['Denver','#12284c'],DET:['Detroit','#c4102e'],GS:['Golden State','#1d428a'],HOU:['Houston','#ba0c2f'],IND:['Indiana','#0b2d62'],LAC:['LA Clippers','#0c2340'],LAL:['LA Lakers','#552583'],MEM:['Memphis','#46608f'],MIA:['Miami','#98002e'],MIL:['Milwaukee','#00471b'],MIN:['Minnesota','#236192'],NO:['New Orleans','#0c2340'],NY:['New York','#c2500a'],OKC:['Oklahoma City','#0072b0'],ORL:['Orlando','#0068b0'],PHI:['Philadelphia','#0064a8'],PHX:['Phoenix','#3b2272'],POR:['Portland','#c4262e'],SAC:['Sacramento','#5a2d81'],SA:['San Antonio','#454b50'],TOR:['Toronto','#b3112f'],UTAH:['Utah','#4b2a78'],WSH:['Washington','#0b2f5b']};
const SECOND = {ATL:'#26282a',BOS:'#7a5a24',CHI:'#26282a',CLE:'#8a6a1f',DET:'#1d42ba',HOU:'#3a3d40',MIA:'#26282a',TOR:'#4a3a5c',POR:'#26282a',DAL:'#4a5a66',DEN:'#8b2131',GS:'#8a6500',IND:'#8a6500',LAC:'#c8102e',NO:'#85714d',MIN:'#3a6b1f',OKC:'#c23b22',ORL:'#3f4a52',PHI:'#c8102e',WSH:'#c8102e',MEM:'#12173f',CHA:'#1d1160',PHX:'#b8430f',LAL:'#8a6500',SAC:'#4a5258',UTAH:'#1b1b1b',BKN:'#5d6165',SA:'#1b1b1b',MIL:'#6b5f3c',NY:'#1c4fa0'};
const KEY = 'nba-sims-1';
let ui = {day: null, game: null, source: null, sims: 10000, custom: {away: 'BOS', home: 'NY', date: '', neutral: false}, edits: {}};
try { ui = {...ui, ...JSON.parse(localStorage.getItem(KEY) || '{}')}; } catch {}
const keep = () => { try { localStorage.setItem(KEY, JSON.stringify(ui)); } catch {} };

let db, L, files = [], dnt = null, dntError = '', run = 0, slateCache = new Map();
const easternToday = () => new Intl.DateTimeFormat('en-CA', {timeZone: 'America/New_York'}).format(new Date());
const localDay = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const dayLabel = (d, o = {weekday: 'short', month: 'short', day: 'numeric'}) => new Date(d + 'T12:00:00').toLocaleDateString('en-US', o);
const daysOld = d => Math.max(0, Math.round((new Date(localDay(new Date()) + 'T12:00') - new Date(d + 'T12:00')) / 864e5));
const ago = n => n === 0 ? 'current' : n === 1 ? '1 day old' : `${n} days old`;
const signed = (v, k = 1) => { const s = Math.abs(v).toFixed(k); return Number(s) === 0 ? s : (v > 0 ? '+' : '−') + s; };
const lineText = v => v === 0 ? 'PK' : (v > 0 ? '+' : '−') + Math.abs(v);
const odds = v => v == null ? '–' : (v > 0 ? '+' : '−') + Math.abs(v);
const pct = v => (100 * v).toFixed(1) + '%';
const number = t => { t = String(t).trim().replace(/[−–]/g, '-').toLowerCase(); if (!t) return null; if (t === 'pk') return 0; if (t === 'even') return 100; const n = Number(t); return Number.isFinite(n) ? n : NaN; };

/* ---- Current game ---- */
const usingDnt = () => dnt && ui.source !== 'box';
const source = () => usingDnt() ? dnt : S.boxSource(L);
function currentGame() {
  if (ui.game !== 'custom') { const g = L.games.find(g => g.id === ui.game); if (g) return g; }
  const c = ui.custom;
  return {id: `${c.away}@${c.home}:${c.date}:${c.neutral}`, ...c, line: null};
}
const edit = g => ui.edits[g.id] ||= {date: g.date, play: {}, mins: {}, extra: {}, lines: {}, rest: {}};
const peek = g => ui.edits[g.id] || {play: {}, mins: {}, extra: {}, lines: {}, rest: {}};

function inputs(g) {
  const e = peek(g), made = {...g};
  for (const side of ['home', 'away']) {
    const t = g[side], extra = (e.extra[t] || []).filter(p => L.byId.has(p)), other = e.extra[side === 'home' ? g.away : g.home] || [];
    const out = new Set(other), fixed = new Map();
    for (const p of [...S.roster(L, t), ...extra.map(i => L.byId.get(i))]) {
      if (!(e.play[p.id] ?? p.status !== 'out')) out.add(p.id);
      else if (e.mins[p.id] != null && !out.has(p.id)) fixed.set(p.id, e.mins[p.id]);
    }
    made[side + 'Lineup'] = {out, fixed, extra};
    if (e.rest[t] != null) made[side + 'Rest'] = e.rest[t];
  }
  return made;
}
const seedOf = g => [...String(g.id)].reduce((s, c) => Math.imul(s, 31) + c.charCodeAt(0) | 0, 17) + run * 7919;
function simulate(g, n) {
  const p = S.predict(L, source(), inputs(g)), r = S.simulate(p, L.params.cov, n, seedOf(g));
  r.margin = r.home.map((h, i) => h - r.away[i]); r.total = r.home.map((h, i) => h + r.away[i]);
  return {p, r};
}

/* ---- Games list ---- */
const days = () => [...new Set(L.games.map(g => g.date))].filter(d => d >= easternToday());
function drawDays() {
  const list = days();
  if (ui.game !== 'custom') {
    if (!list.includes(ui.day)) ui.day = list[0] || null;
    if (!L.games.some(g => g.id === ui.game && g.date === ui.day)) ui.game = L.games.find(g => g.date === ui.day)?.id ?? 'custom';
  }
  const custom = ui.game === 'custom';
  $('days').innerHTML = list.slice(0, 6).map(d => `<button data-day="${esc(d)}" aria-pressed="${!custom && d === ui.day}">${esc(d === easternToday() ? 'Today' : dayLabel(d))}</button>`).join('')
    + `<button data-day="custom" aria-pressed="${custom}">Any matchup</button>`;
  $('custom').hidden = !custom; $('slate').hidden = custom;
  drawSlate();
}
function drawSlate() {
  if (ui.game === 'custom') return;
  $('slate').innerHTML = L.games.filter(g => g.date === ui.day).map(g => {
    const key = JSON.stringify([g.id, usingDnt(), peek(g)]);
    let s = slateCache.get(key);
    if (!s) {
      try { const {r} = simulate(g, 10000), m = S.describe(r.margin).mean; s = {m, a: S.describe(r.away).mean, h: S.describe(r.home).mean, w: S.chance(r.margin, 0).over}; } catch { s = {}; }
      slateCache.set(key, s);
    }
    const tip = new Date(g.tip), l = g.line, fav = s.m > 0 ? g.home : g.away;
    const market = l ? (l.spread === 0 ? 'Line PK' : `Line ${l.spread < 0 ? g.home : g.away} −${Math.abs(l.spread)}`) + `, ${l.total}` : 'No line yet';
    return `<button class="game" data-game="${g.id}" aria-pressed="${g.id === ui.game}"><span class="top soft">${tip < new Date() ? 'Started ' : ''}${esc(tip.toLocaleTimeString('en-US', {hour: 'numeric', minute: '2-digit'}))}${g.neutral ? ', neutral court' : ''}</span>
      <b>${esc(g.away)}</b><b>${s.a == null ? '–' : s.a.toFixed(0)}</b><span>${s.w == null ? '' : pct(1 - s.w)}</span><b>${esc(g.home)}</b><b>${s.h == null ? '–' : s.h.toFixed(0)}</b><span>${s.w == null ? '' : pct(s.w)}</span>
      <span class="top soft">${s.m == null ? 'Check lineups' : `Model ${esc(fav)} −${Math.abs(s.m).toFixed(1)}`}. ${esc(market)}</span></button>`;
  }).join('');
}

/* ---- Bets ---- */
const LINES = g => [['spread', `${g.home} spread`], ['total', 'Total'], ['away_total', `${g.away} points`], ['home_total', `${g.home} points`]];
const lineOf = (g, k) => { const e = peek(g).lines; return k in e ? e[k] : g.line?.[k] ?? null; };
const oddsOf = (g, k) => { const e = peek(g).lines; if (k in e) return e[k]; return g.line?.[k] ?? (k.endsWith('_ml') ? null : -110); };
function bets(g, r) {
  const rows = [], add = (key, name, win, push, group) => rows.push({key, name, win, push, group});
  const w = S.chance(r.margin, 0);
  add('away_ml', `${g.away} to win`, w.under, 0, 1); add('home_ml', `${g.home} to win`, w.over, 0);
  const sp = lineOf(g, 'spread');
  if (sp != null) { const c = S.chance(r.margin, -sp); add('away_spread_odds', `${g.away} ${lineText(-sp)}`, c.under, c.push, 1); add('home_spread_odds', `${g.home} ${lineText(sp)}`, c.over, c.push); }
  for (const [k, v, name, o] of [['total', r.total, '', ''], ['away_total', r.away, g.away + ' ', 'away_'], ['home_total', r.home, g.home + ' ', 'home_']]) {
    const x = lineOf(g, k); if (x == null) continue;
    const c = S.chance(v, x);
    add(o + 'over_odds', `${name}${name ? 'over' : 'Over'} ${x}`, c.over, c.push, 1); add(o + 'under_odds', `${name}${name ? 'under' : 'Under'} ${x}`, c.under, c.push);
  }
  return rows;
}
function drawLineFields(g) {
  $('lines').innerHTML = LINES(g).map(([k, name]) => { const v = lineOf(g, k); return `<label>${esc(name)}<input id="l-${k}" data-line="${k}" autocomplete="off" ${k === 'spread' ? '' : 'inputmode="decimal"'} value="${v == null ? '' : k === 'spread' ? lineText(v) : v}"></label>`; }).join('');
  $('book').textContent = g.line ? `Lines from ${g.line.book}, as of ${stamp(L.updated)}. Type over any line or price.` : 'No line loaded for this game. Type in the lines you see.';
  betKeys = '';
}
let betKeys = '';
function drawBets(g, r) {
  const rows = bets(g, r), keys = g.id + rows.map(b => b.key).join(), body = $('bets').tBodies[0];
  if (keys !== betKeys) {
    betKeys = keys;
    body.innerHTML = rows.map(b => { const o = oddsOf(g, b.key); return `<tr${b.group ? ' class="group"' : ''}><td></td><td><input id="o-${b.key}" data-odds="${b.key}" autocomplete="off" aria-label="Odds, ${esc(b.name)}" value="${o == null ? '' : odds(o)}"></td><td></td><td></td><td></td></tr>`; }).join('');
  }
  rows.forEach((b, i) => {
    const c = body.rows[i].cells, o = oddsOf(g, b.key), fair = S.fairOdds(b.win / (1 - b.push));
    c[0].textContent = b.name;
    c[2].innerHTML = `${pct(b.win / (1 - b.push))}<br><small class="soft">fair ${odds(fair)}</small>`;
    c[3].textContent = o == null ? '–' : pct(1 / (1 + S.payout(o)));
    const ev = o == null ? null : 100 * S.expectedValue(b.win, b.push, o);
    c[4].textContent = ev == null ? '–' : `${ev < -0.5 ? '−' : ev >= 0.5 ? '+' : ''}$${Math.abs(ev).toFixed(0)}`;
  });
}

/* ---- Lineups ---- */
const restName = n => ['Back-to-back', '1 day off', '2 or more days off', '2 or more days off'][n];
function drawLineups(g, p) {
  const e = peek(g), src = source();
  $('lineups').innerHTML = ['away', 'home'].map(side => {
    const t = g[side], mins = p?.[side].minutes, extra = e.extra[t] || [], other = e.extra[side === 'home' ? g.away : g.home] || [];
    const list = [...S.roster(L, t).filter(x => !other.includes(x.id)), ...extra.map(i => L.byId.get(i)).filter(Boolean)]
      .filter(x => x.min >= 8 || (mins?.get(x.id) || 0) >= 3 || extra.includes(x.id)).sort((a, b) => b.min - a.min);
    const auto = S.restDays(L, t, g.date);
    return `<div><h3>${esc(TEAMS[t][0])}</h3><div class="fields"><label>Rest before this game<select id="rest-${side}" data-rest="${t}"><option value="">${restName(auto)} (schedule)</option>${[0, 1, 2].map(n => `<option value="${n}"${e.rest[t] === n ? ' selected' : ''}>${restName(n)}</option>`).join('')}</select></label></div>
    <table><thead><tr><th>Playing</th><th>Minutes</th><th>Offense</th><th>Defense</th></tr></thead><tbody>${list.map(x => {
      const on = e.play[x.id] ?? x.status !== 'out', v = src.value(x.id);
      const tag = x.status === 'out' ? 'Listed out' : x.status ? 'Questionable' : '';
      return `<tr data-row="${x.id}"${on ? '' : ' class="off"'}><td><label class="row"><input type="checkbox" id="p-${x.id}" data-play="${x.id}"${on ? ' checked' : ''}><span><span class="nm">${esc(x.name)}</span>${tag ? `<span class="tag">${tag}</span>` : ''}${extra.includes(x.id) ? '<span class="tag">Added</span>' : ''}</span></label></td>
      <td><input id="m-${x.id}" data-min="${x.id}" inputmode="decimal" autocomplete="off" aria-label="Minutes, ${esc(x.name)}" value="${e.mins[x.id] ?? ''}"${on ? '' : ' disabled'}></td><td>${signed(v.off)}</td><td>${signed(v.def)}</td></tr>`;
    }).join('')}</tbody></table>
    <div class="fields"><label>Add a player<input id="add-${side}" data-add="${t}" list="names" autocomplete="off" placeholder="Name" style="width:220px"></label></div></div>`;
  }).join('') + `<datalist id="names">${L.players.filter(x => x.team && x.team !== g.home && x.team !== g.away).map(x => `<option value="${esc(x.name)}">${esc(x.team)}</option>`).join('')}</datalist>`;
}
function fillMinutes(p) {
  for (const side of ['home', 'away']) for (const [id, m] of p[side].minutes) { const f = $('m-' + id); if (f) f.placeholder = m.toFixed(1); }
  for (const f of document.querySelectorAll('[data-min]:disabled')) f.placeholder = '0';
}

/* ---- Scoreboard ---- */
function drawBoard(g, p, r) {
  const m = S.describe(r.margin), t = S.describe(r.total), w = S.chance(r.margin, 0), n = r.n;
  const near = (a, b) => { const c = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16)); return Math.hypot(...c(a).map((x, i) => x - c(b)[i])) < 90; };
  const home = TEAMS[g.home][1], away = near(home, TEAMS[g.away][1]) ? SECOND[g.away] : TEAMS[g.away][1];
  $('board').style.setProperty('--home', home); $('board').style.setProperty('--away', away);
  for (const [k, side, chance] of [['a', 'away', w.under], ['h', 'home', w.over]]) {
    $(k + '-name').textContent = TEAMS[g[side]][0];
    $(k + '-score').textContent = S.describe(r[side]).mean.toFixed(0);
    $(k + '-win').textContent = `${pct(chance)} to win`;
  }
  const W = 3, B = 15, max = W * B, counts = new Array(2 * B).fill(0);
  for (const v of r.margin) counts[v > 0 ? B + Math.min(B - 1, Math.floor((v - 1) / W)) : B - 1 - Math.min(B - 1, Math.floor((-v - 1) / W))]++;
  const top = Math.max(...counts), at = v => 50 + 50 * Math.max(-1, Math.min(1, v / max)), sp = lineOf(g, 'spread');
  $('hist').innerHTML = counts.map((c, i) => { const k = i >= B ? i - B : B - 1 - i; return `<i style="height:${100 * c / top}%" title="${i >= B ? g.home : g.away} by ${k * W + 1}${k === B - 1 ? ' or more' : ' to ' + (k * W + W)}: ${pct(c / n)}"></i>`; }).join('')
    + (sp == null ? '' : `<div class="mark${sp > 0 ? ' flip' : ''}" style="left:${at(-sp)}%"><span>Line ${sp === 0 ? 'PK' : (sp < 0 ? g.home : g.away) + ' −' + Math.abs(sp)}</span></div>`);
  $('hist').setAttribute('aria-label', `Simulated margins. The middle 80% run from ${side(m.low)} to ${side(m.high)}.`);
  $('ticks').innerHTML = [-30, -15, 15, 30].map(v => `<span style="left:${at(v)}%">by ${Math.abs(v)}</span>`).join('') + '<span style="left:50%">even</span>';
  function side(v) { return `${v > 0 ? g.home : g.away} by ${Math.abs(Math.round(v))}`; }
  $('headline').innerHTML = `<strong>${esc(m.mean > 0 ? g.home : g.away)} by ${Math.abs(m.mean).toFixed(1)}, total ${t.mean.toFixed(1)}.</strong> In 8 of 10 sims the result falls between ${esc(side(m.low))} and ${esc(side(m.high))}, and the total between ${t.low} and ${t.high}. Overtime in ${pct(r.overtime)}.`;
}
function drawWhy(g, p) {
  const shift = 50 * L.drift / p.tempo, a = p.away, h = p.home, two = f => [f(a, h), f(h, a)];
  const rows = [['League average', two(() => L.league_eff + source().level), 1], ['Own offense', two(x => x.off)], ["Opponent's defense", two((x, y) => -y.def)], ['Own lineup today', two(x => x.lineup.off)], ["Opponent's lineup today", two((x, y) => -y.lineup.def)], ['Home court', two(x => x.venue)], ['Rest', two(x => x.restEffect)], ['Scoring trend this season', [shift, shift]]];
  $('why').tHead.innerHTML = `<tr><th></th><th>${esc(TEAMS[g.away][0])}</th><th>${esc(TEAMS[g.home][0])}</th></tr>`;
  $('why').tBodies[0].innerHTML = rows.map(([n, v, plain]) => `<tr><td>${n}</td>${v.map(x => `<td>${plain ? x.toFixed(1) : signed(x)}</td>`).join('')}</tr>`).join('')
    + `<tr class="sum"><td>Points per 100 possessions</td><td>${p.effAway.toFixed(1)}</td><td>${p.effHome.toFixed(1)}</td></tr><tr><td>Possessions</td><td>${p.tempo.toFixed(1)}</td><td>${p.tempo.toFixed(1)}</td></tr>`;
}

/* ---- Update ---- */
let shown = null;
function update(rebuild) {
  keep();
  const g = currentGame();
  let made, problem = '';
  try {
    if (g.home === g.away) throw Error('Pick two different teams.');
    made = simulate(g, ui.sims);
  } catch (e) { problem = e.message; }
  $('problem').hidden = !problem; $('problem').textContent = problem;
  $('board').hidden = !made;
  if (g.home === g.away) { $('result').hidden = true; shown = null; return; }
  $('result').hidden = false;
  if (rebuild || shown !== g.id) { shown = g.id; drawLineFields(g); drawLineups(g, made?.p); }
  $('reset').disabled = !ui.edits[g.id];
  if (!made) return;
  drawBoard(g, made.p, made.r); drawBets(g, made.r); drawWhy(g, made.p); fillMinutes(made.p);
}
const all = () => { drawTop(); drawDays(); update(true); };
const stamp = iso => new Date(iso).toLocaleString('en-US', {weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'});
function drawTop() {
  for (const b of $('source').children) { b.setAttribute('aria-pressed', (b.dataset.v === 'dnt') === Boolean(usingDnt())); b.disabled = b.dataset.v === 'dnt' && !dnt; }
  const age = dnt && Math.max(daysOld(dnt.teamDate), daysOld(dnt.epmDate));
  $('fresh').textContent = `Results through ${dayLabel(L.through)}. Injuries and lines from ${stamp(L.updated)}. `
    + (usingDnt() ? `Team ratings ${dayLabel(dnt.teamDate, {month: 'short', day: 'numeric'})}, player EPM ${dayLabel(dnt.epmDate, {month: 'short', day: 'numeric'})}.` : 'Box-score ratings.');
  const alerts = [];
  if (dntError) alerts.push(dntError);
  if (usingDnt() && age > 2) alerts.push(`Your DunksAndThrees files are ${age} days old. Download new ones and add them at the bottom of this page.`);
  if (!dnt && !dntError) alerts.push('No DunksAndThrees ratings are loaded, so this uses box-score ratings. Add both files at the bottom of this page.');
  const hours = (Date.now() - new Date(L.updated)) / 36e5;
  if (hours > 30) alerts.push(`Games, injuries and lines were last refreshed ${Math.round(hours / 24)} ${Math.round(hours / 24) === 1 ? 'day' : 'days'} ago, so recent results are missing.`);
  $('alerts').innerHTML = alerts.map(a => `<p class="warn">${esc(a)}</p>`).join('');
}

/* ---- Ratings files ---- */
async function loadDnt() {
  dnt = null; dntError = '';
  const newest = k => files.filter(f => f.kind === k).sort((a, b) => a.date < b.date ? 1 : -1)[0], t = newest('teams'), e = newest('epm');
  if (t && e) {
    try {
      const [a, b] = await Promise.all([t, e].map(f => db.doc('ratings/' + f.id).get()));
      if (!a.exists || !b.exists) throw Error('a saved file is missing');
      dnt = {...S.dntSource(L, S.readRatings(a.data().csv), S.readRatings(b.data().csv)), teamDate: t.date, epmDate: e.date};
    } catch (x) { dntError = `The DunksAndThrees ratings could not be loaded (${x.message}). Using box-score ratings.`; }
  } else if (t || e) dntError = `Only the ${t ? 'team ratings' : 'EPM'} file is loaded. Add the ${t ? 'EPM' : 'team ratings'} file too. Using box-score ratings until then.`;
  slateCache.clear();
  $('files').hidden = !files.length;
  $('files').tBodies[0].innerHTML = [...files].sort((a, b) => a.date < b.date ? 1 : a.date > b.date ? -1 : a.kind < b.kind ? 1 : -1)
    .map(f => `<tr><td>${f.kind === 'teams' ? 'Team ratings' : 'Player EPM'}</td><td>${esc(dayLabel(f.date, {month: 'short', day: 'numeric'}))}<br><small class="soft">${ago(daysOld(f.date))}</small></td><td>${esc(new Date(f.added).toLocaleDateString('en-US', {month: 'short', day: 'numeric'}))}</td><td><button data-del="${esc(f.id)}">Remove</button></td></tr>`).join('');
  const miss = (dnt?.unmatched || []).filter(x => x.mpg >= S.ROTATION_MIN);
  $('unmatched').textContent = miss.length ? `In the EPM file but without a box score this season, so not used: ${miss.map(x => x.name).join(', ')}.` : '';
}
async function addFiles(list) {
  const say = [];
  $('filemsg').textContent = 'Reading files…';
  for (const f of list) {
    try {
      const csv = await f.text(), r = S.readRatings(csv);
      if (r.season && r.season < L.season) throw Error(`This file is from the ${r.season - 1}-${String(r.season).slice(2)} season`);
      // The EPM file has no date inside, so use the date it was downloaded.
      const date = r.date || localDay(new Date(f.lastModified)), id = `${r.kind}_${date}`, meta = {id, kind: r.kind, date, added: new Date().toISOString()};
      await db.doc('ratings/' + id).set({csv}); await db.doc('files/' + id).set(meta);
      files = [...files.filter(x => x.id !== id), meta];
      say.push(`Added ${r.kind === 'teams' ? 'team ratings' : 'player EPM'} for ${dayLabel(date)}.`);
    } catch (e) { say.push(`${f.name} was not added: ${e.message}.`); }
  }
  $('pick').value = '';
  await loadDnt(); if (dnt) ui.source = 'dnt';
  $('filemsg').textContent = say.join(' ');
  all();
}

/* ---- Events ---- */
const resim = () => { update(); drawSlate(); };
$('source').onclick = e => { const v = e.target.dataset.v; if (v) { ui.source = v; all(); } };
$('days').onclick = e => { const d = e.target.dataset.day; if (!d) return; if (d === 'custom') ui.game = 'custom'; else { ui.day = d; ui.game = L.games.find(g => g.date === d).id; } drawDays(); update(); };
$('slate').onclick = e => { const b = e.target.closest('[data-game]'); if (!b) return; ui.game = Number(b.dataset.game); for (const x of $('slate').children) x.setAttribute('aria-pressed', x === b); update(); $('board').scrollIntoView({block: 'nearest', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'}); };
$('custom').onchange = () => { ui.custom = {away: $('c-away').value, home: $('c-home').value, date: $('c-date').value || easternToday(), neutral: $('c-neutral').checked}; update(); };
$('again').onclick = () => { run++; slateCache.clear(); resim(); };
$('sims').onchange = e => { ui.sims = Number(e.target.value); update(); };
$('reset').onclick = () => { delete ui.edits[currentGame().id]; update(true); drawSlate(); };
const bad = (f, yes) => f.setAttribute('aria-invalid', yes);
$('result').addEventListener('change', e => {
  const f = e.target, d = f.dataset, g = currentGame();
  if (d.line || d.odds) {
    const v = number(f.value), wrong = Number.isNaN(v) || (d.odds && v != null && Math.abs(v) < 100);
    bad(f, wrong); f.setCustomValidity(wrong ? (d.odds ? 'Use American odds, such as −110 or +150' : 'Enter a number') : '');
    if (wrong) { f.reportValidity(); return; }
    edit(g).lines[d.line || d.odds] = v;
    if (v != null) f.value = d.odds ? odds(v) : d.line === 'spread' ? lineText(v) : v;
    if (d.line) betKeys = '';
    update();
  } else if (d.play) {
    edit(g).play[d.play] = f.checked; if (!f.checked) { delete edit(g).mins[d.play]; $('m-' + d.play).value = ''; }
    f.closest('tr').classList.toggle('off', !f.checked); $('m-' + d.play).disabled = !f.checked; resim();
  } else if (d.min) {
    const v = number(f.value), wrong = Number.isNaN(v) || v < 0 || v > 48;
    f.setCustomValidity(wrong ? 'Enter minutes from 0 to 48' : ''); if (wrong) { f.reportValidity(); return; }
    if (v == null) delete edit(g).mins[d.min]; else edit(g).mins[d.min] = v;
    resim();
  } else if (d.rest) { if (f.value === '') delete edit(g).rest[d.rest]; else edit(g).rest[d.rest] = Number(f.value); resim(); }
  else if (d.add) {
    const p = L.players.find(x => x.team && S.nameKey(x.name) === S.nameKey(f.value) && x.team !== g.home && x.team !== g.away);
    if (!p) { f.setCustomValidity(f.value ? 'Pick a player from the list' : ''); f.reportValidity(); return; }
    const x = edit(g).extra; if (!(x[d.add] || []).includes(p.id)) x[d.add] = [...(x[d.add] || []), p.id]; edit(g).play[p.id] = true;
    update(true); drawSlate();
  }
});
$('result').addEventListener('input', e => e.target.setCustomValidity?.(''));
$('pick').onchange = e => addFiles([...e.target.files]);
for (const t of ['dragover', 'dragleave', 'drop']) $('drop').addEventListener(t, e => { e.preventDefault(); $('drop').classList.toggle('over', t === 'dragover'); if (t === 'drop') addFiles([...e.dataTransfer.files]); });
$('files').onclick = async e => {
  const b = e.target.closest('[data-del]'); if (!b) return;
  if (!b.dataset.sure) { b.dataset.sure = 1; b.textContent = 'Remove for good?'; return; }
  b.disabled = true;
  try { await db.doc('files/' + b.dataset.del).delete(); await db.doc('ratings/' + b.dataset.del).delete(); files = files.filter(f => f.id !== b.dataset.del); $('filemsg').textContent = 'File removed.'; }
  catch (x) { $('filemsg').textContent = `The file could not be removed: ${x.message}`; }
  await loadDnt(); all();
};

/* ---- Start ---- */
function open(state) {
  L = S.prepare(structuredClone(state));
  for (const [k, e] of Object.entries(ui.edits)) if (e.date < easternToday()) delete ui.edits[k];
}
(async () => {
  const slow = setTimeout(() => { if (!L) $('fresh').textContent = 'Still loading. If this stays, sign in to Claude and reload the page.'; }, 10000);
  try {
    db = await window.claude?.use('db');
    if (!db) throw Error('sign in to Claude as the owner of this page to see it');
    const [state, list] = await Promise.all([db.doc('league/state').get(), db.collection('files').get()]);
    if (!state.exists) throw Error('no games have been loaded yet');
    files = list.docs.map(d => d.data());
    open(state.data()); await loadDnt();
    ui.custom.date ||= easternToday();
    const options = Object.entries(TEAMS).map(([k, [n]]) => `<option value="${k}">${n}</option>`).join('');
    $('c-away').innerHTML = $('c-home').innerHTML = options;
    $('c-away').value = ui.custom.away; $('c-home').value = ui.custom.home; $('c-date').value = ui.custom.date; $('c-neutral').checked = ui.custom.neutral;
    $('sims').value = ui.sims; $('app').hidden = false; all();
    // A refresh saved while the page is open shows up without a reload.
    db.doc('league/state').onSnapshot(async s => { if (s.exists && s.data().updated !== L.updated) { open(s.data()); await loadDnt(); all(); } }, () => {});
  } catch (e) { $('fresh').textContent = `The app could not load: ${e.message}.`; }
  clearTimeout(slow);
})();
}
