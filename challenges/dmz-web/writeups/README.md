# DMZ Web Challenge Writeups

Each writeup covers the pinned vulnerable version, seed prerequisites, exploit
flow and expected flag/non-flag outcome.

1. [Careers — WordPress + WP File Manager](01-careers-wordpress.md)
2. [Investors — Drupal](02-investors-drupal.md)
3. [Internal Chat — Rocket.Chat](03-chat-rocketchat.md)
4. [Network Monitoring — Cacti](04-nms-cacti.md)
5. [IT Admin — Webmin + Docker escape](05-itadmin-webmin.md)

Flag rule: **only the Webmin chain produces the host flag**. The public RCE
challenges and Cacti are independent targets with no flag.
