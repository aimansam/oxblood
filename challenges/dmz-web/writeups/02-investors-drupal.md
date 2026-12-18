# 02 — Investors Website: Drupal

## Target

- URL: `https://investors.pantaidamai.lab:24683`
- Container: `investors-drupal`
- Host bind: `${PUBLIC_IP}:24683` only
- Stack: Drupal `7.57`
- CVE: **CVE-2018-7600** (Drupalgeddon2)
- Outcome: unauthenticated remote code execution inside container
- Flag: **none**

## Vulnerability

Drupal before `7.58` (and affected 8.x branches) is vulnerable to remote code
execution through multiple subsystems with default/common module
configurations. The public Drupalgeddon2 exploit targets a Form API request and
executes attacker-controlled code on the Drupal host.

## Seed prerequisites

- Drupal 7.57 base image.
- Site installed with SQLite/MySQL; `db-public` database credentials from
  `.env`.
- Corporate investor/newroom content and a realistic theme/menu.
- No flag, no Docker socket, no host filesystem mount.

## Exploit outline (lab)

1. Confirm Drupal 7.57 on `investors.pantaidamai.lab:24683`.
2. Run a Drupalgeddon2 PoC against the site URL, for example the public
   `CVE-2018-7600` exploit scripts.
3. Execute `id` or `hostname` to confirm code execution in the container.
4. Note the container cannot read `/opt/oxblood/flags` or access Docker.

Public PoC references: Exploit-DB 44448 / 44449 / 44482, the a2u and g0rx
GitHub PoCs, and Drupal SA-CORE-2018-002.

## Expected result

- Unauthenticated RCE inside `investors-drupal`.
- No host flag access.
- No flag in database, image or container filesystem.
