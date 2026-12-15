import * as THREE from './vendor/build/three.module.js';
import { OrbitControls } from './vendor/examples/jsm/controls/OrbitControls.js';
import { STLLoader } from './vendor/examples/jsm/loaders/STLLoader.js';
import { OBJLoader } from './vendor/examples/jsm/loaders/OBJLoader.js';
import { ThreeMFLoader } from './vendor/examples/jsm/loaders/3MFLoader.js';

const $ = id => document.getElementById(id);
let csrf = '';
let library = { projects: [], groups: [], files: [] };
let projectId = null;
let groupFilter = 'all';
let editingFile = null;
let dialogAction = null;
let previewCleanup = null;
let previewSequence = 0;
const pagesMode = location.hostname.endsWith('.github.io');
let apiBase = '';
let accessToken = '';

function message(text, error = false) {
  const element = $('message');
  element.textContent = text;
  element.classList.toggle('error', error);
  element.classList.remove('hidden');
  clearTimeout(message.timer);
  message.timer = setTimeout(() => element.classList.add('hidden'), 5000);
}

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  const label = theme === 'dark' ? 'Light theme' : 'Dark theme';
  $('theme-toggle').textContent = label;
  $('theme-toggle').setAttribute('aria-label', `Switch to ${label.toLowerCase()}`);
}

try {
  if (localStorage.getItem('layer-theme') === 'light') setTheme('light');
} catch {
  message('Theme preference could not be loaded.', true);
}
$('theme-toggle').addEventListener('click', () => {
  const theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  setTheme(theme);
  try { localStorage.setItem('layer-theme', theme); }
  catch { message('Theme preference could not be saved.', true); }
});

async function api(url, options = {}) {
  const headers = new Headers(options.headers || {});
  if (pagesMode && accessToken) headers.set('Authorization', `Bearer ${accessToken}`);
  if (!pagesMode && options.method && options.method !== 'GET') headers.set('X-CSRF-Token', csrf);
  if (options.json) {
    headers.set('Content-Type', 'application/json');
    options.body = JSON.stringify(options.json);
    delete options.json;
  }
  const response = await fetch(apiBase + url, { ...options, headers, credentials: pagesMode ? 'omit' : 'same-origin' });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    if (response.status === 401 && pagesMode && accessToken) {
      accessToken = '';
      showAuthenticated(false);
    }
    throw new Error(data.error || `Request failed (${response.status}).`);
  }
  return response.status === 204 ? null : response.json();
}

function showAuthenticated(authenticated) {
  $('login-view').classList.toggle('hidden', authenticated);
  $('app-view').classList.toggle('hidden', !authenticated);
  $('logout').classList.toggle('hidden', !authenticated);
}

async function refresh() {
  library = await api('/api/library');
  if (typeof projectId === 'number' && !library.projects.some(project => project.id === projectId)) {
    projectId = null;
    groupFilter = 'all';
  }
  render();
}

function addButton(text, title, action) {
  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = text;
  button.title = title;
  button.addEventListener('click', action);
  return button;
}

