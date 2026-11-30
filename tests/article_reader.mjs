import test from 'node:test';
import assert from 'node:assert/strict';
import { readPosition, activeHeading, fraction, placeNotes } from '../assets/js/article-reader-model.mjs';
test('reading line follows viewport and reaches short final sections', () => {
  assert.equal(readPosition(100, 1000, 5000), 400);
  assert.equal(readPosition(4000, 1000, 5000), 4984);
  assert.equal(activeHeading([200, 800, 4800], readPosition(4000, 1000, 5000)), 2);
});
test('active heading follows document order and never invents a heading', () => {
  assert.equal(activeHeading([], 200), -1);
  assert.equal(activeHeading([100, 300, 500], 20), 0);
  assert.equal(activeHeading([100, 300, 500], 340), 1);
});
test('progress is bounded and handles coincident boundaries', () => {
  assert.equal(fraction(100, 500, 300), .5);
  assert.equal(fraction(100, 500, 0), 0);
  assert.equal(fraction(100, 500, 1000), 1);
  assert.equal(fraction(100, 100, 100), 1);
});
test('notes retain references and avoid long previous notes', () => {
  assert.deepEqual(placeNotes([{anchor:100,height:200},{anchor:120,height:40},{anchor:800,height:30}],[]), [100,312,800]);
});
test('notes avoid successive and nested wide-figure obstacles', () => {
  assert.deepEqual(placeNotes([{anchor:100,height:80},{anchor:150,height:30}], [{top:120,bottom:200},{top:220,bottom:300}]), [312,404]);
  assert.deepEqual(placeNotes([{anchor:100,height:50}], [{top:80,bottom:500},{top:100,bottom:200}]), [512]);
});

test('note placement stays clear of earlier notes and wide figures in seeded cases', () => {
  const seed = 0x4e4a58;
  let state = seed;
  const randomInt = max => {
    state = (Math.imul(1664525, state) + 1013904223) >>> 0;
    return state % max;
  };
  for (let run = 0; run < 750; run++) {
    const gap = randomInt(32);
    const notes = Array.from({ length: randomInt(12) + 1 }, () => ({
      anchor: randomInt(1600), height: randomInt(500) + 1
    })).sort((a, b) => a.anchor - b.anchor);
    const obstacles = Array.from({ length: randomInt(18) }, () => {
      const top = randomInt(2300);
      return { top, bottom: top + randomInt(540) + 1 };
    });
    const positions = placeNotes(notes, obstacles, gap);
    let previousBottom = -gap;
    for (const [index, top] of positions.entries()) {
      const bottom = top + notes[index].height;
      const label = `seed ${seed}, case ${run}, note ${index}`;
      assert.ok(top >= notes[index].anchor && top >= previousBottom + gap, label);
      for (const obstacle of obstacles) {
        assert.ok(bottom + gap <= obstacle.top || top >= obstacle.bottom + gap, label);
      }
      previousBottom = bottom;
    }
  }
});
