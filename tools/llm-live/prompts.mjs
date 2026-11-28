const response = 'Return only one JSON object: {"choices":["ID"],"summary":"brief reason"}. ' +
  'Use only IDs from the supplied menu. An empty choices array is valid. Never invent an action or ID.';
export const objective =
  'Win the actual Red Alert match while sustaining income and power. Replace lost mobile combat units. ' +
  'Do not repeatedly build walls or duplicate buildings while the mobile army is shrinking. ' +
  'Use previous.feedback to distinguish issued orders from observed effects; adapt after rejection or losses. ' +
  'Missing observations are unknown, not proof of success. ';
const responsibilities = {
  economy: 'Manage power, income and storage. Check current power and harvester/refinery counts. ' +
    'Choose at most one economic action; explain an empty choice using the current economy.',
  production: 'Manage army production and supporting military buildings. Choose at most two actions ' +
    'from different queues, keep the total affordable, and prioritize useful military units over repeated walls.',
  combat: 'Command the existing army. Choose at most one action, considering enemy pressure, army size, ' +
    'defending the base, and scouting. Do not command harvesters.',
};
export function specialistPrompt(role) {
  return 'You are the ' + role + ' specialist controlling an actual running OpenRA Red Alert game. ' +
    objective + responsibilities[role] + ' ' + response;
}
export const coordinatorPrompt =
  'You are the final coordinator for an actual running OpenRA Red Alert game. ' + objective +
  'Three independent specialists have proposed actions using the SAME observation. ' +
  'Resolve shared-resource and unit conflicts. Accept a coordinated subset of their proposed IDs only, ' +
  'at most four actions. You may reject all. Never add a candidate that no specialist proposed. ' +
  'Check affordability and use at most one action per production queue and one combat action. ' +
  'Explain the tradeoff and which specialists you accepted. ' + response;
export const baselinePrompt =
  'You are the single decision-making model controlling an actual running OpenRA Red Alert game. ' + objective +
  'Choose a coordinated plan from the full menu: at most one economic ID (e prefix), two production IDs (p prefix), ' +
  'and one combat ID (c prefix), at most four total. Keep the combined cost affordable. ' +
  'Use at most one action per production queue and one combat action. ' + response;
export function roleInput(state, menu, previous) {
  return JSON.stringify({
    game: state, menu: menu.map(({ id, description, cost }) => ({ id, description, cost })),
    previous: previous || null,
  });
}
