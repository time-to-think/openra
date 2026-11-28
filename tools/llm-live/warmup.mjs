import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { configuration } from './config.mjs';
import { askModel } from './ollama.mjs';

const readinessSchema = {
  type: 'object', properties: { ready: { type: 'boolean', enum: [true] } },
  required: ['ready'], additionalProperties: false,
};

export async function warmup(config = configuration()) {
  for (const [role, spec] of Object.entries(config.roles)) {
    const result = await askModel(spec, 'Return only JSON.',
      'Reply exactly {"ready":true}. Use the JSON boolean true, without placeholders or markup.',
      180, readinessSchema);
    if (result.answer?.ready !== true) throw new Error(role + ' readiness check failed.');
    console.log(JSON.stringify({ role, model: result.model, milliseconds: result.milliseconds, ready: true }));
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) await warmup();
