# examples/

Templates for a fresh fleet. Nothing here is applied as-is: copy, edit, and
commit — the change flow (PR, CI, GitOps) is the same for these files as for
everything else in the repo.

| File | Copy to | What it is |
|---|---|---|
| `inventory.yml` | `hosts/inventory.yml` | The Ansible inventory: your machines and the groups each service reads |
| `host_vars/node-1.yml` | `hosts/host_vars/<node>.yml` | Per-node variables: k3s placement and restic backup paths |
| `sops.yaml` | `.sops.yaml` | SOPS creation rules — paste YOUR age public key |
| `secrets/README.md` | (read first) | How to create your own encrypted secrets |

The placeholder conventions (what `alex`, `lab.example`, `192.168.1.x` and
friends mean, and what to replace them with) are in the
[Quickstart](../QUICKSTART.md#2-replace-the-placeholders).

For the full shape of each file, the scrubbed originals are the reference:
`hosts/inventory.yml` and `hosts/host_vars/` in this repo show a real (if
placeholder-ized) five-node fleet, including backup paths, AIBOM scan config
and k3s node settings the minimal examples omit.

About the web front door: `cluster/platform/edge` (kube-vip + CoreDNS + Caddy)
serves `*.<your-domain>` from the cluster and wants two or more nodes for VIP
high availability. On a single-node lab, leave that Application out and reach
services by node IP; to enable it later, add an `edge` group to your
inventory listing the front-door nodes, and see `runbooks/edge.md`.