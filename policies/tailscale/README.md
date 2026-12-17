# Tailscale policy

Two files, one policy:

- `policy.hujson` — the **anonymized example**: structure, tags, grants and tests with placeholder
  identities (`you/family/guest@example.com`). Read it to understand the tailnet; don't apply it.
- `secrets/tailscale-policy.enc.hujson` — the **real policy**, whole-file SOPS-encrypted for the fleet
  age key because it names real accounts (the repo is public; the age private key never is). The key
  lives on dgx-1 by default; the Tailscale console remains the runtime source of truth.

Tailscale runs the `tests` block when you apply a policy and refuses one that breaks them.

## Change the policy

On a machine with the age key (dgx-1 by default):

1. `sops -d secrets/tailscale-policy.enc.hujson > /tmp/policy.hujson`, edit it, and add a test for the
   new rule.
2. Re-encrypt (`sops -e /tmp/policy.hujson > secrets/tailscale-policy.enc.hujson`) and open a PR with
   the blob. The diff is opaque by design — that is what secrets are for — so describe the change in
   the PR body.
3. After merge, paste the decrypted policy into the Tailscale admin console (Access controls) and
   check that the tests pass.

## First-time tag order

(a tag can only be applied once the live policy defines its `tagOwners`):
1. In Access controls, add only the `tagOwners` block to the current policy and save. Nothing else
   changes, so access stays as it is.
2. Tag the fleet devices (list at the top of `policy.hujson`). Tagged devices stop belonging to a
   person, and their keys no longer expire.
3. Apply the full decrypted policy, check that the tests pass, and save.
4. From a family device, check that Home Assistant and Open WebUI still open.

Later (plan): apply from CI with Tailscale's GitOps action and an API key in GitHub secrets.