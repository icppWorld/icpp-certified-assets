// The test canister on the local network: its methods, DFINITY's verifier for
// its answers, and the network's own HTTP gateway.
import assert from 'node:assert/strict';
import http from 'node:http';
import { verifyRequestResponsePair } from '@dfinity/response-verification';
import { Actor, HttpAgent } from '@icp-sdk/core/agent';
import { Principal } from '@icp-sdk/core/principal';

const gateway = new URL(process.env.GATEWAY_URL);
const canisterId = Principal.fromText(process.env.CANISTER_ID);

const agent = await HttpAgent.create({ host: gateway.origin, shouldFetchRootKey: true });

export const canister = Actor.createActor(
  ({ IDL }) => {
    const Headers = IDL.Vec(IDL.Tuple(IDL.Text, IDL.Text));
    const request = { method: IDL.Text, url: IDL.Text, headers: Headers, body: IDL.Vec(IDL.Nat8) };
    const HttpRequest = IDL.Record({ ...request, certificate_version: IDL.Opt(IDL.Nat16) });
    const HttpResponse = IDL.Record({
      status_code: IDL.Nat16,
      headers: Headers,
      body: IDL.Vec(IDL.Nat8),
      upgrade: IDL.Opt(IDL.Bool),
    });
    return IDL.Service({
      http_request: IDL.Func([HttpRequest], [HttpResponse], ['query']),
      http_request_cost: IDL.Func([HttpRequest], [IDL.Nat64], ['query']),
      set: IDL.Func([IDL.Record(request)], [], []),
      remove: IDL.Func([IDL.Text], [IDL.Bool], []),
      certify: IDL.Func([], [], []),
      reset: IDL.Func([], [], []),
    });
  },
  { agent, canisterId },
);

export const bytes = (text) => new TextEncoder().encode(text);
export const text = (body) => new TextDecoder().decode(Uint8Array.from(body));

export const setFile = (url, body, { status = 200, headers = [['Content-Type', 'text/plain']] } = {}) =>
  canister.set({ method: String(status), url, headers, body: bytes(body) });

export const requestFor = (url, headers = []) => ({
  method: 'GET',
  url,
  headers,
  body: new Uint8Array(),
  certificate_version: [2],
});

// Checks an answer as a gateway does; throws when the proof doesn't hold
export function verify(request, response) {
  const result = verifyRequestResponsePair(
    request,
    { ...response, body: Uint8Array.from(response.body) },
    canisterId.toUint8Array(),
    BigInt(Date.now()) * 1_000_000n,
    300_000_000_000n,
    agent.rootKey,
    2,
  );
  // Without a response, the canister would have opted out of the check
  assert.ok(result.response, 'the response is not certified');
  assert.equal(result.response.statusCode, response.status_code);
  assert.equal(result.response.headers.length, response.headers.length);
  return response;
}

// The canister's answer, once it passed the check
export async function getVerified(url, headers = []) {
  const request = requestFor(url, headers);
  const response = await canister.http_request(request);
  try {
    return verify(request, response);
  } catch (error) {
    throw new Error(`${url}: ${error.message ?? error}`, { cause: error });
  }
}

export const assertRefused = (request, response, what) =>
  assert.throws(
    () => verify(request, response),
    (error) => error.constructor.name === 'ResponseVerificationError',
    what,
  );

// The answer through the gateway, on the address where it checks the proof
export const getThroughGateway = (path, headers = {}, method = 'GET') =>
  new Promise((resolve, reject) => {
    const host = `${canisterId.toText()}.localhost:${gateway.port}`;
    http
      .request({ host: '127.0.0.1', port: gateway.port, method, path, headers: { ...headers, Host: host } }, (message) => {
        const chunks = [];
        message.on('data', (chunk) => chunks.push(chunk));
        message.on('end', () =>
          resolve({ status: message.statusCode, headers: message.headers, body: Buffer.concat(chunks) }),
        );
        message.on('error', reject);
      })
      .on('error', reject)
      .end();
  });
