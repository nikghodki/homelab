# Creating your own secrets

The repo is designed to be public: everything under `secrets/` and every
`cluster/**/*.enc.yaml` is SOPS-encrypted for YOUR age key (see
`examples/sops.yaml`). The snapshot ships without the original fleet's
encrypted files — they're sealed for a key you don't have, which is the point.

## What the cluster expects

Each app reads what it needs from its own secret file. The ones the core lab
uses:

| File | Holds |
|---|---|
| `secrets/litellm.enc.yaml` | the gateway's master key and database credentials |
| `secrets/observe.enc.yaml` | Grafana admin password, datasource credentials |
| `secrets/fleet.enc.yaml` | shared fleet values (notification tokens, etc.) |
| `secrets/backup.enc.yaml` | restic repository password |
| `secrets/k3s.enc.yaml` | anything k3s-side that isn't in Git plaintext |

Add more as you enable apps (the `cluster/apps/<name>/` manifests reference
their KSOPS files; `runbooks/litellm.md` is the best-documented example).

## Creating one

Write the plaintext OUTSIDE the repo (or in a gitignored scratch dir), then
encrypt it into place:

```bash
sops --encrypt ~/scratch/litellm.yaml > secrets/litellm.enc.yaml
git add secrets/litellm.enc.yaml   # the encrypted file is what gets committed
```

To edit later, open the encrypted file directly — `sops secrets/litellm.enc.yaml`
decrypts it in your `$EDITOR` and re-encrypts on save. The `encrypted_regex`
in `.sops.yaml` decides which keys are encrypted (anything matching key/token/
pass/secret, plus `data`/`stringData`); the rest stays readable so diffs and
reviews still work.

## Rules

- The age private key decrypts EVERYTHING in the repo. Back it up offline;
  losing it means re-creating every secret by hand (runbooks/age-key.md).
- Never commit plaintext. CI fails on it (`.github/scripts/check-sops.sh`).
- Rotate by re-encrypting: `runbooks/age-key.md` has the procedure.