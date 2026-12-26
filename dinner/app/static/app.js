/* D.I.N.N.E.R. — Dishes, Ingredients, Nightly Nosh & Easy Recipes. Front end (no build step). */
'use strict';

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const view = $('#view');
const S = { meta: null, recipes: [], find: { q: '', tag: '', sort: 'name' }, plan: null, shop: null, recipe: null, draft: null };
const QUICK = ['Leftovers', 'Takeaway', 'Eating out', 'Freezer dive'];
const SLOTS = { breakfast: 'Breakfast', lunch: 'Lunch', dinner: 'Dinner', snack: 'Snack' };

/* ------------------------------------------------------------------ helpers */
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const same = (a, b) => a.toLowerCase() === b.toLowerCase();
const isType = (t) => S.meta.types.some((x) => same(x, t));
const MACROS = [['kcal', 'Calories', 'kcal'], ['protein', 'Protein', 'g'], ['carbs', 'Carbs', 'g'], ['fat', 'Fat', 'g']];
const known = (r) => S.meta.nutrition && MACROS.some(([k]) => r[k] != null);
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const bg = (id) => id ? ` style="background-image:url('api/photos/${id}?thumb=1')"` : '';
const mins = (m) => !m ? '' : m < 60 ? `${m} min` : `${Math.floor(m / 60)} hr${m % 60 ? ` ${m % 60} min` : ''}`;
const val = (id) => $('#' + id).value.trim();

/* dates are plain YYYY-MM-DD strings, worked on at midday so clock changes can't shift the day */
const D = (iso) => new Date(iso + 'T12:00:00');
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const addDays = (s, n) => { const d = D(s); d.setDate(d.getDate() + n); return iso(d); };
const fmt = (s, o) => D(s).toLocaleDateString('en-GB', o);
function dayWord(s) {
  if (s === S.meta.today) return 'Today';
  if (s === addDays(S.meta.today, 1)) return 'Tomorrow';
  return fmt(s, { weekday: 'long', day: 'numeric', month: 'short' });
}
function weekTitle(w) {
  if (w === S.meta.week) return 'This week';
  if (w === addDays(S.meta.week, 7)) return 'Next week';
  if (w === addDays(S.meta.week, -7)) return 'Last week';
  return `Week of ${fmt(w, { day: 'numeric', month: 'short' })}`;
}

const ICON = {
  dish: 'M3 17h18M5 17a7 7 0 0 1 14 0M12 10V7M10.5 7h3',
  star: 'M12 3l2.7 5.8 6.3.8-4.6 4.4 1.2 6.3L12 17.2 6.4 20.3l1.2-6.3L3 9.6l6.3-.8z',
  edit: 'M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4',
  camera: 'M4 8h3l2-3h6l2 3h3v11H4zM12 17a4 4 0 1 0 0-8 4 4 0 0 0 0 8z',
  left: 'M15 5l-7 7 7 7', right: 'M9 5l7 7-7 7',
  tick: 'M5 12.5l4.5 4.5L19 7.5',
  dots: 'M12 5h.01M12 12h.01M12 19h.01',
  dice: 'M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM8 8h.01M16 8h.01M12 12h.01M8 16h.01M16 16h.01',
  minus: 'M5 12h14', plus: 'M12 5v14M5 12h14', x: 'M6 6l12 12M18 6L6 18',
  cart: 'M3 4h2.5l2 11h10l2-8H6.3M9 20h.01M16 20h.01',
};
const icon = (n, size = 20, sw = 2.2) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${sw}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${ICON[n]}"/></svg>`;

async function api(path, opts = {}) {
  const init = { method: opts.method || 'GET', headers: {} };
  if (opts.form) init.body = opts.form;
  else if (opts.body !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.body); }
  const r = await fetch('api/' + path, init);
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { const j = await r.json(); if (j.detail) msg = typeof j.detail === 'string' ? j.detail : j.detail.map((d) => `${d.loc.at(-1)}: ${d.msg}`).join(', '); } catch (_) { /* not JSON */ }
    throw new Error(msg);
  }
  return r.json();
}
const post = (p, body) => api(p, { method: 'POST', body });
const put = (p, body) => api(p, { method: 'PUT', body });
const del = (p) => api(p, { method: 'DELETE' });

let toastTimer;
function toast(msg, bad = false) {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'show' + (bad ? ' bad' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.className = ''; }, bad ? 4500 : 2200);
}
const fail = (e) => toast(e.message || String(e), true);

async function refreshShared() {
  [S.meta, S.recipes] = await Promise.all([api('meta'), api('recipes')]);
  $('#foot-info').textContent = `D.I.N.N.E.R. v${S.meta.version} · ${plural(S.meta.recipes, 'recipe')}`;
}

/* ------------------------------------------------------------------ modal */
let modalActs = {};
function openModal(title, body, foot, acts) {
  $('#modal-title').textContent = title;
  $('#modal-body').innerHTML = body;
  $('#modal-foot').innerHTML = foot;
  modalActs = acts;
  if (!$('#modal').open) $('#modal').showModal();
}
const closeModal = () => $('#modal').close();
$('#modal-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const b = $('#modal-foot [type=submit]');
  if (b?.disabled || !modalActs.submit) return;
  if (b) b.disabled = true;
  try { await modalActs.submit(); } catch (err) { fail(err); } finally { if (b) b.disabled = false; }
});
$('#modal').addEventListener('click', (e) => { if (e.target.id === 'modal') closeModal(); });

/* Deleting takes two presses: the first arms the button. */
function armed(btn) {
  if (btn.dataset.armed) return true;
  const was = btn.innerHTML;
  btn.dataset.armed = '1';
  btn.textContent = 'Sure?';
  setTimeout(() => { delete btn.dataset.armed; btn.innerHTML = was; }, 3000);
  return false;
}
const field = (label, input) => `<label class="field"><span>${label}</span>${input}</label>`;

/* ------------------------------------------------------------------ plan */
function mealHTML(e) {
  const meta = [e.recipe_id ? `for ${e.servings}` : '', mins(e.total_min)].filter(Boolean).join(' · ');
  return `<button type="button" class="meal ${e.recipe_id ? '' : 'quick'}" draggable="true" data-entry="${e.id}" data-action="edit-meal" data-id="${e.id}">
    ${e.photo ? `<span class="meal-img"${bg(e.photo)}></span>` : ''}
    <span class="meal-body">
      ${e.slot !== 'dinner' ? `<span class="meal-slot">${SLOTS[e.slot]}</span>` : ''}
      <span class="meal-name">${esc(e.name)}</span>
      ${meta ? `<span class="counts">${meta}</span>` : ''}
      ${S.meta.nutrition && e.kcal != null ? `<span class="counts">${e.estimated ? 'about ' : ''}${Math.round(e.kcal)} kcal each</span>` : ''}
      ${e.note ? `<span class="meal-note">${esc(e.note)}</span>` : ''}
    </span></button>`;
}

