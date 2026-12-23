import type { AppsPage } from './api/types';

/** The groups that still have cards when only apps matching every typed word are kept. */
export function filterGroups(groups: AppsPage['groups'], query: string): AppsPage['groups'] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return groups;
  return groups
    .map((group) => ({
      ...group,
      apps: group.apps.filter((app) => {
        const text = `${app.name} ${app.description} ${group.name}`.toLowerCase();
        return words.every((word) => text.includes(word));
      })
    }))
    .filter((group) => group.apps.length > 0);
}
