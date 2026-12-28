// Validate generated MAIC-03 plans with the upstream OpenMAIC DSL validator.
// Usage (from /tmp/maic01): node <path>/validate_scenes.mjs /tmp/maic03_plans.json
import fs from 'node:fs';
import { validateScene, validateAction } from './packages/@openmaic/dsl/dist/index.js';

const file = process.argv[2];
if (!file) {
  console.error('usage: validate_scenes.mjs <plans.json>');
  process.exit(2);
}
const plans = JSON.parse(fs.readFileSync(file, 'utf8'));
let errors = 0;
let actions = 0;
for (const plan of plans) {
  const scene = plan.scene;
  const sceneResult = validateScene(scene);
  if (!sceneResult.valid) {
    errors += 1;
    console.log('SCENE', plan.segment_id, JSON.stringify(sceneResult.errors).slice(0, 300));
  }
  for (const action of scene.actions) {
    actions += 1;
    const actionResult = validateAction(action);
    if (!actionResult.valid) {
      errors += 1;
      console.log('ACTION', plan.segment_id, action.id, JSON.stringify(actionResult.errors).slice(0, 300));
    }
  }
}
console.log('validated_scenes', plans.length, 'validated_actions', actions, 'errors', errors);
process.exitCode = errors ? 1 : 0;
