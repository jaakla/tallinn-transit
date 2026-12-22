import { readFileSync } from 'node:fs';

// Emitted during Vite's build so canonical inventories/offline hashes include it.
export function analyticsPlugin(site) {
  const source = readFileSync(new URL('./analytics.js', import.meta.url), 'utf8');
  return {
    name: 'openmapstack-posthog',
    apply: 'build',
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: 'analytics.js', source });
    },
    transformIndexHtml: {
      order: 'post',
      handler() {
        return [{ tag: 'script', attrs: {
          defer: true, src: './analytics.js', 'data-site': site,
          'data-release': process.env.GITHUB_SHA || 'local-build',
        }, injectTo: 'head' }, {
          // "Build this for my area": a corner button that writes a prompt for the visitor's own
          // agent. See openmapstack-skills docs/build-for-my-area.md. Corner, because the top bar
          // would cover the app header. It reports only "opened" and "copied".
          tag: 'script', attrs: {
            defer: true, src: 'https://jaakla.github.io/openmapstack-skills/build/banner.js',
            'data-demo': site, 'data-position': 'corner',
          }, injectTo: 'body',
        }];
      },
    },
  };
}
