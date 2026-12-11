'use strict';

// The task list talks to the Flask JSON API in /api/tasks. Nothing is
// rendered server-side beyond the empty shell, so this file owns the list.

const csrfToken = document.querySelector('meta[name="csrf-token"]').content;

const listEl = document.getElementById('task-list');
const emptyEl = document.getElementById('empty-state');
const errorEl = document.getElementById('error');
const bannerEl = document.getElementById('active-banner');
const bannerTitleEl = document.getElementById('active-title');
const template = document.getElementById('task-template');

let tasks = [];

function showError(message) {
  errorEl.textContent = message;
  errorEl.hidden = false;
}

function clearError() {
  errorEl.hidden = true;
}

async function api(method, path, body) {
  const options = {
    method,
    headers: { 'X-CSRFToken': csrfToken },
    credentials: 'same-origin',
  };
  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }

  const response = await fetch(path, options);

  if (response.status === 401 || response.redirected) {
    // The session expired; the server wants us back at the login page.
    window.location.href = '/login';
    throw new Error('Signed out');
  }
  if (!response.ok) {
    let message = 'Something went wrong (' + response.status + ')';
    try {
      const payload = await response.json();
      if (payload && payload.error) message = payload.error;
    } catch (ignored) { /* a non-JSON error body is fine */ }
    throw new Error(message);
  }
  if (response.status === 204) return null;
  return response.json();
}

function render() {
  listEl.replaceChildren();

  for (const task of tasks) {
    const node = template.content.firstElementChild.cloneNode(true);
    node.dataset.id = String(task.id);
    node.classList.toggle('done', task.done);
    node.classList.toggle('is-active', task.is_active);

    node.querySelector('.check i').className =
      task.done ? 'bi bi-check-circle-fill' : 'bi bi-circle';
    node.querySelector('.title').textContent = task.title;
    node.querySelector('.est').textContent = task.est_pomodoros;

    const activate = node.querySelector('.activate');
    activate.textContent = task.is_active ? 'Active' : 'Start';
    activate.classList.toggle('btn-outline-secondary', !task.is_active);
    activate.classList.toggle('btn-secondary', task.is_active);
    activate.disabled = task.done;

    listEl.append(node);
  }

  emptyEl.hidden = tasks.length > 0;

  const active = tasks.find((task) => task.is_active);
  bannerEl.hidden = !active;
  if (active) bannerTitleEl.textContent = active.title;
}

function replaceTask(updated) {
  tasks = tasks.map((task) => (task.id === updated.id ? updated : task));
  // Making one task active clears the flag on the rest; the server did that,
  // so mirror it here rather than refetching the whole list.
  if (updated.is_active) {
    tasks = tasks.map((task) =>
      task.id === updated.id ? task : { ...task, is_active: false }
    );
  }
  render();
}

async function load() {
  try {
    tasks = await api('GET', '/api/tasks');
    clearError();
    render();
  } catch (error) {
    showError(error.message);
  }
}

// ---------- add ----------

document.getElementById('add-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const titleEl = document.getElementById('new-title');
  const estEl = document.getElementById('new-est');
  const title = titleEl.value.trim();
  if (!title) return;

  try {
    const created = await api('POST', '/api/tasks', {
      title,
      est_pomodoros: Number(estEl.value) || 1,
    });
    tasks.push(created);
    titleEl.value = '';
    estEl.value = '1';
    clearError();
    render();
    titleEl.focus();
  } catch (error) {
    showError(error.message);
  }
});

// ---------- inline edit ----------