/* What one person gets if they have one serving of everything that day */
function dayTotal(entries) {
  const counted = entries.filter(known);
  if (!counted.length) return '';
  const sum = (k) => counted.some((e) => e[k] != null) ? Math.round(counted.reduce((n, e) => n + (e[k] || 0), 0)).toLocaleString('en-GB') : '–';
  const missing = entries.filter((e) => e.missing.length || MACROS.some(([k]) => e[k] == null)).length;
  const about = counted.some((e) => e.estimated) ? 'About ' : '';
  return `<div class="day-total"><span class="sub">Per person</span><strong>${about}${sum('kcal')} kcal</strong>
    <span class="small muted">${sum('protein')}g protein · ${sum('carbs')}g carbs · ${sum('fat')}g fat</span>
    ${missing ? `<span class="small missing">Incomplete figures for ${plural(missing, 'meal')}</span>` : ''}</div>`;
}

function weekNav(kind, week) {
  return `<div class="week-nav">
    <a class="icon-btn" href="#${kind}/${addDays(week, -7)}" aria-label="Previous week">${icon('left')}</a>
    <a class="icon-btn" href="#${kind}/${addDays(week, 7)}" aria-label="Following week">${icon('right')}</a>
    <h1 class="section">${weekTitle(week)}</h1></div>`;
}

async function renderPlan(week) {
  const p = S.plan = await api('plan' + (week ? `?week=${week}` : ''));
  const today = p.days.find((d) => d.date === S.meta.today);
  const tonight = today?.entries.filter((e) => e.slot === 'dinner') || [];
  const main = tonight.find((e) => e.recipe_id) || tonight[0];
  const banner = !today ? '' : main ? `<section class="tonight" aria-label="Tonight">
      ${main.photo ? `<div class="tonight-img"${bg(main.photo)}></div>` : ''}
      <div class="tonight-body"><span class="sub">Tonight</span>
        <span class="tonight-name">${tonight.map((e) => esc(e.name)).join(' + ')}</span>
        ${main.recipe_id ? `<div class="row"><a class="btn btn-primary" href="#cook/${main.recipe_id}/${main.servings}">Start cooking</a>
          <a class="btn" href="#recipe/${main.recipe_id}/${main.servings}">View recipe</a><span class="counts">${[`for ${main.servings}`, mins(main.total_min)].filter(Boolean).join(' · ')}</span></div>` : ''}
      </div></section>`
    : `<section class="tonight" aria-label="Tonight"><div class="tonight-body"><span class="sub">Tonight</span>
        <span class="tonight-name">Nothing planned yet</span>
        <div class="row"><button type="button" class="btn btn-primary" data-action="add-meal" data-date="${S.meta.today}">Choose dinner</button>
        ${S.recipes.length ? `<button type="button" class="btn" data-action="random" data-date="${S.meta.today}">${icon('dice')} Pick for us</button>` : ''}</div></div></section>`;
  view.innerHTML = `<div class="stack">
    ${banner}
    <div class="section-head">${weekNav('plan', p.week)}
      <a class="btn btn-sm" href="#shopping/${p.week}">${icon('cart', 18)} Shopping list</a></div>
    <div class="week">${p.days.map((d) => `<section class="day ${d.date === S.meta.today ? 'today' : ''} ${d.date < S.meta.today ? 'past' : ''}" data-day="${d.date}" aria-label="${fmt(d.date, { weekday: 'long', day: 'numeric', month: 'long' })}">
        <div class="day-head"><h2 class="day-name">${fmt(d.date, { weekday: 'short' })}</h2><span class="counts">${fmt(d.date, { day: 'numeric', month: 'short' })}</span></div>
        <div class="day-entries">${d.entries.map(mealHTML).join('')}
          <div class="add-row"><button type="button" class="add-meal" data-action="add-meal" data-date="${d.date}" aria-label="Add a meal on ${fmt(d.date, { weekday: 'long' })}">+ Add</button>
          ${S.recipes.length && d.date >= S.meta.today && !d.entries.some((e) => e.slot === 'dinner') ? `<button type="button" class="add-meal dice" data-action="random" data-date="${d.date}" title="Pick a random dinner" aria-label="Pick a random dinner for ${fmt(d.date, { weekday: 'long' })}">${icon('dice', 22)}</button>` : ''}</div>${dayTotal(d.entries)}</div>
      </section>`).join('')}</div>
    ${S.recipes.length ? `<div class="tray-wrap stack" style="gap:8px"><h2 class="sub">Drag a recipe onto a day</h2>
      <div class="tray">${[...S.recipes].sort((a, b) => b.favourite - a.favourite || (a.last_had || '').localeCompare(b.last_had || '')).map((r) => `<div class="tray-item" draggable="true" data-recipe="${r.id}">${icon('dish', 18)}<span>${esc(r.name)}</span></div>`).join('')}</div></div>`
    : `<div class="empty"><div><strong>No recipes yet.</strong><br>Add a few and you can drop them onto days, and the shopping list writes itself.</div><div class="row"><button type="button" class="btn btn-primary" data-action="import">Import from a website</button><a class="btn" href="#new">Type one in</a></div></div>`}
  </div>`;
}

/* dragging meals between days, and recipes onto days */
let drag = null;
document.addEventListener('dragstart', (e) => {
  const el = e.target.closest?.('[data-entry],[data-recipe]');
  if (!el) return;
  drag = { entry: +el.dataset.entry || 0, recipe: +el.dataset.recipe || 0 };
  e.dataTransfer.effectAllowed = 'move';
  e.dataTransfer.setData('text/plain', el.textContent.trim());
});
document.addEventListener('dragover', (e) => {
  const day = drag && e.target.closest?.('[data-day]');
  $$('.day.over').forEach((d) => d !== day && d.classList.remove('over'));
  if (day) { e.preventDefault(); day.classList.add('over'); }
});
document.addEventListener('dragend', () => { drag = null; $$('.day.over').forEach((d) => d.classList.remove('over')); });
document.addEventListener('drop', async (e) => {
  const day = drag && e.target.closest?.('[data-day]');
  if (!day) return;
  e.preventDefault();
  const { entry, recipe } = drag;
  try {
    if (entry) await put(`plan/${entry}/move`, { date: day.dataset.day });
    else await post('plan', { date: day.dataset.day, recipe_id: recipe, servings: S.meta.default_servings });
    route();
  } catch (err) { fail(err); }
});

let rolling = false;
async function randomDinner(date, replace = null) {
  if (rolling) return; // a double tap would add two
  rolling = true;
  try {
    const r = await post('plan/random', { date, replace });
    if ($('#modal').open) closeModal();
    toast(`${r.name} it is`);
    await route();
  } finally { rolling = false; }
}

