// Small behaviours for the PeerNet pages. No libraries, nothing loaded from outside.
'use strict';

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const csrf = $('meta[name="csrf-token"]')?.content || '';

async function send(url, body, method = 'POST') {
  const isForm = body instanceof FormData;
  let response;
  try {
    response = await fetch(url, {
      method,
      headers: { 'X-CSRFToken': csrf, ...(isForm ? {} : { 'Content-Type': 'application/json' }) },
      body: isForm ? body : JSON.stringify(body || {}),
    });
  } catch {
    throw new Error('The server cannot be reached. Please check your connection.');
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(response.status === 403 && /CSRF/.test(data.error || '')
      ? 'This page is out of date. Please reload it and try again.'
      : data.error || 'Something went wrong. Please try again.');
  }
  return data;
}

/** Run an action once, show its error next to the button, and block double clicks. */
async function act(button, errorBox, action) {
  if (button.disabled) return;
  button.disabled = true;
  if (errorBox) errorBox.textContent = '';
  try {
    await action();
  } catch (error) {
    if (errorBox) errorBox.textContent = error.message; else alert(error.message);
    button.disabled = false;
  }
}

// ── Plain JSON forms: <form data-post="/url" data-go="/next"> ─────────
$$('form[data-post]').forEach((form) => form.addEventListener('submit', (event) => {
  event.preventDefault();
  if (form.dataset.confirm && !confirm(form.dataset.confirm)) return;
  act($('[type=submit]', form), $('.form-error', form), async () => {
    await send(form.dataset.post, Object.fromEntries(new FormData(form)));
    location.href = form.dataset.go || location.href;
  });
}));

// The secret part of a password link stands after the #, which browsers never send to a server.
$$('[data-from-address]').forEach((input) => { input.value = location.hash.slice(1); });

// ── Single buttons: <button data-action="/url" data-confirm="...">  ───
$$('button[data-action]').forEach((button) => button.addEventListener('click', () => {
  if (button.dataset.confirm && !confirm(button.dataset.confirm)) return;
  act(button, button.parentElement.querySelector('.form-error'), async () => {
    await send(button.dataset.action, JSON.parse(button.dataset.body || '{}'), button.dataset.method || 'POST');
    if (button.dataset.go) location.href = button.dataset.go; else location.reload();
  });
}));

$$('[data-open]').forEach((button) => button.addEventListener('click', () => $(button.dataset.open).showModal()));
$$('[data-close]').forEach((button) => button.addEventListener('click', () => button.closest('dialog').close()));
$$('select[data-submit]').forEach((select) => select.addEventListener('change', () => select.form.submit()));

// ── Choosing the reviewers ────────────────────────────────────────────
function setUpPicker(root) {
  const setup = JSON.parse($('script[type="application/json"]', root).textContent);
  const list = $('.panel-list', root);
  const people = new Map(setup.people.map((person) => [person.id, person]));
  let chosen = setup.chosen.filter((item) => people.has(item.id));

  const element = (tag, properties = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), properties);
    node.append(...children);
    return node;
  };

  function draw() {
    list.replaceChildren(...chosen.map((item, index) => {
      const person = people.get(item.id);
      const about = element('div', {}, element('b', { textContent: person.name }),
        element('div', { className: 'quiet small', textContent: person.description }));
      let model;
      if (setup.models.length > 1) {
        model = element('select', { ariaLabel: `AI model for ${person.name}` },
          ...setup.models.map((option) => element('option', {
            value: option.name, textContent: option.label + (option.ready ? '' : ' (not available)'), disabled: !option.ready,
          })));
        if (!item.model) item.model = (setup.models.find((option) => option.ready) || setup.models[0]).name;
        model.value = item.model;
        model.addEventListener('change', () => { item.model = model.value; });
      } else {
        model = element('span', { className: 'quiet model-name', textContent: setup.models[0]?.label || '' });
      }
      const remove = element('button', { type: 'button', className: 'link', textContent: 'Remove' });
      remove.ariaLabel = `Remove ${person.name}`;
      remove.addEventListener('click', () => { chosen.splice(index, 1); draw(); });
      return element('li', {}, about, model, remove);
    }));
    $$('.add-reviewer button', root).forEach((button) => { button.disabled = chosen.length >= setup.maximum; });
    const count = $('.panel-count', root);
    count.textContent = chosen.length < setup.minimum
      ? `Choose at least ${setup.minimum} reviewers.`
      : `${chosen.length} of at most ${setup.maximum} reviewers.`;
  }
  $$('.add-reviewer button', root).forEach((button) => button.addEventListener('click', () => {
    chosen.push({ id: button.dataset.id, model: '' });
    draw();
  }));
  draw();
  return { value: () => chosen, valid: () => chosen.length >= setup.minimum, message: `Choose at least ${setup.minimum} reviewers.` };
}

