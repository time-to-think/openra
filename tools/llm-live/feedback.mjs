import { open } from 'node:fs/promises';

const evidenceKinds = new Set(['collaboration_received', 'order_issued', 'order_rejected', 'command_rejected', 'ack_timeout']);
const actorIds = action => [...new Set(action.actor_ids?.length ? action.actor_ids : [action.actor_id])].filter(Number.isInteger);
const signature = (action = {}) => JSON.stringify({
  kind: action.kind,
  ...(action.kind === 'produce' ? { actor_id: action.actor_id, unit_type: action.unit_type }
    : { actor_ids: actorIds(action).sort((a, b) => a - b) }),
  ...(['move', 'attack_move', 'harvest'].includes(action.kind)
    ? action.target_id ? { target_id: action.target_id } : { x: action.x, y: action.y } : {}),
});
const validState = (state, session) => state?.session_id === session && Number.isFinite(state.tick);
const errorText = error => String(error?.message || error?.error || error || '').slice(0, 500);

function stateChanges(before, after) {
  if (!before || !after) return null;
  const old = (before.actors || []).filter(actor => actor.owned), current = (after.actors || []).filter(actor => actor.owned);
  const oldIds = new Set(old.map(actor => actor.id)), currentIds = new Set(current.map(actor => actor.id));
  const change = (left, right) => ({ before: left, after: right, delta: right - left });
  const combat = actor => actor.movable && actor.can_attack && !actor.harvester && !actor.is_building;
  const types = [...new Set([...old, ...current].map(actor => actor.type))].sort().map(type => ({
    type, ...change(old.filter(actor => actor.type === type).length, current.filter(actor => actor.type === type).length),
  })).filter(item => item.delta);
  const power = state => ({ provided: state.power?.provided ?? null, drained: state.power?.drained ?? null });
  return {
    cash: Number.isFinite(before.cash) && Number.isFinite(after.cash) ? change(before.cash, after.cash) : null,
    power: { before: power(before), after: power(after) },
    owned_combat: change(old.filter(combat).length, current.filter(combat).length),
    owned_units: change(old.filter(actor => !actor.is_building).length, current.filter(actor => !actor.is_building).length),
    owned_buildings: change(old.filter(actor => actor.is_building).length, current.filter(actor => actor.is_building).length),
    new_owned_actor_count: current.filter(actor => !oldIds.has(actor.id)).length,
    missing_owned_actor_count: old.filter(actor => !currentIds.has(actor.id)).length,
    type_changes: types.slice(0, 20), type_changes_truncated: types.length > 20,
  };
}
// Effects are correlated observations, not proof that this command caused them or won a battle.
export function buildFeedback({ session, sequence, command, before, after, events = [], controllerError } = {}) {
  const matches = command?.session_id === session && typeof session === 'string' && session.length > 0 &&
    Number.isInteger(command?.sequence) && command.sequence === (sequence ?? command.sequence);
  const expected = sequence ?? command?.sequence ?? null;
  const tick = matches ? command.observed_tick : null;
  const previous = validState(before, session) ? before : null;
  const latest = validState(after, session) && (!previous || after.tick >= previous.tick) ? after : null;
  const relevant = matches ? events.filter(event => event?.session_id === session && event.sequence === expected &&
    Number.isFinite(event.tick) && event.tick >= tick && (!latest || event.tick <= latest.tick) &&
    (event.observed_tick == null || event.observed_tick === tick) &&
    (!['order_issued', 'order_rejected'].includes(event.event) || (event.action &&
      (command.actions || []).some(action => signature(event.action) === signature(action))))) : [];
  const received = relevant.some(event => ['collaboration_received', 'order_issued', 'order_rejected'].includes(event.event)) ||
    Boolean(matches && latest?.last_sequence === expected);
  const rejected = relevant.findLast(event => event.event === 'command_rejected' && event.reason !== 'duplicate_or_out_of_order');
  const error = errorText(controllerError);
  const ackError = /ack[_ ]?timeout/i.test(error);
  const timedOut = !received && (ackError || relevant.some(event => event.event === 'ack_timeout'));
  const oldActors = new Map((previous?.actors || []).map(actor => [actor.id, actor]));
  const newActors = new Set();
  const actions = (matches ? command.actions || [] : []).slice(0, 8).map(action => {
    const order = relevant.findLast(event => ['order_issued', 'order_rejected'].includes(event.event) &&
      signature(event.action) === signature(action));
    const result = { action, status: rejected || order?.event === 'order_rejected' ? 'rejected' : order ? 'issued' : 'pending' };
    const reason = rejected?.reason || order?.reason;
    if (reason) result.reason = reason;
    if (!order || result.status === 'rejected') return result;
    result.issued_tick = order.tick;
    if (!previous || !latest || latest.tick <= order.tick || latest.tick <= previous.tick) return result;
    if (action.kind === 'produce') {
      const actor = (latest.actors || []).find(item => item.owned && item.type === action.unit_type &&
        !oldActors.has(item.id) && !newActors.has(item.id));
      const queue = (latest.queues || []).filter(item => item.actor_id === action.actor_id)
        .flatMap(item => item.queued || []).find(item => item.name === action.unit_type);
      if (actor) {
        newActors.add(actor.id);
        result.status = 'observed';
        result.observed = { new_actor_ids: [actor.id] };
      } else if (queue) result.status = queue.done ? 'production_ready' : 'queued';
      return result;
    }
    const requested = actorIds(action);
    const applied = Array.isArray(order.applied_actor_ids) ? order.applied_actor_ids.filter(id => requested.includes(id)) : requested;
    const moved = [], damaged = [], idle = [], missing = [];
    for (const id of applied) {
      const old = oldActors.get(id), actor = (latest.actors || []).find(item => item.id === id && item.owned);
      if (!actor) { missing.push(id); continue; }
      if (!old?.owned) continue;
      if (['move', 'attack_move', 'harvest'].includes(action.kind) &&
        [old.x, old.y, actor.x, actor.y].every(Number.isFinite) && (old.x !== actor.x || old.y !== actor.y)) moved.push(id);
      if (Number.isFinite(old.health) && Number.isFinite(actor.health) && actor.health < old.health) damaged.push(id);
      if (action.kind === 'stop' && old.idle === false && actor.idle === true) idle.push(id);
    }
    if (moved.length || damaged.length || idle.length || missing.length) {
      result.observed = { moved_actor_ids: moved, damaged_actor_ids: damaged, idle_actor_ids: idle, missing_actor_ids: missing };
      result.status = 'observed';
    }
    return result;
  });
  const failure = Boolean((error && !ackError) || timedOut || (rejected && !received) ||
    (actions.length && actions.every(action => action.status === 'rejected')));
  const successfulObservation = actions.some(({ observed }) => observed &&
    [observed.new_actor_ids, observed.moved_actor_ids, observed.idle_actor_ids].some(ids => ids?.length));
  const notes = ['Issued, queued, and production_ready do not mean completed. State changes do not establish causation; damage is not a successful attack, and missing actors are not confirmed kills.'];
  if (error) notes.push(error);
  if (rejected?.reason) notes.push(rejected.reason);
  if (timedOut) notes.push('ack_timeout: the game has not acknowledged this command.');
  if (!previous || !latest) notes.push('Comparable current-session snapshots are unavailable; outcome remains unverified.');
  return {
    session_id: session, sequence: expected, observed_tick: tick, latest_tick: latest?.tick ?? null,
    acknowledgement: received ? 'received' : rejected ? 'rejected' : timedOut ? 'timeout' : 'pending',
    actions, failure, successful_observation: successfulObservation, state_changes: stateChanges(previous, latest), notes,
  };
}