function mealModal({ entry = null, date, recipe = null }) {
  const e = entry || { date, slot: 'dinner', recipe_id: recipe?.id || null, title: '', servings: S.meta.default_servings, note: '' };
  let picked = e.recipe_id;
  const days = [];
  const first = e.date < S.meta.week ? e.date : S.meta.week;
  for (let i = 0; i < 28; i += 1) days.push(addDays(first, i));
  if (!days.includes(e.date)) days.push(e.date);
  const body = `
    ${recipe ? '' : `${field('What are you having?', `<input id="m-what" value="${esc(entry ? entry.name : '')}" autocomplete="off" placeholder="Search recipes, or type anything">`)}
    <div class="row">${QUICK.map((q) => `<button type="button" class="chip" data-quick="${q}">${q}</button>`).join('')}</div>
    <div class="pick" id="m-pick"></div>`}
    <div class="field-row">
      ${field('Day', `<select id="m-date">${days.map((d) => `<option value="${d}" ${d === e.date ? 'selected' : ''}>${dayWord(d)}</option>`).join('')}</select>`)}
      ${field('Meal', `<select id="m-slot">${Object.entries(SLOTS).map(([k, v]) => `<option value="${k}" ${k === e.slot ? 'selected' : ''}>${v}</option>`).join('')}</select>`)}
      ${field('For how many', `<input id="m-serv" type="number" inputmode="numeric" min="1" max="100" value="${e.servings}">`)}
    </div>
    ${field('Note', `<input id="m-note" value="${esc(e.note)}" autocomplete="off" placeholder="e.g. Get the mince out of the freezer">`)}`;
  openModal(entry ? entry.name : recipe ? `Plan ${recipe.name}` : 'Add a meal', body,
    `${entry ? `<button type="button" class="btn btn-danger" data-act="remove">Remove</button><span class="spacer"></span>` : ''}
     ${entry?.slot === 'dinner' && S.recipes.length ? `<button type="button" class="btn" data-act="reroll">${icon('dice')} Pick another</button>` : ''}
     ${entry?.recipe_id ? `<a class="btn" href="#recipe/${entry.recipe_id}/${entry.servings}" data-action="close-modal">View recipe</a>` : ''}
     <button type="submit" class="btn btn-primary">${entry ? 'Save' : 'Add to plan'}</button>`, {
      submit: async () => {
        const typed = recipe ? '' : val('m-what');
        if (!picked) picked = S.recipes.find((r) => r.name.toLowerCase() === typed.toLowerCase())?.id || null;
        const data = { date: $('#m-date').value, slot: $('#m-slot').value, recipe_id: picked, title: picked ? '' : typed, servings: +$('#m-serv').value || 1, note: val('m-note') };
        if (entry) await put(`plan/${entry.id}`, data); else await post('plan', data);
        closeModal();
        toast(entry ? 'Saved' : `Planned for ${dayWord(data.date).toLowerCase().replace(/^\w+day/, (m) => m[0].toUpperCase() + m.slice(1))}`);
        route();
      },
      remove: async () => { await del(`plan/${entry.id}`); closeModal(); toast('Removed'); route(); },
      reroll: () => randomDinner(entry.date, entry.id),
    });
  if (recipe) return;
  const what = $('#m-what');
  const draw = () => {
    const q = picked ? '' : what.value.trim().toLowerCase();
    let list = S.recipes.filter((r) => matches(r, q));
    if (picked) list.sort((a, b) => (b.id === picked) - (a.id === picked));
    list = list.slice(0, 40);
    $('#m-pick').hidden = !list.length;
    $('#m-pick').innerHTML = list.map((r) => `<button type="button" class="${r.id === picked ? 'on' : ''}" data-pick="${r.id}" aria-pressed="${r.id === picked}"><span class="pimg"${bg(r.photo)}></span><span class="pname">${esc(r.name)}</span><span class="counts">${mins(r.total_min)}</span></button>`).join('');
  };
  what.addEventListener('input', () => { picked = null; draw(); });
  $('#modal-body').onclick = (ev) => {
    const p = ev.target.closest('[data-pick]');
    const k = ev.target.closest('[data-quick]');
    if (p) { picked = +p.dataset.pick; what.value = S.recipes.find((r) => r.id === picked).name; draw(); $('#m-pick').scrollTop = 0; }
    if (k) { picked = null; what.value = k.dataset.quick; $('#m-pick').hidden = true; }
  };
  draw();
  if (!entry && matchMedia('(pointer: fine)').matches) what.focus();
}

/* ------------------------------------------------------------------ recipes */
function matches(r, q) {
  const hay = `${r.name} ${r.description} ${r.tags.join(' ')} ${r.ingredients}`.toLowerCase();
  return q.split(/\s+/).every((w) => hay.includes(w));
}
const SORTS = {
  name: ['A to Z', (a, b) => a.name.localeCompare(b.name)],
  quick: ['Quickest', (a, b) => (a.total_min || 9999) - (b.total_min || 9999)],
  protein: ['Most protein', (a, b) => (b.protein ?? -1) - (a.protein ?? -1)],
  ages: ['Not had for ages', (a, b) => (a.last_had || '').localeCompare(b.last_had || '')],
};

function drawRecipeGrid() {
  const f = S.find;
  const list = S.recipes.filter((r) => matches(r, f.q.trim().toLowerCase()) && (!f.tag || (f.tag === '*' ? r.favourite : r.tags.includes(f.tag))))
    .sort(SORTS[f.sort][1]);
  $('#grid').innerHTML = list.length ? `<div class="grid">${list.map((r) => `<a class="card" href="#recipe/${r.id}">
      ${r.favourite ? `<span class="card-star">${icon('star', 24)}</span>` : ''}
      <span class="card-img"${bg(r.photo)}>${r.photo ? '' : icon('dish', 44, 1.5)}</span>
      <span class="card-body"><span class="card-name">${esc(r.name)}</span>
        <span class="counts">${[mins(r.total_min), `serves ${r.servings}`].filter(Boolean).join(' · ')}</span>
        ${r.tags.length ? `<span class="tags">${r.tags.map((t) => `<span class="tag">${esc(t)}</span>`).join('')}</span>` : ''}
      </span></a>`).join('')}</div>` : '<div class="empty">Nothing matches that. Try fewer words or another tag.</div>';
}

function renderRecipes() {
  const f = S.find;
  if (!S.recipes.length) {
    view.innerHTML = `<div class="empty">${icon('dish', 48, 1.5)}<div><strong>No recipes yet.</strong><br>Bring one in from a website, or type in one you cook all the time.</div><div class="row"><button type="button" class="btn btn-primary" data-action="import">Import from a website</button><a class="btn" href="#new">Type one in</a></div></div>`;
    return;
  }
  if (f.tag && f.tag !== '*' && !S.meta.tags.includes(f.tag)) f.tag = '';
  view.innerHTML = `<div class="stack">
    <div class="section-head"><h1 class="section">Recipes</h1><div class="row"><button type="button" class="btn" data-action="import">Import</button><a class="btn btn-primary" href="#new">${icon('plus', 18)} New recipe</a></div></div>
    <label class="searchbar"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/></svg>
      <input id="q" type="search" value="${esc(f.q)}" placeholder="Search by name, tag or ingredient" autocomplete="off" aria-label="Search recipes"></label>
    <div class="filters"><div class="chips">${[['', 'All'], ['*', 'Favourites'], ...S.meta.types.flatMap((x) => S.meta.tags.filter((t) => same(x, t))), ...S.meta.tags.filter((t) => !isType(t))].map((t) => Array.isArray(t) ? t : [t, t]).map(([v, l]) => `<button type="button" class="chip ${f.tag === v ? 'on' : ''}" aria-pressed="${f.tag === v}" data-action="tag" data-tag="${esc(v)}">${esc(l)}</button>`).join('')}</div>
      <select class="select-sm" id="sort" aria-label="Sort by">${Object.entries(SORTS).filter(([k]) => k !== 'protein' || S.recipes.some(known)).map(([k, [l]]) => `<option value="${k}" ${k === f.sort ? 'selected' : ''}>${l}</option>`).join('')}</select></div>
    <div id="grid"></div></div>`;
  $('#q').addEventListener('input', (e) => { f.q = e.target.value; drawRecipeGrid(); });
  $('#sort').addEventListener('change', (e) => { f.sort = e.target.value; drawRecipeGrid(); });
  drawRecipeGrid();
}

