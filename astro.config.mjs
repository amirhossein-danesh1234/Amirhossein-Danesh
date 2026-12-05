import { defineConfig } from 'astro/config';
import sitemap from '@astrojs/sitemap';

export default defineConfig({
  site: 'https://amirhossein-danesh.ir',
  output: 'static',
  integrations: [sitemap({
    filter: (page) => !['/music', '/music-admin', '/focus'].includes(new URL(page).pathname.replace(/\/$/, '')),
  })],
});
