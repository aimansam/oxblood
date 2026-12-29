# Organization and exercise briefing

These files are built into the API image. A change here reaches a server with the next image, unless
its `deploy/.env` sets `OXBLOOD_SCENARIOS_DIR=/workdir/scenarios` to read them from the checkout.

Each scenario file describes one exercise in a fictional organization. Keep
`metadata.name` as the stable technical slug; changing it creates a new catalog
record. The participant-facing identity lives in these fields:

```yaml
metadata:
  organization: "Kumpulan Bintang Utara" # primary catalog label
  title: "Enterprise File Breach"     # exercise name
  summary: "Red enters through the DMZ; Blue investigates and contains the path."

spec:
  assets:
    - role: dc01                      # stable internal key
      vm_name: DC01                  # short name in UI and PVE
      kind: vm
      template: tpl-win2022-ad-auto
      networks: [dc01_vlan]
  attack_path:
    - asset: dmz_gateway
      goal: "Reach the exposed web service"
    - asset: file_server
      goal: "Access protected files"
  play_guide:
    red:
      - "Inspect the DMZ service from the assigned workstation."
      - "Follow the intended path and record each flag."
    blue:
      - "Watch DMZ and firewall events for the first suspicious source."
      - "Trace movement and preserve evidence before containment."
  vulnerabilities:
    - asset: dmz_gateway
      issue: "Documented weakness or misconfiguration"
      detail: "Explain the affected service, version, and expected attack path."
      cve_ids: []                      # add verified CVE IDs when applicable
```

Optional `spec.seed` values let two scenarios share the same topology with different
runtime seeds (the runner injects them into the DMZ Flask app, Samba share and
rsyncd module; defaults match Bank Harimau):

```yaml
spec:
  seed:
    dmz:
      api_key: "pantai-portal-2026"
      db_host: "dc01.pantai.lab"
      db_user: "svc_portal"
      db_pass: "PortalSvc@2026!"
    file_server:
      workgroup: "PANTAI"
      share_name: "PatientFiles"
      share_comment: "Hospital patient records archive"
    backup_server:
      module: "patient-archives"
      comment: "Hospital backup archives"
```

The page shows a short intended attack path and then separately lists verified
weaknesses and any CVE IDs. Each `attack_path.asset` must match an asset role
in the same scenario. A path step describes a goal, not a proven exploit.
Keep `role` stable when renaming a VM; baseline snapshots, flags, and scoring
reference it. `vm_name` changes the PVE display name and portal label, not the
guest operating system hostname. New per-run clones also retain a run prefix
in PVE so names remain unique. For an asset with `count: 3`, use
a stem such as `PC` to display PC01–PC03.
Use `restore_commands` only for commands needed after a snapshot rollback; for
example a guest whose interface needs `netplan apply` to pick up the declared
address again.
Set `provisioning.auto_baseline: true` to skip building snapshots by hand: the
first prepare of a scenario version clones, boots and checks every VM, takes
the `clean-baseline` snapshots, and then restores from them. Later prepares
and cleanups roll back instead of cloning. If baselines from another version
exist, the prepare fails and asks you to retire them; nothing is deleted
automatically. The VMs become persistent, so this trades disk for speed.
The path's setup line is derived from declared asset networks, routing rules,
and validation probes. It does not attest that the service is live; record
dated PVE and guest checks separately before calling a path verified.
A blank `vulnerabilities` list displays an explicit "not verified" state.
`play_guide` contains one to four short steps per team. The Organizations page
shows both guides to operators. A player gets only the guide for the side they play now, and only
while the exercise runs. Never write a password in it that the team should find.
A changed text reaches installed scenarios when the server restarts. Raise `version` only when the
machines change: a new version discards the saved Windows machines and builds them again.
Only attach a CVE after confirming the vulnerable
software and version in the deployed range image; a simulated weakness or
misconfiguration may have no CVE.

## Development test range

`dev/dev-range.scenario.yaml` is two 1 GB Linux machines (a VPN gateway and a file server) for
checking a platform change on a real cluster without running a full exercise. It covers building and
restoring saved machines, VPN access for both teams, range reset, one flag per team and scoring. It
has no Windows machine and no web challenges, so changes to those still need a shipped scenario.
Installing it takes about a minute. After a start or reset, give the machines about 20 seconds to boot
before opening the file share.

It is available only on an install with both of these in `deploy/.env`, after recreating the API
container (`docker compose -f deploy/docker-compose.yml up -d api`):

```bash
OXBLOOD_ENV=dev
OXBLOOD_DEV_SCENARIOS=true
```

It then appears under **Organizations → Install scenario**. Everywhere else it is not listed, and
importing, restoring or installing it is refused. `OXBLOOD_ENV` alone is not enough because `dev` is
its default, also on live installs. The production Compose file does not pass the switch on, and the
control VM setup always turns it off.

Uninstall the scenario before turning the switch off, otherwise its two machines stay in Proxmox.

A development install can share a Proxmox host with a live one: each marks the machines it creates
and refuses to remove the other's (see "Sharing a Proxmox host" in `docs/operations.md`).

Any scenario with `metadata.dev_only: true` follows the same rule. Keep them in `dev/`.