function sourceHTML(s) {
  if (!s) return '';
  let host = '';
  try { const u = new URL(s); if (/^https?:$/.test(u.protocol)) host = u.hostname.replace(/^www\./, ''); } catch (_) { /* a book or a person, not a link */ }
  return `<span class="small muted">From ${host ? `<a href="${esc(s)}" target="_blank" rel="noopener noreferrer">${esc(host)}</a>` : esc(s)}</span>`;
}

const WHY = { unknown: 'Not in the food list', 'no weight': 'Can\'t tell what it weighs', 'no amount': 'No amount given', nothing: 'Not counted' };
function workingHTML(r) {
  if (!r.working.length) return '';
  const gaps = r.working.filter((w) => !['ok', 'nothing'].includes(w.status));
  return `${gaps.length ? `<p class="small missing">Not included: ${gaps.map((w) => esc(w.name)).join(', ')}</p>` : ''}
    <details class="working" ${S.openWorking === r.id ? 'open' : ''}><summary>How it's worked out</summary>
      <p class="small muted">For the whole recipe, which serves ${r.servings}. Press a line to correct it.</p>
      ${r.working.map((w) => `<button type="button" class="work-line" data-action="fix-food" data-key="${esc(w.key)}">
        <span class="work-main"><span>${esc(w.text)}</span><span class="small ${['ok', 'nothing'].includes(w.status) ? 'muted' : 'missing'}">${w.status === 'ok' ? `${esc(w.food)}, ${w.grams >= 10 ? Math.round(w.grams) : w.grams}g${w.fixed ? ' (corrected)' : ''}` : WHY[w.status]}</span></span>
        <span class="counts">${w.status === 'ok' ? `${w.kcal} kcal` : ''}</span></button>`).join('')}</details>`;
}

async function foodModal(w) {
  const [foods, fix] = await Promise.all([api('foods'), api(`food-match?key=${encodeURIComponent(w.key)}`)]);
  const now = fix.kind === 'food' ? fix.food : fix.kind === 'auto' && FOOD(foods, w.food) ? w.food : '';
  openModal(w.name, `<p class="small muted">This applies to ${esc(w.name)} in every recipe.</p>
    ${field('Count it as', `<select id="f-kind">
      <option value="food">A food from the list</option><option value="own">What it says on the packet</option><option value="skip">Don't count it</option></select>`)}
    <div id="f-food-wrap" class="stack" style="gap:10px">${field('Find a food', `<input id="f-q" autocomplete="off" value="${esc(now)}" placeholder="e.g. cheddar">`)}<div class="pick" id="f-pick"></div></div>
    <div id="f-own" class="field" role="group" aria-label="Per 100g"><span>Per 100g</span><div class="field-row macro-row">${MACROS.map(([k, l, u]) => field(`${l}${u === 'g' ? ' (g)' : ''}`, `<input id="f-${k}" type="number" inputmode="decimal" min="0" step="any" value="${fix[k] ?? ''}">`)).join('')}</div></div>
    <div id="f-each-wrap">${field('Weight of one, in grams (optional)', `<input id="f-each" type="number" inputmode="decimal" min="0" step="any" value="${fix.each ?? ''}" placeholder="Only for things you count, like 2 onions">`)}</div>`,
  `${fix.kind !== 'auto' ? '<button type="button" class="btn" data-act="reset">Undo correction</button><span class="spacer"></span>' : ''}<button type="submit" class="btn btn-primary">Save</button>`, {
    submit: async () => {
      const kind = $('#f-kind').value;
      const num = (id) => $(id).value === '' ? null : +$(id).value;
      if (kind === 'food' && !picked) throw new Error('Choose a food from the list');
      const body = { key: w.key, kind, each: kind === 'skip' ? null : num('#f-each') };
      if (kind === 'food') body.food = picked;
      if (kind === 'own') MACROS.forEach(([k]) => { body[k] = num(`#f-${k}`); });
      await put('food-match', body);
      await done('Saved');
    },
    reset: async () => { await put('food-match', { key: w.key, kind: 'auto' }); await done('Correction removed'); },
  });
  const done = async (msg) => { S.openWorking = S.recipe.id; closeModal(); toast(msg); await route(); };
  let picked = now;
  const show = () => {
    const kind = $('#f-kind').value;
    $('#f-food-wrap').hidden = kind !== 'food';
    $('#f-own').hidden = kind !== 'own';
    $('#f-each-wrap').hidden = kind === 'skip';
  };
  const draw = () => {
    const words = (picked ? '' : $('#f-q').value).toLowerCase().split(/\s+/);
    const list = foods.filter((f) => words.every((x) => `${f.name} ${f.search}`.toLowerCase().includes(x)));
    if (picked) list.sort((a, b) => (b.name === picked) - (a.name === picked));
    $('#f-pick').hidden = !list.length;
    $('#f-pick').innerHTML = list.slice(0, 50).map((f) => `<button type="button" class="${f.name === picked ? 'on' : ''}" aria-pressed="${f.name === picked}" data-food="${esc(f.name)}"><span class="pname">${esc(f.name)}</span><span class="counts">${Math.round(f.kcal)} kcal/100g</span></button>`).join('');
  };
  $('#f-kind').value = fix.kind === 'auto' ? 'food' : fix.kind;
  $('#f-kind').addEventListener('change', show);
  $('#f-q').addEventListener('input', () => { picked = ''; draw(); });
  $('#f-pick').addEventListener('click', (e) => { const b = e.target.closest('[data-food]'); if (b) { picked = b.dataset.food; $('#f-q').value = picked; draw(); $('#f-pick').scrollTop = 0; } });
  show();
  draw();
}
const FOOD = (foods, name) => foods.find((f) => f.name === name);

