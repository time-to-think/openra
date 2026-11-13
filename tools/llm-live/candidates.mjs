const economic = new Set(['powr', 'apwr', 'proc', 'silo', 'harv']);
const names = {
  powr: 'power plant', apwr: 'advanced power plant', proc: 'ore refinery', silo: 'ore silo',
  harv: 'ore harvester', tent: 'barracks', barr: 'barracks', weap: 'vehicle factory',
  e1: 'rifle infantry', e2: 'grenadier', e3: 'rocket infantry', e4: 'flamethrower', e6: 'engineer (captures/repairs; not a combat soldier)',
  medi: 'medic', mech: 'mechanic', dog: 'attack dog', spy: 'spy', thf: 'thief', '1tnk': 'light tank', '2tnk': 'medium tank',
  jeep: 'ranger', dome: 'radar dome', gun: 'turret', pbox: 'pillbox', hbox: 'camouflaged pillbox',
};

export function makeCandidates(state) {
  const menus = { economy: [], production: [], combat: [] };
  const bounds = state.map || { left: 0, top: 0, right: 96, bottom: 96 };
  const clamp = (value, low, high) => Math.min(high - 1, Math.max(low, value));
  let next = 1;
  const add = (role, description, action, cost = 0) =>
    menus[role].push({ id: role[0] + next++, description, cost, action });
  for (const queue of state.queues || []) {
    if ((queue.queued || []).length) continue;
    for (const unit of queue.buildable || []) {
      const name = typeof unit === 'string' ? unit : unit.name;
      const cost = typeof unit === 'string' ? 0 : unit.cost;
      if (cost > state.cash || (unit.is_building && unit.placement_possible === false)) continue;
      const role = economic.has(name) ? 'economy' : 'production';
      add(role, 'Produce ' + (unit.display_name || names[name] || name) + ' (' + name + ') via ' + queue.type,
        { kind: 'produce', actor_id: queue.actor_id, unit_type: name }, cost);
    }
  }
  const owned = (state.actors || []).filter(a => a.owned);
  for (const actor of owned.filter(a => a.type === 'mcv'))
    add('economy', 'Deploy mobile construction vehicle',
      { kind: 'deploy', actor_id: actor.id });
  const soldiers = owned.filter(a => a.movable && a.can_attack && !a.harvester && !a.is_building);
  if (soldiers.length) {
    const actor_ids = soldiers.slice(0, 30).map(a => a.id);
    const enemies = (state.actors || []).filter(a => a.enemy && a.visible);
    const base = owned.find(a => a.type === 'fact') || owned.find(a => a.is_building);
    for (const enemy of enemies.slice(0, 6))
      add('combat', 'Attack-move combat group toward visible enemy ' + enemy.type + ' at ' + enemy.x + ',' + enemy.y,
        { kind: 'attack_move', actor_ids, x: enemy.x, y: enemy.y });
    if (base)
      add('combat', 'Regroup and defend near own construction yard',
        { kind: 'attack_move', actor_ids, x: clamp(base.x + 4, bounds.left, bounds.right), y: clamp(base.y + 4, bounds.top, bounds.bottom) });
    const center = {
      x: Math.floor((bounds.left + bounds.right) / 2),
      y: Math.floor((bounds.top + bounds.bottom) / 2),
    };
    add('combat', 'Scout or attack-move toward the middle of the map',
      { kind: 'attack_move', actor_ids, ...center });
    add('combat', 'Hold current position',
      { kind: 'stop', actor_ids });
  }
  return menus;
}

export function compactState(state) {
  const counts = {};
  for (const actor of state.actors || [])
    if (actor.owned) counts[actor.type] = (counts[actor.type] || 0) + 1;
  return {
    session_id: state.session_id, tick: state.tick, cash: state.cash, power: state.power,
    owned_counts: counts, bounds: state.map,
    enemies: (state.actors || []).filter(a => a.enemy && a.visible).slice(0, 12),
    queues: (state.queues || []).map(q => ({
      actor_id: q.actor_id, type: q.type, queued: q.queued,
    })),
  };
}

export function selectCandidates(answer, candidates, limit) {
  if (!Array.isArray(answer?.choices) || typeof answer.summary !== 'string')
    throw new Error('Expected {choices:[candidate IDs], summary:string}.');
  const ids = [...new Set(answer.choices)];
  if (ids.length > limit) throw new Error('Too many selected actions.');
  const selected = ids.map(id => candidates.find(candidate => candidate.id === id));
  if (selected.some(candidate => !candidate)) throw new Error('Unknown candidate ID.');
  return selected;
}

export function validatePlan(selected, cash) {
  const queues = new Set();
  const units = new Set();
  let cost = 0;
  for (const item of selected) {
    const action = item.action;
    if (action.kind === 'produce') {
      const key = action.actor_id + ':' + item.description.split(' via ')[1];
      if (queues.has(key)) throw new Error('Two commands compete for one production queue.');
      queues.add(key);
      cost += item.cost;
    }
    for (const id of action.actor_ids || []) {
      if (units.has(id)) throw new Error('Conflicting combat commands for the same actor.');
      units.add(id);
    }
  }
  if (cost > cash) throw new Error('Plan exceeds current available cash.');
}
