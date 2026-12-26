# Database backups

`scripts/backup_db.sh` dumps the `oxblood` database to `/var/backups/oxblood` (`/DATA/Backups/oxblood` on a
server that already has that folder; override with `BACKUP_DIR`), verifies the dump, and keeps 14 days. The copies are
on the same disk as the database: copy them elsewhere now and then.

Run once by hand:

    scripts/backup_db.sh

Schedule it nightly at 02:30 with systemd (this also turns on updates from the web UI):

    sudo scripts/update.sh --setup
    systemctl list-timers oxblood-backup.timer

Restore into a database (stop the API first):

    gunzip -c /var/backups/oxblood/<file>.sql.gz | docker exec -i oxblood-postgres psql -U oxblood -d oxblood

On a new server, also set `OXBLOOD_INSTALL_ID` to the old install's id so it may manage the machines the old one made
(see "Sharing a Proxmox host" in `docs/operations.md`).

Test a restore on a throwaway Postgres container before you need it.
