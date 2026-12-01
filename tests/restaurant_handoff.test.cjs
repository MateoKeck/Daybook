const {test} = require('node:test');
const assert = require('node:assert/strict');
global.window = {};
require('../dist/handoff.js');
const {restaurantSearchUrl} = window.DaybookHandoff;

test('the search carries only the requested fields to OpenTable', () => {
  const url = new URL(restaurantSearchUrl({
    query: 'Tea & Noodles #2', city: 'Fixture City', date: '2030-02-03',
    time: '19:30', party_size: 4, notes: 'private note', url: 'https://untrusted.invalid/'
  }));
  assert.equal(url.origin + url.pathname, 'https://www.opentable.com/s/');
  assert.deepEqual(Object.fromEntries(url.searchParams), {
    term: 'Tea & Noodles #2 Fixture City', dateTime: '2030-02-03T19:30', covers: '4'
  });
  assert.equal(url.hash, '');
});

test('partial requests omit an incomplete date and never invent a location', () => {
  const url = new URL(restaurantSearchUrl({query:'Fixture', date:'2030-02-03', party_size:2}));
  assert.deepEqual(Object.fromEntries(url.searchParams), {term:'Fixture', covers:'2'});
});