async function renderRecipe(id, servings) {
  const r = S.recipe = await api(`recipes/${id}${servings ? `?servings=${servings}` : ''}`);
  const times = [r.prep_min ? `prep ${mins(r.prep_min)}` : '', r.cook_min ? `cook ${mins(r.cook_min)}` : ''].filter(Boolean).join(' · ');
  view.innerHTML = `<div class="stack">
    <a class="back" href="#recipes">‹ All recipes</a>
    <div class="recipe-head">
      ${r.photo ? `<button type="button" class="recipe-photo" data-action="lightbox" data-id="${r.photo}" aria-label="See the photo full size"${bg(r.photo)}></button>` : ''}
      <div class="recipe-main">
        <h1 class="recipe-name">${esc(r.name)}</h1>
        ${times ? `<span class="counts">${times}</span>` : ''}
        ${r.description ? `<p class="prose">${esc(r.description)}</p>` : ''}
        ${r.tags.length ? `<div class="tags">${r.tags.map((t) => `<span class="tag">${esc(t)}</span>`).join('')}</div>` : ''}
        ${sourceHTML(r.source)}
        ${known(r) ? `<dl class="macros" aria-label="Nutrition per serving">${MACROS.map(([k, l, u]) => `<div><dt>${l}</dt><dd>${r[k] == null ? '–' : Math.round(r[k]) + (u === 'g' ? 'g' : '')}</dd></div>`).join('')}</dl><span class="small muted">Per serving${r.estimated ? ', estimated from the ingredients' : ''}</span>` : ''}
        ${workingHTML(r)}
        <div class="row">
          <button type="button" class="btn btn-primary" data-action="plan-recipe">Add to plan</button>
          <a class="btn" href="#cook/${r.id}/${r.for}">Start cooking</a>
          <button type="button" class="icon-btn star ${r.favourite ? 'on' : ''}" data-action="favourite" aria-pressed="${!!r.favourite}" aria-label="Favourite">${icon('star')}</button>
          <a class="icon-btn" href="#recipe/${r.id}/edit" aria-label="Edit recipe">${icon('edit')}</a>
        </div>
        ${r.planned.length ? `<span class="small muted">Planned for ${r.planned.map((p) => dayWord(p.date)).join(', ')}</span>` : ''}
      </div>
    </div>
    ${r.photos.length > 1 ? `<div class="photos">${r.photos.slice(1).map((p) => `<button type="button" class="photo" style="border:0;cursor:zoom-in;background-image:url('api/photos/${p}?thumb=1')" data-action="lightbox" data-id="${p}" aria-label="See photo"></button>`).join('')}</div>` : ''}
    <div class="recipe-cols">
      <section class="panel"><div class="section-head"><h2 class="section">Ingredients</h2>
        <div class="serves"><span class="sub">Serves</span><button type="button" class="icon-btn" data-action="serves" data-n="-1" aria-label="Fewer servings">${icon('minus')}</button>
          <output aria-label="Servings">${r.for}</output>
          <button type="button" class="icon-btn" data-action="serves" data-n="1" aria-label="More servings">${icon('plus')}</button></div></div>
        ${r.for !== r.servings ? `<span class="small muted">Scaled from the original ${r.servings}. Amounts in the method aren't changed.</span>` : ''}
        ${r.lines.length ? `<ul class="ings">${r.lines.map((l) => `<li class="${l.heading ? 'h' : ''}">${esc(l.text)}</li>`).join('')}</ul>` : '<span class="muted">No ingredients yet.</span>'}
      </section>
      <div class="stack"><section class="panel"><h2 class="section">Method</h2>
        ${r.method.length ? `<ol class="steps">${r.method.map((s) => `<li><span>${esc(s)}</span></li>`).join('')}</ol>` : '<span class="muted">No method yet.</span>'}</section>
        ${r.notes ? `<section class="panel"><h2 class="section">Notes</h2><p class="prose">${esc(r.notes)}</p></section>` : ''}</div>
    </div></div>`;
}

async function renderEdit(id) {
  const draft = id ? null : S.draft;
  S.draft = null;
  const r = draft ? { ...draft, photos: [] } : id ? await api(`recipes/${id}`) : { name: '', description: '', servings: S.meta.default_servings, prep_min: '', cook_min: '', ingredients: '', steps: '', notes: '', source: '', tags: [], photos: [] };
  view.innerHTML = `<form id="edit" class="stack" novalidate>
    <h1 class="section">${id ? 'Edit recipe' : draft ? 'Check it over' : 'New recipe'}</h1>
    ${draft ? `<p class="callout">Not saved yet. ${draft.warning ? `<strong>${esc(draft.warning)}</strong>` : 'Check the ingredients read properly, then press Save recipe.'}${draft.existing ? ` <strong>You already have this one:</strong> <a href="#recipe/${draft.existing.id}">${esc(draft.existing.name)}</a>.` : ''}</p>` : ''}
    <div class="edit-cols">
      <div class="panel">
        ${field('Name', `<input id="r-name" value="${esc(r.name)}" autocomplete="off" placeholder="e.g. Cottage pie">`)}
        ${field('Description', `<textarea id="r-desc" placeholder="Optional">${esc(r.description)}</textarea>`)}
        <div class="field-row">
          ${field('Serves', `<input id="r-serv" type="number" inputmode="numeric" min="1" max="100" value="${r.servings}">`)}
          ${field('Prep (min)', `<input id="r-prep" type="number" inputmode="numeric" min="0" value="${r.prep_min || ''}">`)}
          ${field('Cook (min)', `<input id="r-cook" type="number" inputmode="numeric" min="0" value="${r.cook_min || ''}">`)}
        </div>
        <div class="field" role="group" aria-label="What is it?"><span>What is it?</span><div class="row">${S.meta.types.map((t) => { const on = r.tags.some((x) => same(x, t)); return `<button type="button" class="chip ${on ? 'on' : ''}" aria-pressed="${on}" data-type="${t}">${t}</button>`; }).join('')}</div></div>
        ${field('Other tags', `<input id="r-tags" value="${esc(r.tags.filter((t) => !isType(t)).join(', '))}" autocomplete="off" placeholder="e.g. quick, chicken, batch cook">`)}
        ${S.meta.tags.some((t) => !isType(t)) ? `<div class="row">${S.meta.tags.filter((t) => !isType(t)).map((t) => `<button type="button" class="chip" data-addtag="${esc(t)}">+ ${esc(t)}</button>`).join('')}</div>` : ''}
        ${field('Where it\'s from', `<input id="r-source" value="${esc(r.source)}" autocomplete="off" placeholder="A web link, a book, Mum">`)}
        ${S.meta.nutrition ? `<div class="field" role="group" aria-label="Nutrition per serving"><span>Nutrition per serving (optional)</span>
          <div class="field-row macro-row">${MACROS.map(([k, l, u]) => field(`${l}${u === 'g' ? ' (g)' : ''}`, `<input id="r-${k}" type="number" inputmode="decimal" min="0" max="10000" step="any" value="${r.estimated ? '' : r[k] ?? ''}">`)).join('')}</div>
          <span class="small muted">Leave these blank to estimate them from the ingredients.</span>
          ${id && /^https?:/.test(r.source) ? '<div><button type="button" class="btn btn-sm" id="r-lookup">Get these from the website</button></div>' : ''}</div>` : ''}
        <div class="photos">${draft?.photo_url ? `<span class="photo" id="web-photo"><img src="${esc(draft.photo_url)}" alt="Photo from the website" referrerpolicy="no-referrer"><button type="button" class="del" id="drop-photo" aria-label="Don't use this photo">${icon('x', 14)}</button></span>` : ''}${r.photos.map((p) => `<span class="photo"${bg(p)}><button type="button" class="del" data-action="del-photo" data-id="${p}" aria-label="Delete photo">${icon('x', 14)}</button></span>`).join('')}
          <label class="photo-add">${icon('camera')}<span id="photo-label">Add photos</span><input id="r-photos" type="file" accept="image/*" multiple></label></div>
      </div>
      <div class="panel">
        ${field('Ingredients, one per line', `<textarea id="r-ings" rows="11" placeholder="500g beef mince&#10;2 onions, chopped&#10;2 x 400g tins chopped tomatoes&#10;1 tbsp olive oil&#10;# Topping&#10;1kg potatoes">${esc(r.ingredients)}</textarea>`)}
        <div class="preview" id="preview" hidden></div>
      </div>
    </div>
    <div class="panel">
      ${field('Method, one step per line', `<textarea id="r-steps" rows="9" placeholder="Brown the mince in a large pan.&#10;Add the onions and cook for 5 minutes.">${esc(r.steps)}</textarea>`)}
      ${field('Notes', `<textarea id="r-notes" placeholder="e.g. Freezes well. Use less salt next time.">${esc(r.notes)}</textarea>`)}
    </div>
    <div class="form-foot">${id ? '<button type="button" class="btn btn-danger" data-action="del-recipe">Delete</button><span class="spacer"></span>' : ''}
      <a class="btn" href="${id ? `#recipe/${id}` : '#recipes'}">Cancel</a><button type="submit" class="btn btn-primary">Save recipe</button></div>
  </form>`;

  let timer, turn = 0;
  const preview = async () => {
    const mine = ++turn;
    const text = $('#r-ings').value;
    const lines = text.trim() ? await post('parse', { text }) : [];
    const box = $('#preview');
    if (mine !== turn || !box) return;
    box.hidden = !lines.length;
    box.innerHTML = '<span class="sub">How the shopping list will read it</span>' + lines.map((l) => l.heading ? `<span class="h">${esc(l.name)}</span>` : `<div><b>${esc(l.amount || '–')}</b><span>${esc(l.name)}</span><i>${esc(l.aisle)}</i></div>`).join('');
  };
  $('#r-ings').addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => preview().catch(() => {}), 350); });
  preview().catch(() => {});
  $('#r-lookup')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const got = await post('import', { url: val('r-source') });
      if (MACROS.some(([k]) => got[k] != null)) {
        MACROS.forEach(([k]) => { if (got[k] != null && $(`#r-${k}`)) $(`#r-${k}`).value = got[k]; });
        toast('Filled in. Press Save recipe to keep them');
      } else toast('That page doesn\'t list its nutrition', true);
    } catch (err) { fail(err); } finally { btn.disabled = false; }
  });
  $('#drop-photo')?.addEventListener('click', () => $('#web-photo').remove());
  $('#r-photos').addEventListener('change', (e) => { $('#photo-label').textContent = e.target.files.length ? `${plural(e.target.files.length, 'photo')} to add` : 'Add photos'; });
  $('#edit').addEventListener('click', (e) => {
    const type = e.target.closest('[data-type]');
    if (type) type.setAttribute('aria-pressed', type.classList.toggle('on'));
    const t = e.target.closest('[data-addtag]');
    if (!t) return;
    const have = val('r-tags').split(',').map((x) => x.trim()).filter(Boolean);
    if (!have.some((x) => x.toLowerCase() === t.dataset.addtag.toLowerCase())) $('#r-tags').value = [...have, t.dataset.addtag].join(', ');
  });
  $('#edit').addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = $('#edit [type=submit]');
    if (btn.disabled) return;
    if (!val('r-name')) { $('#r-name').focus(); return toast('Give the recipe a name', true); }
    btn.disabled = true;
    const data = { name: val('r-name'), description: val('r-desc'), servings: +val('r-serv') || 1, prep_min: Math.round(+val('r-prep')) || 0, cook_min: Math.round(+val('r-cook')) || 0,
      ingredients: val('r-ings'), steps: val('r-steps'), notes: val('r-notes'), source: val('r-source'), tags: [...$$('#edit [data-type].on').map((b) => b.dataset.type), ...val('r-tags').split(',')] };
    MACROS.forEach(([k]) => { const el = $(`#r-${k}`); data[k] = el ? (el.value === '' ? null : +el.value) : r[k] ?? null; });
    const files = [...$('#r-photos').files];
    let photoError = '';
    try {
      const rid = id || (await post('recipes', data)).id;
      if (id) await put(`recipes/${id}`, data);
      if (draft?.photo_url && $('#web-photo')) {
        toast('Fetching the photo…');
        try { await post(`recipes/${rid}/photo-from-web`, { url: draft.photo_url }); } catch (err) { photoError = err.message; }
      }
      if (files.length) {
        const fd = new FormData();
        files.forEach((f) => fd.append('files', f));
        toast('Uploading photos…');
        try { await api(`recipes/${rid}/photos`, { method: 'POST', form: fd }); } catch (err) { fail(new Error(`Recipe saved, but not the photos: ${err.message}`)); await refreshShared(); location.hash = `#recipe/${rid}`; return; }
      }
      await refreshShared();
      if (photoError) toast(`Recipe saved without its photo. ${photoError}`, true); else toast('Saved');
      location.hash = `#recipe/${rid}`;
    } catch (err) { fail(err); btn.disabled = false; }
  });
  if (!id && matchMedia('(pointer: fine)').matches) $('#r-name').focus();
}

