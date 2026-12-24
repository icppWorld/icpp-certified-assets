// Checks the answers of the test canister with DFINITY's own verifier and
// through the gateway of the local network. See the Makefile for how to run it.
import assert from 'node:assert/strict';
import { before, test } from 'node:test';
import { gunzipSync } from 'node:zlib';
import {
  assertRefused,
  canister,
  getThroughGateway,
  getVerified,
  requestFor,
  setFile,
  text,
  verify,
} from './canister.mjs';

const page = '<!doctype html><title>Certified</title><p>It works</p>\n';

before(async () => {
  await canister.reset();
  await setFile('/index.html', page, { headers: [['Content-Type', 'text/html; charset=utf-8'], ['X-Test', 'one']] });
  await setFile('/docs/index.html', 'docs');
  await setFile('/docs/a file é.txt', 'spaces');
  await setFile('/deep/er/than/this.txt', 'deep');
  await setFile('/old', '', { status: 308, headers: [['Location', 'https://example.com/new']] });
  await setFile('/gone', 'gone', { status: 410 });
  await setFile('/empty.txt', '');
  await canister.certify();
});

test('a page passes the check, with its status, headers and body', async () => {
  const response = await getVerified('/index.html');
  assert.equal(response.status_code, 200);
  assert.equal(text(response.body), page);
  assert.ok(response.headers.some(([name, value]) => name === 'X-Test' && value === 'one'));
});

test('a page passes the gateway', async () => {
  const { status, headers, body } = await getThroughGateway('/');
  assert.equal(status, 200, body.toString());
  assert.equal(body.toString(), page);
  assert.equal(headers['content-type'], 'text/html; charset=utf-8');
  assert.equal(headers['x-test'], 'one');
});

test('a query string and HEAD pass the gateway', async () => {
  assert.equal((await getThroughGateway('/index.html?v=1&x=%2F')).body.toString(), page);
  const head = await getThroughGateway('/', {}, 'HEAD');
  assert.equal(head.status, 200);
  assert.equal(head.headers['x-test'], 'one');
  assert.equal(head.body.length, 0);
});

test('an embedded file is served plain and compressed, on one address', async () => {
  const body = 'embedded embedded embedded embedded\n';
  const encodings = [
    [[], false],
    [[['accept-encoding', 'br, identity']], false],
    [[['accept-encoding', 'gzip;q=0, br']], false],
    [[['accept-encoding', 'gzip; Q=0.000']], false],
    [[['Accept-Encoding', 'br, GZIP;q=0.5, identity']], true],
    [[['accept-encoding', 'gzip']], true],
  ];
  for (const [headers, compressed] of encodings) {
    for (const url of ['/embedded/', '/embedded/index.html']) {
      const response = await getVerified(url, headers);
      const names = new Map(response.headers);
      assert.equal(names.get('Content-Encoding'), compressed ? 'gzip' : undefined);
      assert.equal(names.get('Vary'), 'Accept-Encoding');
      assert.equal(names.get('Content-Type'), 'text/plain');
      assert.equal(names.get('X-Embedded'), 'yes');
      const received = Uint8Array.from(response.body);
      assert.equal(text(compressed ? gunzipSync(received) : received), body);
    }
  }
  const zipped = await getThroughGateway('/embedded/', { 'Accept-Encoding': 'gzip' });
  assert.equal(zipped.status, 200);
  assert.equal(zipped.headers['content-encoding'], 'gzip');
  assert.equal(gunzipSync(zipped.body).toString(), body);
  assert.equal((await getThroughGateway('/embedded/')).body.toString(), body);
});

test('an embedded file cannot be replaced or removed', async () => {
  for (const path of ['/embedded/index.html', '/embedded/']) {
    await assert.rejects(setFile(path, 'x'), /embedded file/);
    await assert.rejects(canister.remove(path), /embedded file/);
  }
});

test('the gateway refuses forged answers', async () => {
  for (const forged of ['body', 'status', 'header', 'address']) {
    const { status, body } = await getThroughGateway('/', { 'x-forge': forged });
    assert.ok(status >= 500, `forged ${forged}: ${status}`);
    assert.ok(!body.includes('It works'), `forged ${forged}`);
  }
});

