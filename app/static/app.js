/* Sunken Vault — client.
 *
 * Every symbol, stat and rule shown to the player is read from the server
 * (`GET /bestiary`, and the per-turn state payload) rather than hardcoded, so
 * the UI cannot drift from the engine. The one exception is prose: the engine
 * has no description field for anything, so flavour text lives in DESCRIPTIONS
 * below and is clearly ours, not the engine's.
 */

'use strict';

const $ = (id) => document.getElementById(id);
const call = async (path, options) => {
  // Resolved against <base href>, so an nginx prefix applies automatically.
  const res = await fetch(new URL(path, document.baseURI), options);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    // FastAPI returns a LIST of objects for 422s; `detail` alone renders as
    // "[object Object]".
    const d = body.detail;
    throw new Error(
      typeof d === 'string' ? d :
      Array.isArray(d) ? d.map((e) => e.msg || JSON.stringify(e)).join('; ') :
      res.statusText
    );
  }
  return body;
};

const esc = (s) => String(s).replace(/[<>&"]/g, (c) =>
  ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;' }[c]));

/* ------------------------------------------------------------------ state */
let game = null;         // latest server payload
let bestiary = null;     // GET /bestiary, fetched once
let busy = false;
let seenKinds = new Set(JSON.parse(localStorage.getItem('sv.seen') || '[]'));
let logFilter = 'all';
let lastHp = null;
let tutorialStep = 0;
let hi = null;             // map cell highlighted by a hovered threat row

/* --------------------------------------------------------------- keybinds */
const KEYS = {
  ArrowUp: 'n', ArrowDown: 's', ArrowLeft: 'w', ArrowRight: 'e',
  w: 'n', s: 's', a: 'w', d: 'e',
  k: 'n', j: 's', h: 'w', l: 'e',
  y: 'nw', u: 'ne', b: 'sw', n: 'se',
  '.': 'wait', q: 'quaff', '>': 'descend',
};

/* --------------------------------------------------- terrain & item glyphs
 * Monster glyphs come from /bestiary; these are the fixed map furniture.
 * Each entry: css class, label, and the explanation a newcomer needs. */
const TERRAIN = {
  '@': ['you', 'You', 'The delver you control. Always drawn on top, so it hides whatever you are standing on.'],
  '#': ['v-wall', 'Wall', 'Solid rock. Blocks movement and blocks line of sight.'],
  '.': ['v-floor', 'Floor', 'Walkable ground. Corridors and rooms look the same.'],
  '>': ['stairs', 'Stairs down', 'Descend here to reach the next floor. There is no way back up.'],
  '!': ['potion', 'Healing potion', 'Walk over it to pick it up. Drink it later to restore health.'],
  '$': ['gold', 'Gold', 'Picked up automatically. Counts towards your score.'],
  '*': ['shard', 'The Sunken Shard', 'Your goal. It lies on the deepest floor. Reaching it wins the run.'],
};

/* Flavour we author — the engine stores no descriptions, only names. */
const DESCRIPTIONS = {
  rat: 'Weak and quick to die. Dangerous only in numbers or when you are already hurt.',
  goblin: 'Hits meaningfully harder than a rat. Common on every floor.',
  skeleton: 'Armoured enough to shrug off part of each blow. Appears from floor 3.',
  ogre: 'Slow to kill and hits hard. From floor 5 these set the pace of a run.',
  wraith: 'Heavy damage through most defences. From floor 6.',
  dragon: 'Guards the deepest floor. Expect to need full health and a potion in reserve.',
};

/* --------------------------------------------------------------- the map */
function cls(ch, lit) {
  if (ch === ' ') return 'unknown';
  if (ch === '@') return 'you';
  if (ch === '#') return lit === 'v' ? 'v-wall' : 'm-wall';
  if (ch === '.') return lit === 'v' ? 'v-floor' : 'm-floor';
  if (ch === '>') return 'stairs';
  if (ch === '$') return 'gold';
  if (ch === '!') return 'potion';
  if (ch === '*') return 'shard';
  if (monsterByGlyph(ch)) return lit === 'v' ? 'mob' : 'mob m';
  return 'unknown';   // explicit default; never style an unknown char as a monster
}

function monsterByGlyph(ch) {
  return bestiary ? bestiary.monsters.find((m) => m.glyph === ch) : null;
}

function drawMap(state) {
  let html = '';
  for (let y = 0; y < state.height; y++) {
    const row = state.tiles[y], lit = state.light[y];
    let run = '', runCls = null;
    for (let x = 0; x < row.length; x++) {
      // A hovered threat gets its own span so the run-length encoding below
      // does not swallow it into a neighbouring run.
      let c = cls(row[x], lit[x]);
      if (hi && hi.x === x && hi.y === y) c += ' cell-hi';
      if (c !== runCls) {
        if (runCls !== null) html += `<span class="${runCls}">${run}</span>`;
        run = ''; runCls = c;
      }
      run += esc(row[x]);
    }
    html += `<span class="${runCls}">${run}</span>\n`;
  }
  $('map').innerHTML = html;
  fitMap();
}

/* Size the glyphs to the container, not the viewport.
 * The old rule capped font-size at 17px via clamp(9px, 1.65vw, 17px), so past
 * a ~1030px viewport the map stopped growing while its column kept widening —
 * which is why it looked small inside a large box. Measure one glyph's real
 * advance (it is not reliably 0.6em across fonts) and take whichever of the
 * width and height fits is smaller, so the map never forces page scroll. */
function fitMap() {
  if (!game) return;
  const pre = $('map'), box = $('map-scroll');
  if (!box.clientWidth) return;

  const probe = document.createElement('span');
  const cs = getComputedStyle(pre);
  // letter-spacing computes to px at the element's *current* size. Copying
  // that px value onto a 100px probe would under-count the tracking by the
  // size ratio, so the map came out a few percent wider than its box.
  // Re-express it in em first, which does scale with the probe.
  const lsEm = (parseFloat(cs.letterSpacing) || 0) / (parseFloat(cs.fontSize) || 16);
  probe.style.cssText =
    `position:absolute;visibility:hidden;white-space:pre;font:${cs.font};` +
    `letter-spacing:${lsEm}em;font-size:100px`;
  probe.textContent = '#'.repeat(20);
  document.body.appendChild(probe);
  const emPerChar = probe.getBoundingClientRect().width / 20 / 100;
  probe.remove();
  if (!emPerChar) return;

  const lineRatio = 1.06;
  const byWidth = box.clientWidth / (game.width * emPerChar);
  // Leave room for the panels above and below rather than filling the viewport.
  // clientHeight, not innerHeight: innerHeight is the *visual* viewport, which
  // grows when the browser shrinks the page scale to fit overflowing content.
  // Reading it here is a feedback loop — a map one pixel too wide shrinks the
  // scale, which inflates innerHeight, which picks a larger font, which
  // overflows further. On a 390px phone that settled at an 80px glyph.
  const byHeight = (document.documentElement.clientHeight * 0.66) / (game.height * lineRatio);
  pre.style.fontSize = `${Math.max(7, Math.min(byWidth, byHeight))}px`;
}

/* ------------------------------------------------------------- objective */
function drawObjective(state) {
  const d = state.depth, max = state.max_depth;
  $('obj-main').textContent = `Reach floor ${max} and take the Shard`;
  $('obj-task').textContent =
    state.status === 'won' ? 'Done — you hold the Shard.'
    : state.status === 'dead' ? 'This run is over.'
    : d === max ? 'Find the Shard (*) on this floor.'
    : state.on_stairs ? 'You are standing on the stairs — descend.'
    : `Explore floor ${d} and find the stairs down (>).`;
  $('obj-depth').textContent = `Floor ${d} of ${max}`;
  $('pips').innerHTML = Array.from({ length: max }, (_, i) =>
    `<div class="pip ${i + 1 < d ? 'done' : i + 1 === d ? 'here' : ''}" title="Floor ${i + 1}"></div>`
  ).join('');
}

/* --------------------------------------------------------------- threats */
const DIRS = [['N',0,-1],['NE',1,-1],['E',1,0],['SE',1,1],['S',0,1],['SW',-1,1],['W',-1,0],['NW',-1,-1]];

function bearing(dx, dy) {
  if (!dx && !dy) return 'here';
  let best = null, bestDot = -Infinity;
  const len = Math.hypot(dx, dy);
  for (const [name, ux, uy] of DIRS) {
    const ul = Math.hypot(ux, uy);
    const dot = (dx * ux + dy * uy) / (len * ul);
    if (dot > bestDot) { bestDot = dot; best = name; }
  }
  return best;
}

/* An honest estimate, not a prediction: engine damage is
 * max(1, attack + randint(0..spread) - defense), so we show the average. */
function threatLevel(m, p) {
  const toYou = Math.max(1, m.attack + 1 - p.defense);
  const toIt = Math.max(1, p.attack + 1.5 - m.defense);
  const turnsYouSurvive = Math.ceil(p.hp / toYou);
  const turnsToKillIt = Math.ceil(m.hp / toIt);
  const level = turnsYouSurvive <= turnsToKillIt ? 'high'
    : turnsYouSurvive <= turnsToKillIt * 2.5 ? 'medium' : 'low';
  return { toYou, turnsToKillIt, turnsYouSurvive, level };
}

function drawThreats(state) {
  const el = $('threats'), p = state.player;
  const mobs = state.visible_monsters;
  if (!mobs.length) {
    el.innerHTML = '<div class="none">Nothing in sight. Monsters vanish from this list the moment they leave your view — that does not mean they are gone.</div>';
    $('threat-count').textContent = '';
    return;
  }
  let adjacent = 0;
  el.innerHTML = mobs.map((m) => {
    const dx = m.x - p.x, dy = m.y - p.y;
    const dist = Math.max(Math.abs(dx), Math.abs(dy));
    if (dist <= 1) adjacent++;
    const t = threatLevel(m, p);
    const spec = monsterByGlyph(m.glyph) || {};
    const tip = `${m.name} — ${DESCRIPTIONS[m.key] || ''} `
      + `Attack ${m.attack}, defence ${m.defense}, worth ${m.xp} XP. `
      + `Hits you for about ${t.toYou} a turn; roughly ${t.turnsToKillIt} of your blows to kill.`
      + (spec.min_depth ? ` First appears on floor ${spec.min_depth}.` : '');
    return `<div class="threat ${m.awake ? '' : 'asleep'}" data-x="${m.x}" data-y="${m.y}" title="${esc(tip)}">
      <span class="g mob">${esc(m.glyph)}</span>
      <span>
        <span class="nm">${esc(m.name)}</span>
        ${dist <= 1 ? '<span class="badge adjacent">adjacent</span>'
          : `<span class="meta">${dist} tiles ${bearing(dx, dy)}</span>`}
        ${m.awake ? '' : '<span class="badge asleep">asleep</span>'}
        <span class="meta danger-${t.level}">· ${t.level} threat</span>
      </span>
      <span class="hpwrap">
        <span class="meta">${m.hp}/${m.max_hp}</span>
        <span class="bar hp"><i style="width:${(100 * m.hp) / m.max_hp}%"></i></span>
      </span>
    </div>`;
  }).join('');
  $('threat-count').textContent = `${mobs.length}${adjacent ? ` · ${adjacent} adjacent` : ''}`;

  el.querySelectorAll('.threat').forEach((row) => {
    row.addEventListener('mouseenter', () => highlight(+row.dataset.x, +row.dataset.y));
    row.addEventListener('mouseleave', () => highlight(null));
  });
}

/* Which map cell a hovered threat row points at; drawMap reads this. */
function highlight(x, y) {
  hi = x === null ? null : { x, y };
  if (game) drawMap(game);
}

/* ------------------------------------------------------------------- log */
const ICONS = {
  player_hit: '⚔', monster_hit: '✸', kill: '☠', level_up: '★', loot: '◆',
  heal: '✚', descend: '▼', win: '✦', death: '☠', blocked: '▪', wait: '·',
  start: '›', other: '·', error: '!',
};
const GROUP = {
  combat: ['player_hit', 'monster_hit', 'kill', 'death'],
  gains: ['loot', 'heal', 'level_up', 'win'],
};

function drawLog(state) {
  const events = state.events && state.events.length
    ? state.events
    : state.messages.map((text) => ({ kind: 'other', text }));
  const shown = events.filter((e) =>
    logFilter === 'all' ? true : (GROUP[logFilter] || []).includes(e.kind));
  const log = $('log');
  log.innerHTML = shown.map((e) => {
    const k = e.kind || 'other';
    return `<div class="line k-${esc(k)}"><span class="ic">${ICONS[k] || '·'}</span><span>${esc(e.text)}</span></div>`;
  }).join('') || '<div class="line k-other">Nothing of that kind yet.</div>';
  log.scrollTop = log.scrollHeight;
}

function logError(message) {
  const log = $('log');
  log.insertAdjacentHTML('beforeend',
    `<div class="line k-error"><span class="ic">!</span><span>${esc(message)}</span></div>`);
  log.scrollTop = log.scrollHeight;
}

/* ----------------------------------------------------------------- draw */
function draw(state) {
  const prev = game;
  game = state;
  const p = state.player;

  drawMap(state);
  drawObjective(state);
  drawThreats(state);
  drawLog(state);

  $('hp').textContent = `${p.hp} / ${p.max_hp}`;
  $('hpbar').style.width = `${(100 * p.hp) / p.max_hp}%`;
  $('xp').textContent = `${p.xp} / ${p.xp_to_next}`;
  $('xpbar').style.width = `${(100 * p.xp) / p.xp_to_next}%`;
  $('lvl').textContent = p.level;
  $('atk').textContent = p.attack;
  $('def').textContent = p.defense;
  $('pot').textContent = p.potions;
  $('gold').textContent = p.gold;
  $('turn').textContent = state.turn;
  $('score').textContent = state.score;

  // Danger states, derived in the UI — the engine has no "low health" concept.
  const frac = p.hp / p.max_hp;
  const hpBar = $('hpbar').parentElement;
  hpBar.classList.toggle('low', frac <= 0.34 && state.status === 'playing');
  document.body.classList.toggle('danger', frac <= 0.25 && state.status === 'playing');
  if (lastHp !== null && p.hp < lastHp) {
    hpBar.classList.remove('flash');
    void hpBar.offsetWidth;          // restart the animation
    hpBar.classList.add('flash');
  }
  lastHp = p.hp;

  // Remember creatures for the encyclopedia.
  let learned = false;
  state.visible_monsters.forEach((m) => {
    if (!seenKinds.has(m.key)) { seenKinds.add(m.key); learned = true; }
  });
  if (learned) localStorage.setItem('sv.seen', JSON.stringify([...seenKinds]));

  $('quaff').disabled = state.status !== 'playing' || p.potions <= 0 || p.hp >= p.max_hp;
  $('descend').disabled = state.status !== 'playing' || !state.on_stairs;
  document.querySelectorAll('.pad [data-act]').forEach((b) => {
    b.disabled = state.status !== 'playing';
  });

  const banner = $('banner');
  banner.className = state.status === 'playing' ? '' : `banner ${state.status}`;
  banner.textContent = state.status === 'won'
    ? `You took the Shard on floor ${state.depth} — score ${state.score}`
    : state.status === 'dead'
      ? `You died on floor ${state.depth} — score ${state.score}`
      : '';

  if (prev && prev.status === 'playing' && state.status !== 'playing') showOutcome(state);
  $('seed').value = state.seed;
}

/* --------------------------------------------------------------- outcome */
function showOutcome(state) {
  const p = state.player;
  const won = state.status === 'won';
  const cause = state.killed_by
    ? `A ${esc(state.killed_by)} struck the final blow on floor ${state.depth}.`
    : `You fell on floor ${state.depth}.`;
  $('outcome-title').textContent = won ? 'The Shard is yours' : 'You died';
  $('outcome-body').innerHTML = `
    <p>${won ? `You reached floor ${state.depth} and took the Sunken Shard.` : cause}</p>
    <h4>This run</h4>
    <div class="stat"><span>Floors reached</span><span>${state.depth} of ${state.max_depth}</span></div>
    <div class="stat"><span>Turns survived</span><span>${state.turn}</span></div>
    <div class="stat"><span>Monsters killed</span><span>${p.kills}</span></div>
    <div class="stat"><span>Gold collected</span><span>${p.gold}</span></div>
    <div class="stat"><span>Level reached</span><span>${p.level}</span></div>
    <div class="stat"><span>Potions left</span><span>${p.potions}</span></div>
    <div class="stat"><span>Final score</span><span>${state.score}</span></div>
    ${won ? '' : `<h4>For next time</h4><p>${advice(state)}</p>`}`;
  open$('outcome');
}

function advice(state) {
  const p = state.player;
  if (p.potions > 0) return `You died holding ${p.potions} unused potion${p.potions > 1 ? 's' : ''}. Drink at around half health, not as a last resort — a potion restores up to 18 HP and takes a full turn, during which everything adjacent still hits you.`;
  if (state.depth >= 6) return 'The deepest floors spawn wraiths and the cave dragon. Arrive with full health and at least one potion, and retreat along a corridor so only one creature can reach you at a time.';
  return 'Fight in corridors rather than open rooms, so you face one creature at a time. Resting is not possible — only potions restore health, so pick up every one you pass.';
}

/* --------------------------------------------------- legend & help sheets */
function buildLegend() {
  const rows = Object.entries(TERRAIN).map(([ch, [c, label, why]]) =>
    `<div class="row"><span class="sym ${c}">${esc(ch)}</span>
      <span class="what"><b>${esc(label)}</b><span>${esc(why)}</span></span></div>`);
  const mobs = (bestiary ? bestiary.monsters : []).map((m) =>
    `<div class="row"><span class="sym mob">${esc(m.glyph)}</span>
      <span class="what"><b>${esc(m.name)}</b><span>${m.hp} HP · attack ${m.attack} · defence ${m.defense} · ${m.xp} XP${m.min_depth > 1 ? ` · floor ${m.min_depth}+` : ''}${seenKinds.has(m.key) ? '' : ' · not yet encountered'}</span></span></div>`);
  $('legend-terrain').innerHTML = rows.join('');
  $('legend-mobs').innerHTML = mobs.join('');
  // Straight from the engine constant, so the help text cannot drift if the
  // sight radius is ever retuned.
  if (game) $('fog-radius').textContent = game.sight_radius;
}

/* ------------------------------------------------------------- overlays */
function open$(id) { $(id).setAttribute('open', ''); $(id).querySelector('button').focus(); }
function close$(id) { $(id).removeAttribute('open'); }

/* ------------------------------------------------------------- tutorial */
const TUTORIAL = [
  ['What you are doing', 'You are <b>@</b>, somewhere in a dungeon eight floors deep. The Sunken Shard lies on the deepest floor. Take it and you win.<br><br>There is no way back up, and no way to rest — once you descend, the only direction is further down.'],
  ['Reading the map', 'The map is drawn with characters. <b>#</b> is wall, <b>.</b> is floor you can walk on, <b>&gt;</b> is the stairs down.<br><br>Letters are creatures: <b>r</b> a giant rat, <b>g</b> a goblin, and worse further down. The full list is in <b>Legend</b>, which you can open at any time.'],
  ['Moving and fighting', 'Use the <b>arrow keys</b>, <b>WASD</b>, or the on-screen pad. <b>Y U B N</b> move diagonally.<br><br>There is no attack button: <b>walking into a creature attacks it</b>. Each attack takes one turn, and everything next to you attacks back in that same turn.'],
  ['Fog of war', 'You only see what is in line of sight, about 8 tiles. Walls block it.<br><br>Explored ground you cannot currently see is drawn <b>dimmed</b> — that is memory, not sight. Creatures are <b>only</b> drawn while you can actually see them, so an empty-looking corridor may not be empty.'],
  ['Staying alive', 'Walking over a potion (<b>!</b>) or gold (<b>$</b>) picks it up automatically. Potions are not used on pickup — press <b>Q</b> to drink one, which restores up to 18 health and <b>costs a turn</b>.<br><br>If your health reaches zero the run ends immediately. There are no extra lives and no saves.'],
  ['Going deeper', 'Find the stairs <b>&gt;</b> and press <b>&gt;</b> (or the Descend button) while standing on them.<br><br>Deeper floors spawn more, and nastier, creatures. Your character does not heal on the way down, so arrive in good shape.'],
];

function drawTutorial() {
  $('tut-steps').innerHTML = TUTORIAL.map(([h, body], i) =>
    `<div class="step" ${i === tutorialStep ? 'data-on' : ''}>
       <h4>Step ${i + 1} of ${TUTORIAL.length}</h4><h3>${h}</h3><p>${body}</p></div>`).join('');
  $('tut-dots').innerHTML = TUTORIAL.map((_, i) =>
    `<div class="dot ${i === tutorialStep ? 'on' : ''}"></div>`).join('');
  $('tut-prev').disabled = tutorialStep === 0;
  $('tut-next').textContent = tutorialStep === TUTORIAL.length - 1 ? 'Start playing' : 'Next';
}

function finishTutorial() {
  localStorage.setItem('sv.tutorial', 'done');
  close$('tutorial');
}

/* ----------------------------------------------------------------- play */
async function newGame() {
  const raw = $('seed').value.trim();
  const seed = raw === '' ? null : Number(raw);
  if (raw !== '' && !Number.isInteger(seed)) { logError('Seed must be a whole number.'); return; }
  close$('outcome');
  lastHp = null;
  try {
    draw(await call('games', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ seed: Number.isInteger(seed) ? seed : null }),
    }));
  } catch (err) { logError(err.message); }
}