function importModal() {
  openModal('Import a recipe', `
    ${field('Link to the recipe or TikTok', '<input id="i-url" type="url" inputmode="url" autocomplete="off" placeholder="https://www.bbcgoodfood.com/recipes/…">')}
    <details id="i-more"><summary>Or paste the recipe's text</summary><div class="stack" style="gap:10px;padding-top:12px">
      <p class="muted small">For sites that won't import. Copy from the title down to the end of the method.</p>
      ${field('Recipe text', '<textarea id="i-text" rows="9"></textarea>')}</div></details>
    <p class="err" id="i-err" role="alert" hidden></p>`,
  '<button type="submit" class="btn btn-primary" id="i-go">Read the recipe</button>', {
    submit: async () => {
      const err = $('#i-err');
      err.hidden = true;
      $('#i-go').textContent = 'Reading…';
      try {
        const draft = await post('import', { url: val('i-url'), text: val('i-text') });
        if (!$('#modal').open || !$('#i-go')) return; // closed while it was reading
        S.draft = draft;
        closeModal();
        if (location.hash === '#new') route(); else location.hash = '#new';
      } catch (e) {
        if (!$('#i-err')) return;
        err.textContent = e.message;
        err.hidden = false;
        if (/paste the/i.test(e.message)) $('#i-more').open = true;
      } finally { if ($('#i-go')) $('#i-go').textContent = 'Read the recipe'; }
    },
  });
  $('#i-url').focus();
}

/* ------------------------------------------------------------------ cooking view */
let wake = null;
async function keepAwake(on) {
  try {
    if (on && !wake && document.visibilityState === 'visible') { wake = await navigator.wakeLock.request('screen'); wake.addEventListener('release', () => { wake = null; }); }
    if (!on && wake) await wake.release();
  } catch (_) { /* not every browser allows it */ }
}