test('the verifier refuses forged answers', async () => {
  const request = requestFor('/index.html');
  const response = await canister.http_request(request);
  verify(request, response);
  const forgedHeaders = (change) => ({ ...response, headers: change(response.headers) });
  assertRefused(request, { ...response, body: [...response.body, 33] }, 'a longer body');
  assertRefused(request, { ...response, body: [] }, 'no body');
  assertRefused(request, { ...response, status_code: 404 }, 'another status');
  assertRefused(request, forgedHeaders((headers) => [...headers, ['X-New', '1']]), 'one more header');
  assertRefused(request, forgedHeaders((headers) => headers.filter(([name]) => name !== 'X-Test')), 'one header less');
  assertRefused(
    request,
    forgedHeaders((headers) => headers.map(([name, value]) => [name, name === 'X-Test' ? 'two' : value])),
    'another header value',
  );
  assertRefused(requestFor('/docs/'), response, 'the answer of another address');
  assertRefused(requestFor('/nope'), response, 'a page for an address that does not exist');
  const missing = await canister.http_request(requestFor('/nope'));
  verify(requestFor('/nope'), missing);
  for (const url of ['/', '/index.html', '/docs/', '/old', '/deep/er/than/this.txt'])
    assertRefused(requestFor(url), missing, `not found, for ${url}`);
});

test('addresses of a file', async () => {
  const same = {
    [page]: ['/', '/?', '/?a=1&b=/c', '//', '/index.html?x=%2F', '//index.html', '/%69ndex.html', '/index%2Ehtml'],
    docs: ['/docs/', '/docs//', '//docs/', '/docs/index.html', '/docs%2Findex.html', '/docs/?canisterId=x'],
    spaces: ['/docs/a%20file%20%C3%A9.txt', '/docs/a%20file%20%c3%a9.txt?x'],
    deep: ['/deep/er/than/this.txt', '/deep//er/than/this.txt'],
  };
  for (const [body, urls] of Object.entries(same)) {
    for (const url of urls) {
      const response = await getVerified(url);
      assert.equal(response.status_code, 200, url);
      assert.equal(text(response.body), body, url);
    }
  }
});

test('addresses that do not exist', async () => {
  const urls = ['/nope', '/nope/', '/index.html/', '/index.html/x', '/docs', '/docs/nope', '/docs/nope/', '/deep/', '/deep/er',
    '/deep/er/than/this.txt/a/b', '/deep/er/than/that/a/b/', '/a/b/c/d/e', '/zzz', '/!', '/http_expr', '/http_expr/index.html',
    '/%3C*%3E', '/%3C$%3E', '/index.html/%3C$%3E', '/docs/%3C*%3E/x', '/INDEX.HTML', '/%', '/%zz', '/index.html%', '/a+b', '/%00',
    `/${'x/'.repeat(2000)}`];
  for (const url of urls) {
    const response = await getVerified(url);
    assert.equal(response.status_code, 404, url);
    assert.equal(text(response.body), 'Not found\n', url);
  }
  const { status, body } = await getThroughGateway('/docs/nope?x=1');
  assert.equal(status, 404);
  assert.equal(body.toString(), 'Not found\n');
});

test('other status codes', async () => {
  const moved = await getVerified('/old');
  assert.equal(moved.status_code, 308);
  assert.equal((await getVerified('/gone')).status_code, 410);
  assert.equal((await getVerified('/empty.txt')).body.length, 0);
  const { status, headers } = await getThroughGateway('/old');
  assert.equal(status, 308);
  assert.equal(headers.location, 'https://example.com/new');
});

test('a page as the fallback', async () => {
  await setFile('*', 'any page', { headers: [['Content-Type', 'text/html'], ['X-Test', 'fallback']] });
  await canister.certify();
  assert.equal(text((await getVerified('/a/b/c?d')).body), 'any page');
  const { status, headers, body } = await getThroughGateway('/a/b/c?d=e');
  assert.equal(status, 200);
  assert.equal(headers['x-test'], 'fallback');
  assert.equal(body.toString(), 'any page');
  assert.equal(text((await getVerified('/docs/')).body), 'docs');
});

test('an answer needs certify after a change', async () => {
  await setFile('/new.txt', 'new');
  await assert.rejects(canister.http_request(requestFor('/')), /call certify/);
  await canister.certify();
  assert.equal(text((await getVerified('/new.txt')).body), 'new');
  assert.equal(await canister.remove('/new.txt'), true);
  assert.equal(await canister.remove('/new.txt'), false);
  await canister.certify();
  assert.equal(text((await getVerified('/new.txt')).body), 'any page');
});

test('mistakes are refused', async () => {
  for (const path of ['', 'a', '//', '/a//b', '/<*>', '/a/<$>/b'])
    await assert.rejects(setFile(path, 'x'), /certified_assets/, path);
  for (const status of [100, 199, 206, 600]) await assert.rejects(setFile('/x', 'x', { status }), /status code/);
  for (const header of [['', 'x'], ['a b', 'x'], ['a', 'x\r\nb: c'], ['a', 'é'], ['ic-certificate', 'x']])
    await assert.rejects(setFile('/x', 'x', { headers: [header] }), /header/);
});

test('the cost of an answer', async (t) => {
  for (const url of ['/', '/nope']) t.diagnostic(`${url}: ${await canister.http_request_cost(requestFor(url))} instructions`);
});
