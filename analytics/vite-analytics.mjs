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
        }, injectTo: 'head' }];
      },
    },
  };
}
