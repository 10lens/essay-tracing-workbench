import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

test('built-in Kai is explicitly loaded and verified before PDF rasterization', async () => {
  const app = await readFile(path.join(root, 'app.js'), 'utf8');
  assert.match(app, /new FontFace\([\s\S]*?format\("truetype"\)/);
  assert.match(app, /loadedFaces\.includes\(face\)/);
  assert.match(app, /if \(!fontReady \|\| builtinFontFace\?\.status !== "loaded"\)/);
  assert.match(app, /已停止导出以避免混入系统字体/);
  assert.match(app, /retry=\$\{builtinFontAttempt\}/);
  const html = await readFile(path.join(root, 'index.html'), 'utf8');
  assert.match(html, /rel="preload"[^>]*as="font"/);
  assert.match(html, /id="retryFont"/);
  const sw = await readFile(path.join(root, 'sw.js'), 'utf8');
  assert.match(sw, /pwa-v8/);
  assert.doesNotMatch(sw, /cache\.addAll\(LOCAL_FILES[\s\S]*?arphic-kaiti-gb\.ttf/);
});
