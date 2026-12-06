import test from 'node:test';
import assert from 'node:assert/strict';
import { drawTextOverlay, PAGE_WIDTH, PAGE_HEIGHT } from '../layout.js';

test('all glyphs in one printed row share one stable baseline', () => {
  const calls = [];
  const measured = [];
  const ctx = {
    clearRect() {},
    measureText(text) {
      measured.push(text);
      // The reference CJK glyph defines the row metrics; different actual glyph
      // metrics should never be queried to position each individual character.
      return text === '汉'
        ? { actualBoundingBoxAscent: 10, actualBoundingBoxDescent: 2 }
        : { actualBoundingBoxAscent: 2, actualBoundingBoxDescent: 0 };
    },
    fillText(character, x, y) { calls.push({ character, x, y }); }
  };
  const row = { kind: 'body', cells: ['高', '，', '一', '。', '低'] };
  drawTextOverlay(ctx, [row], {
    fontStyle: 'kai', customFontLoaded: false, fontSize: 12.5, gray: 0.68,
    critiqueFontSize: 10
  }, PAGE_WIDTH, PAGE_HEIGHT);

  assert.equal(calls.length, 5);
  assert.equal(new Set(calls.map(call => call.y)).size, 1);
  assert.deepEqual(measured, ['汉']);
});
