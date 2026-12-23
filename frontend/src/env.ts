import { defineEnvVars } from '@sveltejs/kit/env';

// Read when the server runs. Unset is allowed: each reader has its own default.
const optional = (value: string | undefined) => value;

export const variables = defineEnvVars({
  OPENSUITE_API_URL: { schema: optional, description: 'Where the API answers.' },
  OPENSUITE_REQUIRE_SIGNIN: {
    schema: optional,
    description: 'false opens the portal pages without the household passphrase.'
  },
  OPENSUITE_GATE_SECRET_FILE: {
    schema: optional,
    description: 'File with the secret a gate in front sends. Set: requests without it are refused.'
  },
  OPENSUITE_WEB_API_TOKEN_FILE: {
    schema: optional,
    description: 'File with the token shown to the API, which asks for it behind a gate.'
  },
  OPENSUITE_SIGNOUT_URL: {
    schema: optional,
    description: 'The sign-out page of a gate in front. Empty: no link.'
  }
});
