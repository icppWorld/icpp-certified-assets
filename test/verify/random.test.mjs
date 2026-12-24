// Random sets of files, and random addresses in and around them: each answer
// must be the right one, and pass DFINITY's verifier.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { canister, getVerified, setFile, text } from './canister.mjs';

const seed = Number(process.env.SEED ?? Date.now() % 1_000_000);

// A small generator (mulberry32), so that a seed repeats a failure
let state = seed;
function random(below) {
  state = (state + 0x6d2b79f5) | 0;
  let t = Math.imul(state ^ (state >>> 15), 1 | state);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) % below;
}
const pick = (list) => list[random(list.length)];

const names = ['a', 'b', 'ab', 'b.txt', 'é', '<', '=', '~', 'http_expr', 'index.html', ' '];
function randomPath() {
  const parts = Array.from({ length: 1 + random(4) }, () => pick(names));
  return `/${parts.join('/')}${random(5) === 0 ? '/' : ''}`;
}

const url = (path) =>
  path
    .split('/')
    .map(encodeURIComponent)
    .join(random(6) === 0 ? '//' : '/') + pick(['', '', '?q=/a', '?']);

test(`random files, SEED=${seed}`, { timeout: 600_000 }, async () => {
  for (let round = 0; round < 12; round++) {
    const files = new Map();
    for (let i = random(30); i > 0; i--) files.set(randomPath(), `file ${round}.${i}`);
    await canister.reset();
    await Promise.all([...files].map(([path, body]) => setFile(path, body)));
    if (round % 2) await setFile('*', 'fallback', { status: 200 });
    await canister.certify();

    const paths = ['/', ...files.keys(), ...Array.from({ length: 60 }, randomPath)];
    await Promise.all(
      paths.map(async (path) => {
        const expected = files.get(path) ?? (path.endsWith('/') ? files.get(`${path}index.html`) : undefined);
        const response = await getVerified(url(path));
        assert.equal(text(response.body), expected ?? (round % 2 ? 'fallback' : 'Not found\n'), path);
      }),
    );
  }
});
