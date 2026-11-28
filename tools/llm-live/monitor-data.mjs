import { open, readdir, realpath, stat } from 'node:fs/promises';
import path from 'node:path';

const LOG_LIMIT = 4 * 1024 * 1024;
const EVIDENCE_LIMIT = 16 * 1024 * 1024;
const JSON_LIMIT = 4 * 1024 * 1024;
const EVENT_LIMIT = 500;
const contextEvents = new Set(['controller_started', 'game_connected']);
const evidenceEvents = new Set([
  'collaboration_received', 'order_issued', 'order_rejected', 'command_rejected',
  'building_placement_issued', 'shutdown_requested', 'transport_error',
]);
export class MonitorError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}
function inside(root, target) {
  const relative = path.relative(root, target);
  return relative === '' || (!path.isAbsolute(relative) &&
    relative !== '..' && !relative.startsWith('..' + path.sep));
}
export async function resolveRun(runs, name) {
  if (typeof name !== 'string' || !/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$/.test(name))
    throw new MonitorError(400, 'Invalid run name.');
  try {
    const root = await realpath(runs);
    const directory = await realpath(path.join(root, name));
    if (path.relative(root, path.dirname(directory)) !== '' || !(await stat(directory)).isDirectory())
      throw new MonitorError(403, 'Run must be a direct child of the runs directory.');
    return directory;
  } catch (error) {
    if (error.code === 'ENOENT') throw new MonitorError(404, 'Run not found.');
    throw error;
  }
}
async function filePath(directory, relative) {
  const file = await realpath(path.join(directory, relative));
  if (!inside(directory, file)) throw new MonitorError(403, 'File is outside its run directory.');
  return file;
}
async function range(handle, start, length) {
  const buffer = Buffer.alloc(length);
  let offset = 0;
  while (offset < length) {
    const { bytesRead } = await handle.read(buffer, offset, length - offset, start + offset);
    if (!bytesRead) break;
    offset += bytesRead;
  }
  return buffer.subarray(0, offset).toString('utf8');
}
export function completeRecords(text, startsMidLine = false, allowed) {
  if (startsMidLine) text = text.slice(text.indexOf('\n') < 0 ? text.length : text.indexOf('\n') + 1);
  const end = text.lastIndexOf('\n');
  if (end < 0) return [];
  return text.slice(0, end).replace(/^\uFEFF/, '').split(/\r?\n/).filter(Boolean).flatMap(line => {
    try {
      const value = JSON.parse(line);
      return value && typeof value === 'object' && !Array.isArray(value) &&
        (!allowed || allowed.has(value.event)) ? [value] : [];
    } catch { return []; }
  });
}
async function readLog(directory, relative, allowed) {
  const handle = await open(await filePath(directory, relative), 'r');
  try {
    const metadata = await handle.stat();
    if (!metadata.isFile()) throw new Error('Not a regular file.');
    const start = Math.max(0, metadata.size - (allowed ? EVIDENCE_LIMIT : LOG_LIMIT));
    let records = completeRecords(await range(handle, start, metadata.size - start), start > 0, allowed);
    if (!allowed && start > 0) {
      const head = completeRecords(await range(handle, 0, Math.min(start, 65536)));
      records = [...head.filter(event => contextEvents.has(event.event)), ...records];
    }
    const latest = records.slice(-EVENT_LIMIT);
    const context = allowed ? [] : [...contextEvents].map(event =>
      records.findLast(record => record.event === event)).filter(record => record && !latest.includes(record));
    return {
      value: [...context, ...latest.slice(context.length)], modified_at: metadata.mtime.toISOString(),
      truncated: start > 0 || records.length > EVENT_LIMIT,
    };
  } finally { await handle.close(); }
}
async function readJson(directory, relative) {
  const handle = await open(await filePath(directory, relative), 'r');
  try {
    const metadata = await handle.stat();
    if (!metadata.isFile() || metadata.size > JSON_LIMIT) throw new Error('JSON file is too large or not regular.');
    const value = JSON.parse((await range(handle, 0, metadata.size)).replace(/^\uFEFF/, ''));
    return { value, modified_at: metadata.mtime.toISOString() };
  } finally { await handle.close(); }
}
async function attempt(label, task) {
  try { return { label, ...await task() }; }
  catch (error) { return { label, error: label + ': ' + (error.code || 'unavailable') }; }
}
export async function listRuns(runs) {
  let entries;
  try { entries = await readdir(runs, { withFileTypes: true }); }
  catch (error) { if (error.code === 'ENOENT') return { runs: [], latest: null }; throw error; }
  const items = (await Promise.all(entries.filter(entry => entry.isDirectory() || entry.isSymbolicLink())
    .map(async entry => {
      try {
        const directory = await resolveRun(runs, entry.name);
        const times = await Promise.all(['decisions.jsonl', 'Llm/state.json', 'Llm/evidence.jsonl', 'verification.json']
          .map(async relative => {
            try { return (await stat(await filePath(directory, relative))).mtimeMs; } catch { return 0; }
          }));
        const modified = Math.max((await stat(directory)).mtimeMs, ...times);
        return { id: entry.name, modified_at: new Date(modified).toISOString() };
      } catch { return null; }
    }))).filter(Boolean).sort((a, b) =>
      b.modified_at.localeCompare(a.modified_at) || b.id.localeCompare(a.id));
  return { runs: items, latest: items[0]?.id || null };
}
export async function readRun(runs, name) {
  const directory = await resolveRun(runs, name);
  const results = await Promise.all([
    attempt('decisions.jsonl', () => readLog(directory, 'decisions.jsonl')),
    attempt('evidence.jsonl', () => readLog(directory, 'Llm/evidence.jsonl', evidenceEvents)),
    attempt('state.json', () => readJson(directory, 'Llm/state.json')),
    attempt('verification.json', () => readJson(directory, 'verification.json')),
  ]);
  const [decisions, evidence, state, verification] = results;
  const modified = results.map(result => result.modified_at).filter(Boolean).sort().at(-1) ||
    (await stat(directory)).mtime.toISOString();
  const errors = results.filter(result => result.error && !(result.label === 'verification.json' &&
    result.error.endsWith('ENOENT'))).map(result => result.error);
  return {
    id: name, updated_at: modified, state_updated_at: state.modified_at || null,
    decisions: decisions.value || [], evidence: evidence.value || [], state: state.value || null,
    truncated: { decisions: Boolean(decisions.truncated), evidence: Boolean(evidence.truncated) },
    ...(verification.value ? { verification: verification.value } : {}),
    ...(errors.length ? { errors } : {}),
  };
}
