import assert from 'node:assert/strict';
import { test } from 'node:test';
import { geometryToOverlay, pointerToOverlay } from './overlay-geometry.ts';

test('the cursor starts on a monitor left or above the primary', () => {
  const bounds = { x: -1920, y: -800, width: 3840, height: 1880 };
  assert.deepEqual(pointerToOverlay({ x: -1100, y: -400 }, bounds), {
    x: 820,
    y: 400,
  });
  assert.deepEqual(pointerToOverlay({ x: 100, y: 20 }, bounds), {
    x: 2020,
    y: 820,
  });
  assert.deepEqual(pointerToOverlay({ x: 4000, y: -900 }, bounds), {
    x: 3839,
    y: 0,
  });
});

test('overlay target and nested annotation share its origin without modifying the global geometry', () => {
  const origin = { x: -1920, y: -400 };
  const global = {
    x: -1700,
    y: -200,
    label: 'left',
    geom: { x: -1800, y: -100, x2: 160, y2: 200, w: 80, h: 120 },
  };
  assert.deepEqual(geometryToOverlay(global, origin), {
    x: 220,
    y: 200,
    label: 'left',
    geom: { x: 120, y: 300, x2: 2080, y2: 600, w: 80, h: 120 },
  });
  assert.equal(global.x, -1700);
  assert.equal(global.geom.x2, 160);
  assert.deepEqual(geometryToOverlay({ text: 'hello' }, origin), {
    text: 'hello',
  });
  assert.deepEqual(geometryToOverlay(global, { x: 0, y: 0 }), global);
});
