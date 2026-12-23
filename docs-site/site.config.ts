/** Every project-specific value of the docs site; docusaurus.config.ts reads them from here. */

const githubRepo = 'https://github.com/davidamacey/OpenSuite';

export const siteConfig = {
  title: 'OpenSuite',
  tagline: 'One home page, one search and one place to ask across your self-hosted media apps',
  favicon: 'img/favicon.svg',

  // GitHub Pages deployment target.
  organizationName: new URL(githubRepo).pathname.split('/')[1],
  projectName: 'OpenSuite',
  url: 'https://davidamacey.github.io',
  baseUrl: '/OpenSuite/',

  githubRepo,
  editUrlBase: `${githubRepo}/tree/main/docs-site/`,

  license: 'AGPL-3.0',
  copyrightHolder: 'OpenSuite contributors',
};
