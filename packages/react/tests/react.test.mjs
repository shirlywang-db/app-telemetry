import assert from 'node:assert/strict';
import {test} from 'node:test';
import React, {StrictMode, act} from 'react';
import {create} from 'react-test-renderer';
import {TelemetryProvider, usePageView, useTelemetry} from '../dist/index.js';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

test('provider supplies the client; StrictMode does not double-count page effects', async () => {
  const events = [];
  const client = {track: (...args) => events.push(args), flush: async () => {}, dispose() {}, dropped: 0};
  function Page() { assert.equal(useTelemetry(), client); usePageView('home'); return null; }
  let renderer;
  await act(async () => { renderer = create(React.createElement(StrictMode, null, React.createElement(TelemetryProvider, {client}, React.createElement(Page)))); });
  assert.equal(events.length, 1);
  assert.equal(events[0][0], 'page_view');
  await act(async () => { renderer.unmount(); });
});
