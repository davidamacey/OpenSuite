import {themes as prismThemes} from 'prism-react-renderer';
import type {Config} from '@docusaurus/types';
import type * as Preset from '@docusaurus/preset-classic';

import {siteConfig} from './site.config';

// This runs in Node.js. Project-specific values come from site.config.ts.
const config: Config = {
  title: siteConfig.title,
  tagline: siteConfig.tagline,
  favicon: siteConfig.favicon,

  future: {
    v4: true,
  },

  markdown: {
    mermaid: true,
    hooks: {
      onBrokenMarkdownLinks: 'throw',
    },
  },
  themes: ['@docusaurus/theme-mermaid'],

  url: siteConfig.url,
  baseUrl: siteConfig.baseUrl,

  organizationName: siteConfig.organizationName,
  projectName: siteConfig.projectName,

  // A broken internal link or heading anchor fails the build.
  onBrokenLinks: 'throw',
  onBrokenAnchors: 'throw',

  i18n: {
    defaultLocale: 'en',
    locales: ['en'],
  },

  presets: [
    [
      'classic',
      {
        docs: {
          // The documentation is the whole site: its introduction is the front page.
          routeBasePath: '/',
          sidebarPath: './sidebars.ts',
          editUrl: siteConfig.editUrlBase,
        },
        blog: false,
        theme: {
          customCss: './src/css/custom.css',
        },
      } satisfies Preset.Options,
    ],
  ],

  themeConfig: {
    colorMode: {
      defaultMode: 'dark',
      respectPrefersColorScheme: false,
    },
    navbar: {
      title: siteConfig.title,
      items: [{href: siteConfig.githubRepo, position: 'right', label: 'GitHub'}],
    },
    footer: {
      style: 'dark',
      copyright: `Copyright © ${new Date().getFullYear()} ${siteConfig.copyrightHolder}. ${siteConfig.title} is open source under the ${siteConfig.license} License.`,
    },
    prism: {
      theme: prismThemes.github,
      darkTheme: prismThemes.dracula,
    },
  } satisfies Preset.ThemeConfig,
};

export default config;
