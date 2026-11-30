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