function sizeLabel(size) {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  if (size < 1024 * 1024 * 1024) return `${(size / 1024 / 1024).toFixed(1)} MB`;
  return `${(size / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

function render() {
  const project = library.projects.find(item => item.id === projectId);
  const groups = typeof projectId === 'number'
    ? library.groups.filter(item => item.project_id === projectId)
    : projectId === 'unassigned' ? [] : library.groups;
  const projects = $('project-list');
  projects.replaceChildren();
  for (const [label, value] of [['All files', null], ['No project', 'unassigned']]) {
    const button = addButton(label, label, () => { projectId = value; groupFilter = 'all'; render(); });
    button.className = `project-link${projectId === value ? ' active' : ''}`;
    if (projectId === value) button.setAttribute('aria-current', 'page');
    projects.append(button);
  }
  for (const item of library.projects) {
    const button = addButton('', item.name, () => {
      projectId = item.id;
      groupFilter = 'all';
      render();
    });
    button.className = `project-link${item.id === projectId ? ' active' : ''}`;
    if (item.id === projectId) button.setAttribute('aria-current', 'page');
    const symbol = document.createElement('span');
    symbol.className = 'project-symbol';
    symbol.textContent = '▧';
    const name = document.createElement('span');
    name.textContent = item.name;
    button.append(symbol, name);
    projects.append(button);
  }
  $('library-view').classList.remove('hidden');
  $('new-group').classList.toggle('hidden', !project);
  $('project-title').textContent = project ? project.name : projectId === 'unassigned' ? 'No project' : 'All files';
  $('project-description').textContent = project
    ? 'Your files, ready when you are.'
    : 'Browse your library. Uploads here are added without a project.';

  const select = $('group-filter');
  select.replaceChildren(new Option('All files', 'all'), new Option('Ungrouped', 'ungrouped'));
  for (const group of groups) {
    const parent = library.projects.find(item => item.id === group.project_id);
    select.add(new Option(project ? group.name : `${parent?.name || 'Project'} / ${group.name}`, String(group.id)));
  }
  if (!Array.from(select.options).some(option => option.value === groupFilter)) groupFilter = 'all';
  select.value = groupFilter;
  const text = id => $(id).value.trim().toLocaleLowerCase();
  const search = text('search-filter');
  const tag = text('tag-filter');
  const brand = text('brand-filter');
  const status = text('status-filter');
  const from = $('date-from').value;
  const to = $('date-to').value;
  const matches = (value, query) => value.toLocaleLowerCase().includes(query);
  const files = library.files.filter(file => {
    const date = new Date(file.created * 1000);
    const day = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
    const locationMatches = projectId === null || (projectId === 'unassigned' ? file.project_id === null : file.project_id === projectId);
    const groupMatches = groupFilter === 'all' || (groupFilter === 'ungrouped' ? file.group_id === null : String(file.group_id) === groupFilter);
    const searchMatches = [file.name, file.brand, file.status, ...file.tags].some(value => matches(value, search));
    return locationMatches && groupMatches && searchMatches &&
      (!tag || file.tags.some(value => matches(value, tag))) &&
      matches(file.brand, brand) && matches(file.status, status) &&
      (!from || day >= from) && (!to || day <= to);
  });
  $('file-count').textContent = files.length;
  $('empty-files').classList.toggle('hidden', files.length > 0);
  const list = $('file-list');
  list.replaceChildren();
  for (const file of files) {
    const row = document.createElement('div');
    row.className = 'file-row';
    const ext = file.name.split('.').pop().toLowerCase();
    const icon = document.createElement('div');
    icon.className = 'file-icon';
    icon.textContent = ext.slice(0, 4).toUpperCase();
    const details = document.createElement('div');
    const name = document.createElement('div');
    name.className = 'file-name';
    name.textContent = file.name;
    const meta = document.createElement('div');
    meta.className = 'file-meta';
    const fileProject = library.projects.find(item => item.id === file.project_id);
    const group = library.groups.find(item => item.id === file.group_id);
    meta.textContent = [
      fileProject?.name || 'No project', group?.name || 'Ungrouped',
      new Date(file.created * 1000).toLocaleDateString(),
      file.brand && `Brand: ${file.brand}`, file.status && `Status: ${file.status}`,
      file.tags.length && `Tags: ${file.tags.join(', ')}`,
    ].filter(Boolean).join(' · ');
    details.append(name, meta);
    const size = document.createElement('div');
    size.className = 'file-size';
    size.textContent = sizeLabel(file.size);
    const actions = document.createElement('div');
    actions.className = 'file-actions';
    actions.append(addButton('Edit / move', `Edit or move ${file.name}`, () => openFileDialog(file)));
    if (['stl', 'obj', '3mf'].includes(ext)) {
      actions.append(addButton('Preview', `Preview ${file.name}`, () => openPreview(file, ext)));
    }
    const download = document.createElement('a');
    download.href = pagesMode ? '#' : `/api/files/${file.id}`;
    download.textContent = 'Download';
    download.setAttribute('aria-label', `Download ${file.name}`);
    if (pagesMode) {
      download.addEventListener('click', async event => {
        event.preventDefault();
        try {
          const result = await api(`/api/files/${file.id}/ticket`, { method: 'POST' });
          const link = document.createElement('a');
          link.href = `${apiBase}/api/download/${result.ticket}`;
          link.rel = 'noreferrer';
          link.click();
        } catch (error) { message(error.message, true); }
      });
    }
    const remove = addButton('Delete', `Delete ${file.name}`, async () => {
      if (!confirm(`Permanently delete "${file.name}"?`)) return;
      try {
        await api(`/api/files/${file.id}`, { method: 'DELETE' });
        await refresh();
        message('File deleted.');
      } catch (error) { message(error.message, true); }
    });
    remove.setAttribute('aria-label', `Delete ${file.name}`);
    actions.append(download, remove);
    row.append(icon, details, size, actions);
    list.append(row);
  }
}

function updateFileGroups(selectedGroup = null) {
  const project = $('file-project').value;
  const select = $('file-group');
  select.replaceChildren(new Option('No group', ''));
  for (const group of library.groups.filter(item => String(item.project_id) === project)) {
    select.add(new Option(group.name, String(group.id)));
  }
  select.value = selectedGroup === null ? '' : String(selectedGroup);
  select.disabled = !project;
}

function openFileDialog(file) {
  editingFile = file;
  $('file-title').textContent = file.name;
  const select = $('file-project');
  select.replaceChildren(new Option('No project', ''));
  for (const project of library.projects) select.add(new Option(project.name, String(project.id)));
  select.value = file.project_id === null ? '' : String(file.project_id);
  updateFileGroups(file.group_id);
  $('file-tags').value = file.tags.join(', ');
  $('file-brand').value = file.brand;
  $('file-status').value = file.status;
  $('file-dialog').showModal();
}

function openNameDialog(type) {
  dialogAction = type;
  $('name-title').textContent = type === 'project' ? 'New project' : 'New group';
  $('name-description').textContent = type === 'project' ? 'Give your project a name to get started.' : 'Keep related files together in this project.';
  $('name-input').value = '';
  $('name-dialog').showModal();
  $('name-input').focus();
}

$('login-form').addEventListener('submit', async event => {
  event.preventDefault();
  try {
    if (pagesMode) {
      const server = new URL($('server-url').value);
      if (server.protocol !== 'https:' || server.username || server.password || server.pathname !== '/' || server.search || server.hash) {
        throw new Error('Enter your server’s HTTPS origin, without a path.');
      }
      apiBase = server.origin;
    }
    const result = await api('/api/login', { method: 'POST', json: { password: $('password').value } });
    if (pagesMode) accessToken = result.token;
    else csrf = result.csrf;
    $('password').value = '';
    await refresh();
    showAuthenticated(true);
  } catch (error) { message(error.message, true); }
});

$('logout').addEventListener('click', async () => {
  try {
    await api('/api/logout', { method: 'POST' });
    accessToken = '';
    if (!pagesMode) {
      const result = await api('/api/session');
      csrf = result.csrf;
    }
    showAuthenticated(false);
  } catch (error) { message(error.message, true); }
});
$('new-project').addEventListener('click', () => openNameDialog('project'));
$('new-group').addEventListener('click', () => openNameDialog('group'));
$('cancel-name').addEventListener('click', () => $('name-dialog').close());
$('close-name').addEventListener('click', () => $('name-dialog').close());
$('group-filter').addEventListener('change', event => { groupFilter = event.target.value; render(); });
const filterIds = ['search-filter', 'tag-filter', 'brand-filter', 'status-filter', 'date-from', 'date-to'];
for (const id of filterIds) $(id).addEventListener('input', render);
$('clear-filters').addEventListener('click', () => {
  for (const id of filterIds) $(id).value = '';
  groupFilter = 'all';
  render();
});
$('file-project').addEventListener('change', () => updateFileGroups());
$('close-file').addEventListener('click', () => $('file-dialog').close());
$('cancel-file').addEventListener('click', () => $('file-dialog').close());
$('file-form').addEventListener('submit', async event => {
  event.preventDefault();
  try {
    await api(`/api/files/${editingFile.id}`, {
      method: 'PATCH',
      json: {
        project_id: $('file-project').value ? Number($('file-project').value) : null,
        group_id: $('file-group').value ? Number($('file-group').value) : null,
        tags: $('file-tags').value.split(',').map(tag => tag.trim()).filter(Boolean),
        brand: $('file-brand').value,
        status: $('file-status').value,
      },
    });
    $('file-dialog').close();
    await refresh();
    message('File details saved.');
  } catch (error) { message(error.message, true); }
});
$('name-form').addEventListener('submit', async event => {
  event.preventDefault();
  try {
    const isProject = dialogAction === 'project';
    const result = await api(isProject ? '/api/projects' : '/api/groups', {
      method: 'POST',
      json: isProject ? { name: $('name-input').value } : { name: $('name-input').value, project_id: projectId },
    });
    if (isProject) { projectId = result.id; groupFilter = 'all'; }
    else groupFilter = String(result.id);
    $('name-dialog').close();
    await refresh();
    message(isProject ? 'Project created.' : 'Group created.');
  } catch (error) { message(error.message, true); }
});
$('file-input').addEventListener('change', async event => {
  const files = Array.from(event.target.files);
  const project = typeof projectId === 'number' ? projectId : '';
  const group = !project || groupFilter === 'all' || groupFilter === 'ungrouped' ? '' : groupFilter;
  event.target.disabled = true;
  try {
    for (const file of files) {
      message(`Uploading ${file.name}…`);
      const body = new FormData();
      body.append('file', file);
      body.append('project_id', project);
      body.append('group_id', group);
      await api('/api/files', { method: 'POST', body });
    }
    message(`${files.length} file${files.length === 1 ? '' : 's'} uploaded.`);
  } catch (error) { message(error.message, true); }
  finally {
    event.target.value = '';
    event.target.disabled = false;
    try { await refresh(); } catch (error) { message(error.message, true); }
  }
});

async function openPreview(file, ext) {
  const sequence = ++previewSequence;
  $('preview-title').textContent = file.name;
  $('preview-status').textContent = 'Preparing preview…';
  $('preview-status').classList.remove('hidden');
  $('model-size').textContent = '';
  $('preview-dialog').showModal();
  if (file.size > 30 * 1024 * 1024) {
    $('preview-status').textContent = 'This file is too large to preview here (30 MB limit). You can still download it.';
    return;
  }
  try {
    const response = await fetch(`${apiBase}/api/files/${file.id}`, {
      headers: pagesMode ? { Authorization: `Bearer ${accessToken}` } : {},
      credentials: pagesMode ? 'omit' : 'same-origin',
    });
    if (!response.ok) throw new Error('Could not load this file.');
    const data = await response.arrayBuffer();
    if (!$('preview-dialog').open || sequence !== previewSequence) return;
    let object;
    if (ext === 'stl') {
      const geometry = new STLLoader().parse(data);
      geometry.computeVertexNormals();
      object = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color: 0xc3de81, roughness: 0.65, metalness: 0.05 }));
    } else if (ext === 'obj') {
      object = new OBJLoader().parse(new TextDecoder().decode(data));
    } else {
      object = new ThreeMFLoader().parse(data);
    }
    const box = new THREE.Box3().setFromObject(object);
    if (box.isEmpty()) throw new Error('No visible geometry was found in this file.');
    const size = box.getSize(new THREE.Vector3());
    const center = box.getCenter(new THREE.Vector3());
    const extent = Math.max(size.x, size.y, size.z);
    if (!Number.isFinite(extent) || extent <= 0) throw new Error('This model has invalid dimensions.');
    object.position.sub(center);
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x151b16);
    scene.add(object);
    scene.add(new THREE.HemisphereLight(0xe4f1d4, 0x39463b, 2));
    const light = new THREE.DirectionalLight(0xffffff, 2.2);
    light.position.set(1, 2, 3);
    scene.add(light);
    const viewer = $('viewer');
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(viewer.clientWidth, viewer.clientHeight);
    viewer.append(renderer.domElement);
    const camera = new THREE.PerspectiveCamera(45, viewer.clientWidth / viewer.clientHeight, extent / 1000, extent * 100);
    camera.position.set(extent * 1.5, extent * 1.2, extent * 1.5);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.update();
    const resize = () => {
      renderer.setSize(viewer.clientWidth, viewer.clientHeight);
      camera.aspect = viewer.clientWidth / viewer.clientHeight;
      camera.updateProjectionMatrix();
    };
    window.addEventListener('resize', resize);
    let frame;
    function animate() { frame = requestAnimationFrame(animate); controls.update(); renderer.render(scene, camera); }
    animate();
    previewCleanup = () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('resize', resize);
      controls.dispose();
      object.traverse(child => {
        child.geometry?.dispose();
        const materials = Array.isArray(child.material) ? child.material : [child.material];
        materials.forEach(material => material?.dispose());
      });
      renderer.dispose();
      renderer.domElement.remove();
      previewCleanup = null;
    };
    $('model-size').textContent = `${size.x.toFixed(1)} × ${size.y.toFixed(1)} × ${size.z.toFixed(1)} model units`;
    $('preview-status').classList.add('hidden');
  } catch (error) {
    if (sequence === previewSequence) $('preview-status').textContent = `Preview unavailable: ${error.message}`;
  }
}

$('close-preview').addEventListener('click', () => $('preview-dialog').close());
$('preview-dialog').addEventListener('close', () => { previewSequence++; if (previewCleanup) previewCleanup(); });

try {
  if (pagesMode) {
    $('server-field').classList.remove('hidden');
    $('server-url').required = true;
    showAuthenticated(false);
  } else {
    const state = await api('/api/session');
    csrf = state.csrf;
    if (state.authenticated) await refresh();
    showAuthenticated(state.authenticated);
  }
} catch (error) { message(error.message, true); }
