import assert from 'node:assert/strict';
import {webcrypto} from 'node:crypto';
import {test} from 'node:test';
import {createTelemetry, createTraceparent} from '../dist/client.js';

if (!globalThis.crypto) globalThis.crypto = webcrypto;

test('batches bounded, payload-free events to same origin', async () => {
  const calls = [];
  const original = globalThis.fetch;
  globalThis.fetch = async (...args) => { calls.push(args); return {ok: true}; };
  const client = createTelemetry({pages: ['home']});
  try {
    for (let index = 0; index < 21; index++) client.track('page_view', {page: 'home'});
    await client.flush();
    assert.equal(JSON.parse(calls[0][1].body).events.length, 20);
    await client.flush();
    assert.equal(JSON.parse(calls[1][1].body).events.length, 1);
    assert.equal(calls[0][0], '/api/telemetry');
    assert.equal(calls[0][1].credentials, 'same-origin');
    assert.equal(calls[0][1].redirect, 'error');
  } finally { client.dispose(); globalThis.fetch = original; }
});

test('rejects unbounded text, identifiers, identity and cross-origin collectors', () => {
  const client = createTelemetry({pages: ['home']});
  try {
    assert.throws(() => createTelemetry({pages: ['home'], endpoint: 'https://other.example/collect'}));
    assert.throws(() => createTelemetry({pages: ['home'], endpoint: '//evil.example'}));
    assert.throws(() => client.track('page_view', {page: '/customer/123'}));
    assert.throws(() => client.track('page_view', {page: 'home', email: 'alice@example.com'}));
    assert.throws(() => client.track('page_view', {page: 'home', duration_ms: NaN}));
    assert.throws(() => client.track('page_view', {page: 'home', traceparent: 'bad'}));
    assert.throws(() => client.track('page_view', {page: 'home', ok: 'yes'}));
  } finally { client.dispose(); }
});

test('best-effort failures are swallowed and counted; queue is bounded', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () => { throw new Error('offline'); };
  const client = createTelemetry({pages: ['home'], maxQueue: 1});
  try {
    client.track('js_error', {page: 'home', ok: false});
    client.track('js_error', {page: 'home', ok: false});
    assert.equal(client.dropped, 1);
    await client.flush();
    assert.equal(client.dropped, 2);
    client.dispose();
    client.dispose();
    client.track('page_view', {page: 'home'});
    await client.flush();
    assert.equal(client.dropped, 2);
  } finally { client.dispose(); globalThis.fetch = original; }
});

test('trace contexts are valid and accepted without user data', async () => {
  const parent = createTraceparent();
  assert.match(parent, /^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/);
  assert.notEqual(parent, createTraceparent());
  const client = createTelemetry({pages: ['home']});
  client.track('feature_used', {page: 'home', traceparent: parent, duration_ms: 10, ok: true});
  client.dispose();
});
