import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

// Check the published page itself: one classic script tag, current source, release recorded.
const html = readFileSync('dist/index.html', 'utf8');
const tags = [...html.matchAll(/<script\b([^>]*)>/g)].filter(tag => tag[1].includes('data-site="tallinn-transit"'));
assert.equal(tags.length, 1, 'expected one analytics bootstrap');
assert(!/\btype="module"/.test(tags[0][1]), 'currentScript requires classic execution');
assert.equal(readFileSync('dist/analytics.js', 'utf8'), readFileSync(new URL('./analytics.js', import.meta.url), 'utf8'), 'stale analytics source');
if (process.env.GITHUB_SHA) assert(tags[0][1].includes(`data-release="${process.env.GITHUB_SHA}"`), 'lost release attribution');
const banners = [...html.matchAll(/<script\b([^>]*)>/g)].filter(tag => tag[1].includes('openmapstack-skills/build/banner.js'));
assert.equal(banners.length, 1, 'expected one build banner');
assert(banners[0][1].includes('data-demo="tallinn-transit"') && banners[0][1].includes('data-position="corner"'), 'build banner lost its demo id or position');
console.log('Analytics bootstrap, build banner, source and release verified');