async function renderCook(id, servings) {
  const r = await api(`recipes/${id}${servings ? `?servings=${servings}` : ''}`);
  view.innerHTML = `<div class="cook">
    <div class="cook-head"><div><h1 class="cook-name">${esc(r.name)}</h1><span class="counts">for ${r.for}</span></div><a class="btn" href="#recipe/${r.id}/${r.for}">Finish</a></div>
    <div class="cook-cols">
      <section class="panel cook-ings" style="gap:0"><h2 class="section" style="padding-bottom:10px">Ingredients</h2>${r.lines.map((l) => l.heading ? `<div class="h">${esc(l.text)}</div>` : `<button type="button" data-action="cook-ing" aria-pressed="false">${esc(l.text)}</button>`).join('') || '<span class="muted">None listed.</span>'}</section>
      <section class="stack" style="gap:12px" aria-label="Method">
        ${r.for !== r.servings ? `<p class="muted">Written for ${r.servings}, so amounts mentioned in the steps are the original ones. The ingredients list is scaled.</p>` : ''}
        ${r.method.map((s, i) => `<button type="button" class="cook-step ${i ? '' : 'now'}" data-action="cook-step"><b>${i + 1}</b><span>${esc(s)}</span></button>`).join('') || '<p class="muted">This recipe has no method yet.</p>'}
        ${r.method.length ? '<p class="muted small">Tap a step when it\'s done.</p>' : ''}
        ${r.notes ? `<div class="panel"><h2 class="section">Notes</h2><p class="prose">${esc(r.notes)}</p></div>` : ''}
      </section></div></div>`;
  keepAwake(true);
}

/* ------------------------------------------------------------------ shopping */
function shopRow(i) {
  return `<div class="shop-item ${i.state === 'done' ? 'done' : ''}">
    <button type="button" class="tick" data-action="tick" data-key="${esc(i.key)}" aria-pressed="${i.state === 'done'}">
      <span class="tick-box">${icon('tick', 20, 3)}</span>
      <span class="shop-main"><span class="shop-line"><span class="shop-name">${esc(i.name)}</span><span class="shop-amt">${esc(i.amount)}</span></span>
        ${i.more ? '<span class="more-flag">You need more than when you ticked this</span>' : ''}
        ${i.sources.length ? `<span class="shop-for">${esc(i.sources.join(', '))}</span>` : ''}</span></button>
    <button type="button" class="icon-btn" data-action="shop-more" data-key="${esc(i.key)}" aria-label="Options for ${esc(i.name)}">${icon('dots', 20, 3)}</button></div>`;
}

function drawShop() {
  const { items, meals, week } = S.shop;
  const todo = items.filter((i) => !i.state);
  const done = items.filter((i) => i.state === 'done');
  const have = items.filter((i) => i.state === 'have');
  const total = todo.length + done.length;
  const groups = S.meta.aisles.map((a) => [a, todo.filter((i) => i.aisle === a)]).filter(([, l]) => l.length);
  const openHave = $('#have')?.open;
  $('#shop-list').innerHTML = `
    ${total ? `<div class="stack" style="gap:6px"><span class="counts" role="status">${todo.length ? `${todo.length} to get · ${done.length} of ${total} ticked` : 'All done. Go home.'}</span><div class="progress"><i style="width:${Math.round(done.length / total * 100)}%"></i></div></div>` : ''}
    ${!items.length ? `<div class="empty">${icon('cart', 44, 1.6)}<div>${meals ? 'The recipes planned for this week have no ingredients yet.' : '<strong>Nothing to buy yet.</strong><br>Plan some recipes for this week and their ingredients turn up here, or add your own bits above.'}</div>${meals ? '' : `<a class="btn btn-primary" href="#plan/${week}">Plan the week</a>`}</div>` : ''}
    ${groups.map(([a, l]) => `<section class="aisle"><h2 class="sub">${a}</h2>${l.map(shopRow).join('')}</section>`).join('')}
    ${done.length ? `<section class="aisle"><h2 class="sub">In the trolley</h2>${done.map(shopRow).join('')}</section>` : ''}
    ${have.length ? `<details class="panel" id="have" ${openHave ? 'open' : ''}><summary>Already in the cupboard (${have.length})</summary>
      ${have.map((i) => `<div class="section-head"><span>${esc(i.name)} <span class="muted small">${esc(i.amount)}</span></span><button type="button" class="btn btn-sm" data-action="need" data-key="${esc(i.key)}">We've run out</button></div>`).join('')}</details>` : ''}`;
}

async function renderShopping(week) {
  S.shop = await api('shopping' + (week ? `?week=${week}` : ''));
  view.innerHTML = `<div class="stack shop"><div class="section-head">${weekNav('shopping', S.shop.week)}
      <button type="button" class="btn btn-sm" data-action="copy-list">Copy list</button></div>
    <form class="addbar" id="addbar"><input id="extra" autocomplete="off" enterkeyhint="done" placeholder="Add something else, e.g. bin bags" aria-label="Add something else"><button class="btn btn-primary" type="submit">Add</button></form>
    <div id="shop-list" class="stack"></div></div>`;
  drawShop();
  $('#addbar').addEventListener('submit', async (e) => {
    e.preventDefault();
    const text = val('extra');
    if (!text) return;
    $('#extra').value = '';
    try { await post('extras', { week: S.shop.week, text }); await reloadShop(); } catch (err) { $('#extra').value = text; fail(err); }
  });
}
let shopTurn = 0;
async function reloadShop() {
  const mine = ++shopTurn;
  const fresh = await api(`shopping?week=${S.shop.week}`);
  if (mine !== shopTurn || !$('#shop-list') || fresh.week !== S.shop.week) return;
  if (JSON.stringify(fresh) !== JSON.stringify(S.shop)) { S.shop = fresh; drawShop(); }
}
async function setItem(i, state) {
  shopTurn += 1; // ignore any refresh already on its way
  const was = i.state;
  i.state = state === 'need' ? '' : state;
  i.more = false;
  drawShop();
  try {
    if (i.extra) await put(`extras/${i.extra}`, { done: state === 'done', week: S.shop.week });
    else await put('shopping/state', { week: S.shop.week, key: i.key, state: state || (i.staple ? 'need' : '') });
    await reloadShop();
  } catch (err) { i.state = was; drawShop(); fail(err); }
}
/* two people can shop from the same list: pick up each other's ticks */
setInterval(() => { if ($('#shop-list') && document.visibilityState === 'visible' && !$('#modal').open) reloadShop().catch(() => {}); }, 8000);

