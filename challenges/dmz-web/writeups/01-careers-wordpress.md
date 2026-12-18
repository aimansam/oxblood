# 01 — Careers Website: WordPress + WP File Manager

## Target

- URL: `https://careers.bankharimau.lab:17321`
- Container: `careers-wordpress`
- Host bind: `${PUBLIC_IP}:17321` only
- Stack: WordPress `6.4.3` with WP File Manager plugin `6.0`
- CVE: **CVE-2020-25213**
- Outcome: unauthenticated arbitrary PHP file upload → RCE inside container
- Flag: **none**

## Vulnerability

WP File Manager before `6.9` exposes an unsafe elFinder connector PHP file
inside the plugin directory. An unauthenticated attacker can call the connector
and use upload/mkfile/put operations to write a PHP file under:

```text
wp-content/plugins/wp-file-manager/lib/files/
```

Requesting that file executes the PHP payload as the web server user.

The pinned plugin archive is
`https://downloads.wordpress.org/plugin/wp-file-manager.6.0.zip` (outer archive contains the plugin ZIP)
and is installed at image build time into `/usr/src/wordpress/wp-content/plugins/`.

## Seed prerequisites

- WordPress core install completed with admin account from `.env`.
- Plugin `wp-file-manager` activated.
- Corporate content: job listings, benefits, culture, contact page.
- The public site must not have a flag, Docker socket or host mount.

## Exploit outline (lab)

1. Browse the careers site and confirm WordPress + wp-file-manager assets.
2. Probe the elFinder connector, typically:
   `wp-content/plugins/wp-file-manager/lib/php/connector.minimal.php`
   or the bundled connector path for the plugin version.
3. Use the connector command endpoint to upload/write a PHP file under
   `lib/files/` and request it to demonstrate command execution.
4. Confirm container identity/file access is limited to the WordPress
   container.

Public PoC references: CVE-2020-25213 exploit/upload scripts, Exploit-DB and
the WordPress plugin changelog (fixed in 6.9). Exact connector path can vary
with plugin archive layout; validate during local build before the drill.

## Expected result

- Shell/RCE inside `careers-wordpress`.
- No host flag access.
- No `/var/run/docker.sock` in this container.