// Use a unique round key, including rounds that failed before writing a command.
export function advanceFailureStreak(previous, feedback, key, threshold = 3) {
  if (key == null) throw new Error('A unique round key is required.');
  const prior = previous?.session_id === feedback.session_id ? previous : { count: 0, last_key: null };
  const reset = feedback.successful_observation && !feedback.failure;
  const increment = feedback.failure && key !== prior.last_key;
  const count = reset ? 0 : (prior.count || 0) + Number(Boolean(increment));
  return { session_id: feedback.session_id, count, last_key: reset || increment ? key : prior.last_key,
    stop: count >= (Number.isInteger(threshold) && threshold > 0 ? threshold : 3) };
}

// Read only complete, bounded JSONL records from a regular file; a live partial append is ignored.
export async function readEvidenceTail(file, { session, maxBytes = 4 * 1024 * 1024, maxEvents = 256 } = {}) {
  if (typeof session !== 'string' || !session) return { events: [], truncated: false, unavailable: 'missing_session' };
  const bytes = Math.min(4 * 1024 * 1024, Math.max(1, Math.floor(maxBytes) || 1));
  const limit = Math.min(256, Math.max(1, Math.floor(maxEvents) || 1));
  let handle;
  try {
    handle = await open(file, 'r');
    const metadata = await handle.stat();
    if (!metadata.isFile()) throw new Error('not_regular_file');
    const start = Math.max(0, metadata.size - bytes), buffer = Buffer.alloc(metadata.size - start);
    let offset = 0;
    while (offset < buffer.length) {
      const { bytesRead } = await handle.read(buffer, offset, buffer.length - offset, start + offset);
      if (!bytesRead) break;
      offset += bytesRead;
    }
    let text = buffer.subarray(0, offset).toString('utf8').replace(/^\uFEFF/, '');
    if (start) text = text.slice(text.indexOf('\n') < 0 ? text.length : text.indexOf('\n') + 1);
    const end = text.lastIndexOf('\n');
    const records = (end < 0 ? [] : text.slice(0, end).split(/\r?\n/)).flatMap(line => {
      try {
        const event = JSON.parse(line);
        return event?.session_id === session && evidenceKinds.has(event.event) ? [event] : [];
      } catch { return []; }
    });
    return { events: records.slice(-limit), truncated: start > 0 || records.length > limit || end < text.length - 1,
      unavailable: null };
  } catch (error) {
    return { events: [], truncated: false, unavailable: error.code || 'evidence_unavailable' };
  } finally { await handle?.close(); }
}