function shopModal(i) {
  const aisle = field('Aisle', `<select id="s-aisle">${S.meta.aisles.map((a) => `<option ${a === i.aisle ? 'selected' : ''}>${a}</option>`).join('')}</select>`);
  const done = async (msg) => { closeModal(); toast(msg); await reloadShop(); };
  const foot = '<button type="submit" class="btn btn-primary">Save</button>';
  if (i.extra) {
    openModal(i.name, field('Item', `<input id="s-text" value="${esc(i.name)}" autocomplete="off">`) + aisle,
      '<button type="button" class="btn btn-danger" data-act="remove">Remove</button><span class="spacer"></span>' + foot, {
        submit: async () => { await put(`extras/${i.extra}`, { text: val('s-text'), aisle: $('#s-aisle').value }); await done('Saved'); },
        remove: async () => { await del(`extras/${i.extra}`); await done('Removed'); },
      });
    return;
  }
  openModal(i.name, `<p>${esc(i.amount || 'Some')} for ${esc(i.sources.join(', '))}</p>
    <div class="row"><button type="button" class="btn" data-act="have">Already got it</button>
      <button type="button" class="btn" data-act="staple">${i.staple ? 'Stop skipping it every week' : 'Always got it in'}</button></div>${aisle}`, foot, {
    submit: async () => { await put('shopping/item', { key: i.key, aisle: $('#s-aisle').value }); await done('Saved. It\'ll go there from now on'); },
    have: async () => { closeModal(); await setItem(i, 'have'); },
    staple: async () => {
      await put('shopping/item', { key: i.key, staple: !i.staple });
      await put('shopping/state', { week: S.shop.week, key: i.key, state: '' });
      await done(i.staple ? 'It\'ll be on the list from now on' : 'It\'ll be skipped unless you say you\'ve run out');
    },
  });
}

async function copyList() {
  const todo = S.shop.items.filter((i) => !i.state);
  if (!todo.length) return toast('Nothing left to copy');
  const text = S.meta.aisles.map((a) => [a, todo.filter((i) => i.aisle === a)]).filter(([, l]) => l.length)
    .map(([a, l]) => `${a}\n${l.map((i) => `- ${i.name}${i.amount ? ` (${i.amount})` : ''}`).join('\n')}`).join('\n\n');
  try { await navigator.clipboard.writeText(text); } catch (_) { // blocked over plain http
    const t = document.createElement('textarea');
    t.value = text; t.style.position = 'fixed'; t.style.opacity = '0';
    document.body.append(t); t.select();
    const ok = document.execCommand('copy');
    t.remove();
    if (!ok) return toast('Your browser blocked copying', true);
  }
  toast('List copied');
}

/* ------------------------------------------------------------------ clicks */
const ACTIONS = {
  'close-modal': closeModal,
  'add-meal': (el) => mealModal({ date: el.dataset.date }),
  'edit-meal': (el) => mealModal({ entry: S.plan.days.flatMap((d) => d.entries).find((e) => e.id === +el.dataset.id) }),
  import: importModal,
  'plan-recipe': () => mealModal({ date: S.meta.today, recipe: S.recipe }),
  random: (el) => randomDinner(el.dataset.date),
  tag: (el) => { S.find.tag = el.dataset.tag; renderRecipes(); },
  serves: (el) => {
    const n = Math.min(100, Math.max(1, S.recipe.for + +el.dataset.n));
    history.replaceState(null, '', `#recipe/${S.recipe.id}/${n}`);
    return renderRecipe(S.recipe.id, n);
  },
  favourite: async (el) => {
    const on = !S.recipe.favourite;
    await put(`recipes/${S.recipe.id}/favourite`, { favourite: on });
    S.recipe.favourite = on;
    el.classList.toggle('on', on);
    el.setAttribute('aria-pressed', on);
  },
  'del-recipe': async (el) => {
    if (!armed(el)) return;
    await del(`recipes/${location.hash.split('/')[1]}`);
    toast('Recipe deleted');
    location.hash = '#recipes';
  },
  'del-photo': async (el) => { if (armed(el)) { await del(`photos/${el.dataset.id}`); el.closest('.photo').remove(); } },
  'fix-food': (el) => foodModal(S.recipe.working.find((w) => w.key === el.dataset.key)),
  lightbox: (el) => { $('#lightbox-img').src = `api/photos/${el.dataset.id}`; $('#lightbox').showModal(); },
  'close-lightbox': () => $('#lightbox').close(),
  'cook-ing': (el) => el.setAttribute('aria-pressed', el.classList.toggle('off')),
  'cook-step': (el) => {
    el.classList.toggle('off');
    const next = $('.cook-step:not(.off)');
    $$('.cook-step').forEach((s) => s.classList.toggle('now', s === next));
    if (el.classList.contains('off')) next?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  },
  tick: (el) => { const i = S.shop.items.find((x) => x.key === el.dataset.key); return setItem(i, i.state === 'done' ? '' : 'done'); },
  need: (el) => setItem(S.shop.items.find((x) => x.key === el.dataset.key), 'need'),
  'shop-more': (el) => shopModal(S.shop.items.find((x) => x.key === el.dataset.key)),
  'copy-list': copyList,
};
document.addEventListener('click', async (e) => {
  const act = e.target.closest('[data-act]');
  if (act) { try { await modalActs[act.dataset.act]?.(); } catch (err) { fail(err); } return; }
  const el = e.target.closest('[data-action]');
  if (!el) return;
  try { await ACTIONS[el.dataset.action]?.(el); } catch (err) { fail(err); }
});
$('#lightbox').addEventListener('click', (e) => { if (e.target.id === 'lightbox') $('#lightbox').close(); });

/* ------------------------------------------------------------------ routing */
let routeTurn = 0;
let lastHash = null;
async function route() {
  const mine = ++routeTurn;
  const [name, a, b] = location.hash.slice(1).split('/');
  const tab = { recipe: 'recipes', new: 'recipes', cook: '', recipes: 'recipes', shopping: 'shopping' }[name] ?? 'plan';
  try {
    await refreshShared();
    if (mine !== routeTurn) return;
    if (name === 'recipes') renderRecipes();
    else if (name === 'new') await renderEdit(null);
    else if (name === 'recipe' && b === 'edit') await renderEdit(+a);
    else if (name === 'recipe') await renderRecipe(+a, +b || 0);
    else if (name === 'cook') await renderCook(+a, +b || 0);
    else if (name === 'shopping') await renderShopping(a);
    else await renderPlan(name === 'plan' ? a : '');
  } catch (err) {
    view.innerHTML = `<div class="empty"><div><strong>That didn't load.</strong><br>${esc(err.message)}</div><a class="btn" href="#plan">Back to the plan</a></div>`;
  }
  document.body.classList.toggle('cooking', name === 'cook');
  if (name !== 'cook') keepAwake(false);
  $$('.tabs a').forEach((t) => { const on = t.dataset.tab === tab; t.classList.toggle('active', on); if (on) t.setAttribute('aria-current', 'page'); else t.removeAttribute('aria-current'); });
  if (lastHash !== location.hash) window.scrollTo(0, 0);
  lastHash = location.hash;
}
window.addEventListener('hashchange', () => { if ($('#modal').open) closeModal(); route(); });
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState !== 'visible') return;
  const name = location.hash.slice(1).split('/')[0];
  if (name === 'cook') keepAwake(true);
  else if (['', 'plan', 'shopping'].includes(name) && !$('#modal').open && document.activeElement?.id !== 'extra') route();
});
route();
