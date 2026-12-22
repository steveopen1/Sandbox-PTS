# Local secrets

This directory is intentionally ignored by git.

For ALKAID single sign-on, copy the ALKAID instance's `jwt.key` here as
`alkaid_jwt.key` (or point `ALKAID_JWT_KEY_HOST_FILE` at an absolute path outside
the repository). Compose mounts it read-only into the gateway.

For standalone API-key operation, create any random local file at that path:

```bash
openssl rand -out secrets/alkaid_jwt.key 32
```

Never commit the real key, `.env`, API tokens, sandbox state or evidence.