function rememberPanel(panel) {
  return send('/api/reviewers/panel', { panel }).catch(() => {});
}

// ── Adding a paper or a new version ───────────────────────────────────
$$('form[data-upload]').forEach((form) => {
  const pickerRoot = $('.picker', form);
  const picker = pickerRoot && setUpPicker(pickerRoot);
  const now = $('[name=review_now]', form);
  const file = $('[name=file]', form);
  const drop = $('.drop', form);

  const showKind = () => {
    const kind = $('[name=kind]:checked', form).value;
    $$('[data-kind]', form).forEach((part) => { part.hidden = !part.dataset.kind.split(' ').includes(kind); });
  };
  $$('[name=kind]', form).forEach((input) => input.addEventListener('change', showKind));
  showKind();

  const showFile = () => {
    const chosen = file.files[0];
    $('b', drop).textContent = chosen ? chosen.name : drop.dataset.empty;
    $('span', drop).textContent = chosen ? `${chosen.size < 1048576 ? `${Math.ceil(chosen.size / 1024)} KB` : `${(chosen.size / 1048576).toFixed(1)} MB`}. Choose another file` : drop.dataset.hint;
  };
  file.addEventListener('change', showFile);
  ['dragover', 'dragleave', 'drop'].forEach((name) => drop.addEventListener(name, (event) => {
    event.preventDefault();
    drop.classList.toggle('over', name === 'dragover');
    if (name === 'drop' && event.dataTransfer.files.length) { file.files = event.dataTransfer.files; showFile(); }
  }));
  if (now && pickerRoot) {
    const toggle = () => { pickerRoot.hidden = !now.checked; };
    now.addEventListener('change', toggle);
    toggle();
  }

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const button = $('[type=submit]', form);
    const label = button.textContent;
    act(button, $('.form-error', form), async () => {
      const kind = $('[name=kind]:checked', form).value;
      const review = picker && (!now || now.checked);
      if (review && !picker.valid()) throw new Error(picker.message);
      if (kind === 'file' && !file.files.length) throw new Error('Please choose a file.');
      const data = new FormData(form);
      if (kind !== 'file') data.delete('file');
      if (kind !== 'id') data.delete('identifier');
      if (kind !== 'text') { data.delete('text'); data.delete('abstract'); }
      data.set('panel', review ? JSON.stringify(picker.value()) : '');
      button.textContent = 'Sending...';
      try {
        const answer = await send(form.dataset.upload, data);
        if (review) await rememberPanel(picker.value());
        location.href = form.dataset.go || `/paper/${answer.paper.paper_id}`;
      } catch (error) {
        button.textContent = label;
        throw error;
      }
    });
  });
});

// ── Starting a review on an existing paper ────────────────────────────
$$('form[data-run]').forEach((form) => {
  const picker = setUpPicker($('.picker', form));
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    act($('[type=submit]', form), $('.form-error', form), async () => {
      if (!picker.valid()) throw new Error(picker.message);
      await send(form.dataset.run, { panel: picker.value() });
      await rememberPanel(picker.value());
      location.href = form.dataset.go;
    });
  });
});

// ── Waiting for the reading or the review to finish ───────────────────
const waiting = $('[data-watch]');
if (waiting) {
  const words = { waiting: 'Waiting', reading: 'Reading', done: 'Finished', failed: 'Failed' };
  const check = async () => {
    try {
      const response = await fetch(waiting.dataset.watch);
      if (response.ok) {
        const state = await response.json();
        if (!['processing', 'reviewing'].includes(state.status)) return location.reload();
        if (state.status !== waiting.dataset.status) return location.reload();
        const step = $('.step', waiting);
        step.textContent = state.status === 'processing' ? (state.message || 'Reading the paper') : state.run.current_step;
        if (state.status === 'reviewing') {
          $('.progress span', waiting).style.width = `${state.run.progress}%`;
          Object.entries(state.run.reviewer_states).forEach(([key, value]) => {
            const cell = $(`[data-reviewer="${key}"]`, waiting);
            if (cell) cell.textContent = value.error || (value.state === 'reading' && value.step) || words[value.state];
          });
        }
      }
    } catch { /* try again at the next turn */ }
    setTimeout(check, 2500);
  };
  setTimeout(check, 1500);
}

