'use strict';
const $ = (id) => document.getElementById(id);
const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const el = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const api = async (path, body) => {
  const r = await fetch(path, body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const d = await r.json();
  if (!r.ok) throw new Error(d.error);
  return d;
};

// ---------- a chess board ----------
const NS = 'http://www.w3.org/2000/svg';
const svg = (tag, at) => { const e = document.createElementNS(NS, tag); for (const k in at) e.setAttribute(k, at[k]); return e; };
class Board {
  constructor(box, onSquare) {
    this.root = svg('svg', { viewBox: '0 0 80 80', role: 'img', 'aria-label': 'Chess board' });
    box.append(this.root);
    if (onSquare) {
      this.root.style.touchAction = 'none';
      const at = (e) => {
        const r = this.root.getBoundingClientRect();
        const x = Math.floor((e.clientX - r.left) / r.width * 8), y = Math.floor((e.clientY - r.top) / r.height * 8);
        if (x < 0 || y < 0 || x > 7 || y > 7) return null;
        return this.flip ? 'hgfedcba'[x] + (y + 1) : 'abcdefgh'[x] + (8 - y);
      };
      this.root.onpointerdown = (e) => { this.down = at(e); onSquare(this.down, false); };
      this.root.onpointerup = (e) => { const s = at(e); if (s && s !== this.down) onSquare(s, true); };
    }
  }
  xy(s) {
    const f = s.charCodeAt(0) - 97, r = +s[1] - 1;
    return this.flip ? [(7 - f) * 10, r * 10] : [f * 10, (7 - r) * 10];
  }
  draw(fen, { flip = false, marks = {}, arrows = [], dots = [] } = {}) {
    this.flip = flip;
    const out = [];
    for (let i = 0; i < 64; i++) {
      const s = 'abcdefgh'[i % 8] + (1 + (i >> 3)), [x, y] = this.xy(s);
      out.push(svg('rect', { x, y, width: 10.02, height: 10.02, fill: (i % 8 + (i >> 3)) % 2 ? css('--light') : css('--dark') }));
      if (marks[s]) out.push(svg('rect', { x, y, width: 10, height: 10, fill: marks[s], opacity: .55 }));
    }
    let r = 8, f = 0;
    for (const c of fen.split(' ')[0]) {
      if (c === '/') { r--; f = 0; } else if (c > '0' && c < '9') f += +c;
      else {
        const [x, y] = this.xy('abcdefgh'[f] + r);
        out.push(svg('image', { href: '/piece/' + c, x: x + .4, y: y + .4, width: 9.2, height: 9.2 }));
        f++;
      }
    }
    for (const s of dots) { const [x, y] = this.xy(s); out.push(svg('circle', { cx: x + 5, cy: y + 5, r: 1.5, fill: css('--night'), opacity: .45 })); }
    for (const [m, colour, width = 1.6, opacity = .85] of arrows) {
      const [a, b] = [this.xy(m.slice(0, 2)), this.xy(m.slice(2, 4))], dx = b[0] - a[0], dy = b[1] - a[1], n = Math.hypot(dx, dy) || 1;
      const ux = dx / n, uy = dy / n, x1 = a[0] + 5 + ux * 2.5, y1 = a[1] + 5 + uy * 2.5, tx = b[0] + 5 - ux, ty = b[1] + 5 - uy, h = 1.6 + width;
      const g = svg('g', { fill: colour, stroke: colour, opacity });
      g.append(svg('line', { x1, y1, x2: tx - ux * h, y2: ty - uy * h, 'stroke-width': width }),
        svg('path', { d: `M${tx} ${ty}L${tx - ux * h - uy * h * .7} ${ty - uy * h + ux * h * .7}L${tx - ux * h + uy * h * .7} ${ty - uy * h - ux * h * .7}Z`, stroke: 'none' }));
      out.push(g);
    }
    this.root.replaceChildren(...out);
  }
}
const lastMove = (uci) => uci ? { [uci.slice(0, 2)]: css('--sun'), [uci.slice(2, 4)]: css('--sun') } : {};
const START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1';

// ---------- neurons ----------
function drawTiles(canvas, maps) {
  if (!maps) return;
  const cols = 8, rows = 6, cell = 10; // 8 squares and a gap of 2
  canvas.width = cols * cell - 2; canvas.height = rows * cell - 2;
  const g = canvas.getContext('2d');
  canvas.style.imageRendering = 'pixelated';
  maps.forEach((m, i) => {
    const x0 = (i % cols) * cell, y0 = Math.floor(i / cols) * cell;
    for (let s = 0; s < 64; s++) {
      const v = m[s] / 9; // dark blue to marigold to white
      const mix = (a, b, t) => Math.round(a + (b - a) * t);
      const c = v < .6 ? [mix(31, 242, v / .6), mix(40, 166, v / .6), mix(80, 13, v / .6)] : [mix(242, 255, (v - .6) / .4), mix(166, 250, (v - .6) / .4), mix(13, 225, (v - .6) / .4)];
      g.fillStyle = `rgb(${c})`;
      g.fillRect(x0 + s % 8, y0 + 7 - (s >> 3), 1, 1);
    }
  });
}

// ---------- charts ----------
class Chart {
  constructor(canvas, fmt) { this.c = canvas; this.fmt = fmt; this.lines = []; this.at = null;
    canvas.onmousemove = (e) => { this.at = e.offsetX; this.draw(); };
    canvas.onmouseleave = () => { this.at = null; this.draw(); };
  }
  set(lines) { this.lines = lines.filter((l) => l.pts.length); this.draw(); }
  draw() {
    const { c, lines, fmt } = this, k = devicePixelRatio || 1, w = c.clientWidth, h = c.clientHeight;
    if (!w) return;
    c.width = w * k; c.height = h * k;
    const g = c.getContext('2d'); g.scale(k, k);
    g.font = '13px "Segoe UI", sans-serif'; g.textBaseline = 'middle';
    if (!lines.length) { g.fillStyle = css('--soft'); g.fillText('Nothing measured yet.', 0, h / 2); return; }
    const all = lines.flatMap((l) => l.pts), L = 44, R = 118, T = 12, B = 26;
    const x1 = Math.max(...all.map((p) => p[0]), .02), top = Math.max(...all.map((p) => p[1])) * 1.05 || 1;
    const step = [.01, .02, .05, .1, .2, .5, 1, 100, 200, 500, 1000].find((s) => top / s <= 5);
    const X = (v) => L + v / x1 * (w - L - R), Y = (v) => T + (1 - Math.max(0, v) / top) * (h - T - B);
    g.textAlign = 'right';
    for (let v = 0; v <= top; v += step) {
      g.strokeStyle = css('--line'); g.lineWidth = 1; g.beginPath(); g.moveTo(L, Y(v)); g.lineTo(w - R, Y(v)); g.stroke();
      g.fillStyle = css('--soft'); g.fillText(fmt(v), L - 7, Y(v));
    }
    const span = (v) => v < 1 ? Math.round(v * 60) + ' min' : v < 48 ? v.toFixed(1) + ' h' : (v / 24).toFixed(1) + ' days';
    g.fillText(span(x1) + ' of training', w - R, h - 9);
    let used = [];
    for (const l of lines) {
      g.strokeStyle = g.fillStyle = l.colour; g.lineWidth = 2; g.lineJoin = 'round'; g.beginPath();
      l.pts.forEach((p) => g.lineTo(X(p[0]), Y(p[1]))); g.stroke();
      const e = l.pts[l.pts.length - 1]; g.beginPath(); g.arc(X(e[0]), Y(e[1]), 3.5, 0, 7); g.fill();
      let y = Y(e[1]); while (used.some((u) => Math.abs(u - y) < 16)) y += 16; used.push(y);
      g.textAlign = 'left'; g.fillStyle = l.text || l.colour; g.fillText(`${l.name} ${fmt(e[1])}`, w - R + 9, y);
    }
    if (this.at != null) {
      const v = (this.at - L) / (w - L - R) * x1;
      const near = lines.map((l) => [l, l.pts.reduce((a, b) => Math.abs(b[0] - v) < Math.abs(a[0] - v) ? b : a)]);
      const t = span(near[0][1][0]) + ': ' + near.map(([l, p]) => `${l.name} ${fmt(p[1])}`).join(', ');
      const tw = g.measureText(t).width + 16, x = Math.max(0, Math.min(w - tw, X(near[0][1][0]) + 8));
      g.strokeStyle = css('--ink'); g.lineWidth = 1; g.beginPath(); g.moveTo(X(near[0][1][0]), T); g.lineTo(X(near[0][1][0]), h - B); g.stroke();
      g.fillStyle = css('--night'); g.fillRect(x, T, tw, 24); g.fillStyle = '#fff'; g.fillText(t, x + 8, T + 12);
    }
  }
}

// ---------- watching it learn ----------
const live = new Board($('liveBoard')), lesson = new Board($('lessonBoard'));
live.draw(START); lesson.draw(START);
const rating = new Chart($('ratingChart'), (v) => Math.round(v)), match = new Chart($('matchChart'), (v) => Math.round(v * 100) + '%');
const big = (n) => n >= 1e9 ? (n / 1e9).toFixed(2) + ' billion' : n >= 1e6 ? (n / 1e6).toFixed(1) + ' million' : Math.round(n || 0).toLocaleString();
const time = (s) => { const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return h ? `${h} h ${m} min` : `${m} min`; };
let state = null, brainList = '';

function showState(s) {
  state = s;
  const t = s.train, a = s.arena, c = s.control;
  const rate = (k) => a[k] && a[k].rating != null ? '≈ ' + Math.round(a[k].rating) : 'not yet';
  const rows = [['Instinct', rate('instinct')], ['Thinking ahead', rate('thinking')], ['Training time', time(t.seconds || 0)],
    ['Positions studied', big(t.seen)], ['Per second', Math.round(t.speed || 0).toLocaleString()]];
  if (s.maker.made) rows.push(['Made its own', big(s.maker.made)]);
  if (s.power.battery != null) rows.push(['Battery', s.power.battery + '%' + (s.power.plugged === false ? ', unplugged' : '')]);
  $('stats').replaceChildren(...rows.map(([k, v]) => { const d = el('div'); d.append(el('dt', k), el('dd', v)); return d; }));
  $('pause').textContent = c.paused ? 'Resume' : 'Pause';
  if (document.activeElement !== $('effort')) $('effort').value = c.effort;

  const d = s.data, msg = [];
  for (const e of s.errors) msg.push(`${{ data: 'Position download', train: 'Training', arena: 'Exams', coach: 'Coach', maker: 'Position maker' }[e.part]} hit a problem: ${e.message}. Details are in run/errors.log.`);
  if (s.power.hold) msg.push('Power is out. Everything is saved and resting, and carries on by itself when power is back.');
  else if (c.paused) msg.push('Paused. Nothing is training.');
  else if (t.note) msg.push(t.note + '.');
  if (d.want && !d.done) msg.push(`Downloading positions: ${big(d.have)} of ${big(d.want)}${d.mb ? ` (${d.mb} MB)` : ''}. ${d.note ? d.note + '.' : 'Training has already started on the ones that arrived.'}`);
  if (t.device && t.device.startsWith('processor')) msg.push('Training on the processor, which is very slow. See "It is not using my graphics card" in the README.');
  $('alert').textContent = msg.join(' '); $('alert').hidden = !msg.length;

  const items = s.ladder.map((r, i) => {
    const li = el('li'), tags = el('span'), inst = a.instinct ? a.instinct.rung : 0, thk = a.thinking ? a.thinking.rung : 0;
    li.append(el('span', r.name), tags);
    if (i === inst) tags.append(el('b', 'Instinct'));
    if (i === thk) tags.append(el('b', 'Thinking', 'think'));
    li.className = i === inst || i === thk ? 'here' : i < Math.max(inst, thk) ? 'done' : '';
    return li;
  });
  $('ladder').replaceChildren(...items.reverse());

  const l = s.live;
  if (l) {
    $('liveTitle').textContent = `${l.title} against ${l.them}`;
    $('liveScore').textContent = `Playing ${l.total} games at once. Won ${l.won}, drew ${l.drawn}, lost ${l.lost} so far. In this one it has ${l.white ? 'White' : 'Black'} and gives itself ${Math.round(l.confidence * 100)}%.`;
    live.draw(l.fen, { flip: !l.white, marks: lastMove(l.last) });
    $('liveBar').firstElementChild.style.height = l.confidence * 100 + '%';
    drawTiles($('liveTiles'), l.maps);
  }
  const ex = s.coach.examples && s.coach.examples[s.coach.examples.length - 1];
  if (ex) {
    lesson.draw(ex.fen, { flip: ex.fen.split(' ')[1] === 'b', arrows: [[ex.played, css('--bad')], [ex.best, css('--good')]] });
    $('lessonText').textContent = `It played the red move and fell from ${Math.round(ex.from * 100)}% to ${Math.round(ex.to * 100)}% winning chances. Green was best.`;
  }
  if (s.coach.rate) {
    const names = [['perfect', 'Best move', '--good'], ['fine', 'Good enough', '--dark'], ['mistake', 'Mistake', '--sun'], ['blunder', 'Blunder', '--bad']];
    $('grades').replaceChildren(...names.flatMap(([k, n, col]) => {
      const i = el('i'); i.style.color = css(col); i.style.width = s.coach.rate[k] * 100 + '%';
      return [el('span', n), i, el('span', Math.round(s.coach.rate[k] * 100) + '%')];
    }));
  }
  const key = JSON.stringify(s.brains);
  if (key !== brainList) {
    brainList = key;
    const old = $('who').value;
    $('who').replaceChildren(...s.brains.map((b) => { const o = el('option', b.name); o.value = b.id; return o; }));
    if (s.brains.some((b) => b.id === old)) $('who').value = old;
  }
}

let gone = false;
async function poll() {
  try { showState(await api('/api/state')); gone = false; }
  catch (e) { gone = true; $('alert').hidden = false; $('alert').textContent = 'The program is not answering. If you just restarted it, give it a minute. This page picks up by itself.'; }
  setTimeout(poll, document.hidden ? 5000 : 1000);
}
async function history() {
  if (!gone) try {
    const h = await api('/api/history');
    const of = (k) => h.exams.filter((e) => e.kind === k).map((e) => [e.h, e.rating]);
    rating.set([{ name: 'Thinking', colour: css('--night'), pts: of('thinking') }, { name: 'Instinct', colour: css('--sun'), text: css('--sun-ink'), pts: of('instinct') }]);
    match.set([{ name: 'Same move', colour: css('--night'), pts: h.progress.map((p) => [p.h, p.match]) }]);
  } catch (e) { /* the next poll reports it */ }
  setTimeout(history, 10000);
}
$('pause').onclick = async () => { await api('/api/control', { paused: !(state && state.control.paused) }); showState(await api('/api/state')); };
let sure = 0;
$('restart').onclick = async () => { // two presses, so a thumb on a phone cannot do it by accident
  if (Date.now() - sure > 4000) { sure = Date.now(); $('restart').textContent = 'Press again to restart'; setTimeout(() => { $('restart').textContent = 'Restart'; }, 4000); return; }
  sure = 0; $('restart').textContent = 'Restarting'; await api('/api/restart', {});
};
$('effort').onchange = () => api('/api/control', { effort: +$('effort').value });
document.querySelectorAll('nav button').forEach((b) => b.onclick = () => {
  document.querySelectorAll('nav button').forEach((x) => x.setAttribute('aria-pressed', x === b));
  $('train').hidden = b.dataset.view !== 'train'; $('play').hidden = b.dataset.view !== 'play';
  if (b.dataset.view === 'play' && !game.fen) newGame();
  rating.draw(); match.draw();
});
addEventListener('resize', () => { rating.draw(); match.draw(); });

// ---------- playing against it ----------
const game = { moves: [], sans: [], fen: null, legal: [], pick: null, busy: false, ideas: null, over: null, n: 0 };
const board = new Board($('playBoard'), touch);
const mine = () => $('colour').value;
const myTurn = () => game.fen && !game.busy && !game.over && game.fen.split(' ')[1] === mine();

function paint() {
  const marks = lastMove(game.moves[game.moves.length - 1]);
  if (game.check) marks[game.check] = css('--bad');
  if (game.pick) marks[game.pick] = css('--good');
  const dots = game.pick ? game.legal.filter((m) => m.startsWith(game.pick)).map((m) => m.slice(2, 4)) : [];
  // its ideas belong to the position before its last move
  const arrows = $('ideas').checked && game.ideas && game.moves.length === game.ideaAt ? game.ideas.filter((i) => i.share > .03).map((i) => [i.uci, css('--night'), .7 + i.share * 2, .35 + i.share * .5]) : [];
  board.draw(game.fen || START, { flip: mine() === 'b', marks, dots: [...new Set(dots)], arrows });
  const rows = [];
  for (let i = 0; i < game.sans.length; i += 2) { const li = el('li'); li.append(el('span', i / 2 + 1 + '.'), el('span', game.sans[i]), el('span', game.sans[i + 1] || '')); rows.push(li); }
  $('moves').replaceChildren(...rows); $('moves').scrollTop = 1e6;
  $('undo').disabled = game.busy || game.moves.length < 2;
  $('ideaList').replaceChildren(...($('ideas').checked && game.ideas ? game.ideas : []).flatMap((i) => {
    const b = el('i'); b.style.width = i.share * 100 + '%'; return [el('span', i.san), b, el('span', Math.round(i.share * 100) + '%')];
  }));
}
function say() {
  const o = game.over;
  $('turn').textContent = o ? (o.result === '1/2-1/2' ? `Draw, ${o.why}.` : (o.result === '1-0') === (mine() === 'w') ? `You win by ${o.why}!` : `It beat you by ${o.why}.`)
    : !game.legal.length && !game.moves.length ? 'Waking up the brain. The first time takes a few seconds.': game.busy ? 'It is thinking.' : game.check ? 'Your move. You are in check.' : 'Your move.';
}
async function ask(reply) {
  const n = ++game.n;
  game.busy = reply; say(); paint();
  try {
    const r = await api('/api/play', { brain: $('who').value || 'latest', tries: +$('tries').value, moves: game.moves, reply });
    if (n !== game.n) return; // a new game started meanwhile
    if (r.move) { game.moves.push(r.move); game.sans.push(r.san); game.ideas = r.ideas; game.ideaAt = game.moves.length; game.undoOne = false; }
    Object.assign(game, { fen: r.fen, legal: r.legal, over: r.over, check: r.check, busy: false });
    $('playBar').firstElementChild.style.height = r.white * 100 + '%';
    $('playBar').classList.toggle('flip', mine() === 'b');
    drawTiles($('playTiles'), r.maps);
    say(); paint();
  } catch (e) {
    if (n !== game.n) return;
    game.busy = false;
    if (reply && game.undoOne) { // take your move off the board again, so you can retry
      game.moves.pop(); game.sans.pop(); game.undoOne = false;
      await ask(false);
    }
    paint(); $('turn').textContent = e.message;
  }
}
function touch(s, dropped) {
  if (!s || !myTurn()) return;
  const m = game.pick && (game.legal.find((x) => x === game.pick + s) || game.legal.find((x) => x === game.pick + s + 'q'));
  if (m) {
    game.pick = null; game.ideas = null;
    const san = nameOf(m);
    game.moves.push(m); game.sans.push(san); game.undoOne = true;
    game.fen = after(game.fen, m); game.check = null;
    ask(true);
    return;
  }
  game.pick = !dropped && game.pick !== s && game.legal.some((x) => x.startsWith(s)) ? s : dropped ? game.pick : null;
  paint();
}
// Quick local update so your move shows at once. The server is the referee.
function grid(fen) { const g = {}; let r = 8, f = 0; for (const c of fen.split(' ')[0]) { if (c === '/') { r--; f = 0; } else if (c > '0' && c < '9') f += +c; else g['abcdefgh'[f++] + r] = c; } return g; }
function after(fen, m) {
  const g = grid(fen), a = m.slice(0, 2), b = m.slice(2, 4), p = g[a];
  if (/p/i.test(p) && a[0] !== b[0] && !g[b]) delete g[b[0] + a[1]];
  delete g[a]; g[b] = m[4] ? (p === 'P' ? 'Q' : 'q') : p;
  if (/k/i.test(p) && Math.abs(a.charCodeAt(0) - b.charCodeAt(0)) === 2) { const k = b[0] === 'g', r = b[1]; g[(k ? 'f' : 'd') + r] = g[(k ? 'h' : 'a') + r]; delete g[(k ? 'h' : 'a') + r]; }
  let out = '';
  for (let r = 8; r; r--) { let e = 0; for (const f of 'abcdefgh') { const c = g[f + r]; if (c) { out += (e || '') + c; e = 0; } else e++; } out += (e || '') + (r > 1 ? '/' : ''); }
  return out + (fen.split(' ')[1] === 'w' ? ' b' : ' w');
}
function nameOf(m) {
  const g = grid(game.fen), a = m.slice(0, 2), b = m.slice(2, 4), p = g[a].toUpperCase();
  if (p === 'K' && Math.abs(a.charCodeAt(0) - b.charCodeAt(0)) === 2) return b[0] === 'g' ? 'O-O' : 'O-O-O';
  const takes = g[b] || (p === 'P' && a[0] !== b[0]);
  if (p === 'P') return (takes ? a[0] + 'x' : '') + b + (m[4] ? '=Q' : '');
  const twins = game.legal.filter((x) => x !== m && x.slice(2, 4) === b && (g[x.slice(0, 2)] || '').toUpperCase() === p).map((x) => x.slice(0, 2));
  const who = !twins.length ? '' : twins.every((t) => t[0] !== a[0]) ? a[0] : twins.every((t) => t[1] !== a[1]) ? a[1] : a;
  return p + who + (takes ? 'x' : '') + b;
}
function newGame() {
  Object.assign(game, { moves: [], sans: [], fen: START, legal: [], pick: null, ideas: null, over: null, check: null, undoOne: false });
  ask(mine() === 'b');
}
$('newGame').onclick = newGame; $('colour').onchange = newGame; $('ideas').onchange = paint;
$('undo').onclick = () => {
  if (game.busy) return;
  // back to your previous turn
  const drop = game.fen.split(' ')[1] === mine() ? 2 : 1;
  game.moves.splice(-drop); game.sans.splice(-drop);
  Object.assign(game, { pick: null, ideas: null, over: null, undoOne: false });
  ask(false);
};
poll(); history();