function startEditing(node, field) {
  const display = node.querySelector(field === 'title' ? '.title' : '.est');
  const input = node.querySelector(field === 'title' ? '.title-input' : '.est-input');
  const id = Number(node.dataset.id);
  const task = tasks.find((candidate) => candidate.id === id);
  if (!task) return;

  input.value = field === 'title' ? task.title : task.est_pomodoros;
  display.hidden = true;
  input.hidden = false;
  input.focus();
  if (field === 'title') input.select();

  let settled = false;

  async function commit(save) {
    if (settled) return;
    settled = true;
    input.hidden = true;
    display.hidden = false;

    const raw = input.value;
    const unchanged =
      field === 'title'
        ? raw.trim() === task.title
        : Number(raw) === task.est_pomodoros;
    if (!save || unchanged) return;

    try {
      const body =
        field === 'title'
          ? { title: raw.trim() }
          : { est_pomodoros: Number(raw) };
      replaceTask(await api('PATCH', '/api/tasks/' + id, body));
      clearError();
    } catch (error) {
      showError(error.message);
      render();
    }
  }

  input.addEventListener('blur', () => commit(true));
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      commit(true);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      commit(false);
    }
  });
}

// ---------- row actions ----------

listEl.addEventListener('click', async (event) => {
  const node = event.target.closest('.task');
  if (!node) return;
  const id = Number(node.dataset.id);
  const task = tasks.find((candidate) => candidate.id === id);
  if (!task) return;

  try {
    if (event.target.closest('.check')) {
      replaceTask(await api('PATCH', '/api/tasks/' + id, { done: !task.done }));
    } else if (event.target.closest('.activate')) {
      replaceTask(
        await api('PATCH', '/api/tasks/' + id, { is_active: !task.is_active })
      );
    } else if (event.target.closest('.delete')) {
      await api('DELETE', '/api/tasks/' + id);
      tasks = tasks.filter((candidate) => candidate.id !== id);
      render();
    } else if (event.target.closest('.title')) {
      startEditing(node, 'title');
      return;
    } else if (event.target.closest('.est')) {
      startEditing(node, 'est');
      return;
    } else {
      return;
    }
    clearError();
  } catch (error) {
    showError(error.message);
  }
});

listEl.addEventListener('keydown', (event) => {
  if (event.key !== 'Enter') return;
  const title = event.target.closest('.title');
  if (!title) return;
  event.preventDefault();
  startEditing(title.closest('.task'), 'title');
});

document.getElementById('clear-finished').addEventListener('click', async () => {
  try {
    await api('DELETE', '/api/tasks/finished');
    tasks = tasks.filter((task) => !task.done);
    clearError();
    render();
  } catch (error) {
    showError(error.message);
  }
});

// ---------- drag to reorder ----------

let draggedId = null;

listEl.addEventListener('dragstart', (event) => {
  const node = event.target.closest('.task');
  if (!node) return;
  draggedId = Number(node.dataset.id);
  node.classList.add('dragging');
  event.dataTransfer.effectAllowed = 'move';
  // Firefox refuses to start a drag without payload on the transfer.
  event.dataTransfer.setData('text/plain', node.dataset.id);
});

listEl.addEventListener('dragover', (event) => {
  const node = event.target.closest('.task');
  if (!node || draggedId === null) return;
  event.preventDefault();
  for (const other of listEl.children) other.classList.remove('drop-target');
  node.classList.add('drop-target');
});

listEl.addEventListener('dragleave', (event) => {
  const node = event.target.closest('.task');
  if (node) node.classList.remove('drop-target');
});

listEl.addEventListener('dragend', () => {
  draggedId = null;
  for (const node of listEl.children) {
    node.classList.remove('dragging', 'drop-target');
  }
});

listEl.addEventListener('drop', async (event) => {
  const node = event.target.closest('.task');
  if (!node || draggedId === null) return;
  event.preventDefault();

  const targetId = Number(node.dataset.id);
  if (targetId === draggedId) return;

  const before = tasks.slice();
  const moving = tasks.find((task) => task.id === draggedId);
  const remaining = tasks.filter((task) => task.id !== draggedId);
  const at = remaining.findIndex((task) => task.id === targetId);
  remaining.splice(at, 0, moving);
  tasks = remaining;
  render();

  try {
    await api('POST', '/api/tasks/reorder', {
      order: tasks.map((task) => task.id),
    });
    clearError();
  } catch (error) {
    // Put the list back the way the server still has it.
    tasks = before;
    render();
    showError(error.message);
  }
});

load();
