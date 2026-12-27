import type {SidebarsConfig} from '@docusaurus/plugin-content-docs';

const category = (label: string, items: string[]) => ({type: 'category' as const, label, items});

const sidebars: SidebarsConfig = {
  docsSidebar: [
    'intro',
    category('Getting started', [
      'getting-started/requirements',
      'getting-started/install',
      'getting-started/first-run',
      'getting-started/configuration',
      'getting-started/secrets',
      'getting-started/upgrading',
    ]),
    category('Connecting the apps', [
      'apps/opentranscribe',
      'apps/openaudio',
      'apps/openprocessor',
      'apps/ring-detector',
    ]),
    category('Using OpenSuite', [
      'using/home',
      'using/search',
      'using/ask',
      'using/moments',
      'using/phone',
    ]),
    category('Hearth', ['hearth/open-webui-tool']),
    category('Operations', [
      'operations/backup-restore',
      'operations/shared-database',
      'operations/monitoring',
      'operations/gpu-and-cpu',
      'operations/troubleshooting',
      'operations/uninstall',
    ]),
    category('Architecture', [
      'architecture/overview',
      'architecture/data-model',
      'architecture/sync',
      'architecture/search-and-ranking',
      'architecture/ask',
      'architecture/security',
    ]),
    category('Development', [
      'development/contributing',
      'development/testing',
      'development/contract',
      'development/lanes',
      'development/releasing',
    ]),
    category('Reference', ['reference/configuration', 'reference/api']),
  ],
};

export default sidebars;
