import { configuration } from './config.mjs';
import { askModel } from './ollama.mjs';
const config = configuration();
for (const [role, spec] of Object.entries(config.roles)) {
  const result = await askModel(spec, 'Return only JSON.', 'Reply {"ready":true}.', 180);
  if (result.answer.ready !== true) throw new Error(role + ' readiness check failed.');
  console.log(JSON.stringify({ role, model: result.model, milliseconds: result.milliseconds, ready: true }));
}