async function act(action) {
  if (!game || busy) return;
  if (game.status !== 'playing') { logError('This run is over — start a new run.'); return; }
  busy = true;
  try {
    draw(await call(`games/${game.id}/actions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action }),
    }));
  } catch (err) {
    logError(err.message);
  } finally {
    busy = false;
  }
}

/* ----------------------------------------------------------------- wire */
document.addEventListener('keydown', (e) => {
  if (e.target.tagName === 'INPUT') return;
  if (e.key === 'Escape') {
    ['outcome', 'help', 'tutorial'].forEach(close$);
    return;
  }
  if (document.querySelector('.overlay[open]')) return;
  if (e.key === '?') { openHelp(); return; }
  const action = KEYS[e.key] ?? KEYS[e.key.toLowerCase()];
  if (action) { e.preventDefault(); act(action); }
});

function openHelp() { buildLegend(); open$('help'); }

document.querySelectorAll('[data-act]').forEach((btn) =>
  btn.addEventListener('click', () => act(btn.dataset.act)));
document.querySelectorAll('[data-close]').forEach((btn) =>
  btn.addEventListener('click', () => close$(btn.dataset.close)));
$('new').addEventListener('click', newGame);
$('again').addEventListener('click', newGame);
$('help-btn').addEventListener('click', openHelp);
$('tut-btn').addEventListener('click', () => { tutorialStep = 0; drawTutorial(); open$('tutorial'); });
$('seed').addEventListener('keydown', (e) => { if (e.key === 'Enter') newGame(); });
$('tut-prev').addEventListener('click', () => { tutorialStep--; drawTutorial(); });
$('tut-next').addEventListener('click', () => {
  if (tutorialStep === TUTORIAL.length - 1) finishTutorial();
  else { tutorialStep++; drawTutorial(); }
});
$('tut-skip').addEventListener('click', finishTutorial);
document.querySelectorAll('.filters button').forEach((b) =>
  b.addEventListener('click', () => {
    logFilter = b.dataset.filter;
    document.querySelectorAll('.filters button').forEach((o) =>
      o.setAttribute('aria-pressed', String(o === b)));
    if (game) drawLog(game);
  }));

let resizeTimer;
window.addEventListener('resize', () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(fitMap, 80);
});
new ResizeObserver(() => fitMap()).observe($('map-scroll'));

/* ----------------------------------------------------------------- boot */
(async function boot() {
  try { bestiary = await call('bestiary'); } catch { /* legend degrades, game works */ }
  await newGame();
  if (localStorage.getItem('sv.tutorial') !== 'done') { drawTutorial(); open$('tutorial'); }
})();