// ── Building a reviewer ───────────────────────────────────────────────
const builder = $('#builder');
if (builder) {
  const form = $('form', builder);
  let timer;
  const read = () => {
    const persona = Object.fromEntries(new FormData(form));
    $$('input[type=range]', form).forEach((slider) => { persona[slider.name] = Number(slider.value) / 100; });
    return persona;
  };
  const preview = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const persona = read();
      if (persona.name.trim().length < 2) persona.name = 'New reviewer';
      const answer = await send('/api/reviewers/preview', persona).catch(() => null);
      if (answer) $('.instructions', form).textContent = answer.instructions;
    }, 200);
  };
  const open = (persona, id) => {
    form.reset();
    form.dataset.id = id || '';
    $('h2', builder).textContent = id ? 'Change this reviewer' : 'New reviewer';
    ['name', 'expertise', 'instructions'].forEach((name) => { if (persona[name]) form.elements[name].value = persona[name]; });
    $$('input[type=range]', form).forEach((slider) => {
      const value = (persona.traits || persona)[slider.name];
      slider.value = Math.round((value ?? 0.5) * 100);
    });
    $('.form-error', form).textContent = '';
    preview();
    builder.showModal();
  };
  form.addEventListener('input', preview);
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    act($('[type=submit]', form), $('.form-error', form), async () => {
      const id = form.dataset.id;
      await send(`/api/reviewers${id ? `/${id}` : ''}`, read(), id ? 'PUT' : 'POST');
      location.reload();
    });
  });
  $$('[data-build]').forEach((button) => button.addEventListener('click', () => {
    const persona = JSON.parse(button.dataset.build);
    if (button.dataset.copy !== undefined) persona.name = `${persona.name} (copy)`;
    open(persona, button.dataset.id);
  }));
}

// ── Administration ────────────────────────────────────────────────────
$$('input[data-person]').forEach((box) => box.addEventListener('change', async () => {
  box.disabled = true;
  try {
    await send(`/api/admin/people/${box.dataset.person}`, { [box.name]: box.checked });
  } catch (error) {
    box.checked = !box.checked;
    alert(error.message);
  }
  box.disabled = false;
}));
const linkDialog = $('#password-link');
$$('[data-password-link]').forEach((button) => button.addEventListener('click', () => act(button, null, async () => {
  const answer = await send(`/api/admin/people/${button.dataset.passwordLink}/password-link`);
  $('p', linkDialog).textContent = `Give this link to ${answer.name} in person or through a private channel. It works once, for ${answer.minutes} minutes. This action was recorded.`;
  $('input', linkDialog).value = answer.link;
  $('#copy-link').textContent = 'Copy link';
  linkDialog.showModal();
  button.disabled = false;
})));
if (linkDialog) $('#copy-link').addEventListener('click', async (event) => {
  $('input', linkDialog).select();
  try {
    await navigator.clipboard.writeText($('input', linkDialog).value);
    event.target.textContent = 'Copied';
  } catch { event.target.textContent = 'Press Ctrl+C to copy'; }
});
const recordButton = $('#check-record');
if (recordButton) recordButton.addEventListener('click', () => {
  const output = $('#record-result');
  act(recordButton, output, async () => {
    const answer = await send('/api/admin/record/check');
    output.className = `note ${answer.valid ? 'good' : 'bad'}`;
    output.replaceChildren();
    const lead = document.createElement('p');
    lead.textContent = answer.valid
      ? `All ${answer.entries} entries are intact. Nothing was changed since it was recorded.`
      : `${answer.errors.length} problem${answer.errors.length > 1 ? 's' : ''} found in ${answer.entries} entries.`;
    output.append(lead);
    const list = document.createElement('ul');
    list.className = 'plain-list';
    answer.errors.slice(0, 50).forEach((error) => {
      const item = document.createElement('li');
      item.textContent = `${error.seq ? `Entry ${error.seq}: ` : ''}${error.problem}. `;
      if (error.paper_id) {
        const link = document.createElement('a');
        link.href = `/paper/${encodeURIComponent(error.paper_id)}?tab=record`;
        link.textContent = 'Open the paper';
        item.append(link);
      }
      list.append(item);
    });
    if (answer.errors.length) output.append(list);
    recordButton.disabled = false;
  });
});
