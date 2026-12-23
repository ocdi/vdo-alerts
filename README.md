# VDO desktop alerts

This tool warns desktop users when the physical storage behind `/home` or
`/code` is filling up. `df` reports free space in the logical filesystem. With
VDO deduplication and compression, the physical pool can fill up while `df`
still shows hundreds of GiB free. At that point writes can fail and XFS can
shut down the filesystem.

To see the most recent physical counters and when they were collected:

```sh
cat /run/vdo-usage/current
stat -c 'Updated: %y' /run/vdo-usage/current
```

The tool only reads usage and sends notifications. It never deletes files,
trims volumes or extends a pool.

## What runs where

| Source | Installed location | Role |
| --- | --- | --- |
| `system/vdo-usage.timer` | `/etc/systemd/system/vdo-usage.timer` | Starts the collector at boot and every minute. |
| `system/vdo-usage.service` | `/etc/systemd/system/vdo-usage.service` | Runs `vdostats` as root and publishes a complete sample by renaming `next` to `current` in `/run/vdo-usage/`. |
| `user/vdo-alerts.timer` | `/etc/systemd/user/vdo-alerts.timer` | Starts 10 seconds into a graphical session and checks every minute. |
| `user/vdo-alerts.service` | `/etc/systemd/user/vdo-alerts.service` | Runs the notifier as the desktop user. |
| `vdo-alerts.py` | `/usr/local/libexec/vdo-alerts.py` | Calculates usage, tracks reminders and calls `notify-send` on the user's session bus. |

The collector runs once for the machine, even while nobody is logged in.
All local users can read its pool names and usage counters. The desktop timer
is **globally enabled** through `graphical-session.target`. Each desktop user
gets independent alerts and reminder state in `$XDG_RUNTIME_DIR/vdo-alerts.json`.
The timer skips system accounts and the login screen. Terminal-only logins
do not receive desktop alerts.

## Alert policy

The notifier calculates `100 × Used / 1K-blocks` from `vdostats` and converts
`Available` to GiB. This avoids triggering on the rounded `Use%` column.

| Physical usage | Message | Repeat while in this range | Desktop urgency |
| --- | --- | --- | --- |
| 80% to <90% | Warning | Daily | Normal |
| 90% to <95% | High | Hourly | Normal |
| 95% to <98% | Critical | Every 10 minutes | Critical |
| 98% and above | Emergency | Every minute | Critical |

Crossing into a higher range triggers an alert on the next check. Dropping
below 80% clears that pool's reminder state. The timers run independently,
so a new reading can take another minute to reach the desktop.

A missing, invalid or older-than-three-minutes sample starts a grace period.
After one minute the notifier tries to relay the latest relevant `dmeventd`
warning from this boot, with its timestamp. This fallback depends on the
user's journal permissions. After two minutes of missing readings it warns
that monitoring is unavailable and repeats hourly until readings resume.

## Install or update on Ubuntu

The running installation uses copies of the files in this directory. Editing
these sources has no effect until you install them. Run the following from
the project directory as your normal **desktop user**:

```sh
sudo apt install vdo libnotify-bin python3
sudo vdostats
```

Check the device names against `POOLS` in `vdo-alerts.py` before installing.
The current machine uses:

| Device-mapper name | Label shown in alerts |
| --- | --- |
| `ubuntu--vg-vdorootpool-vpool` | `/home` |
| `vg_vdo-vdopool-vpool` | `/code` |

Use the exact device names, including doubled hyphens. If `vdostats` shows
`dm-N`, read `/sys/block/dm-N/dm/name` to find the persistent name. Update
`LEVELS` in descending order to change thresholds or reminder intervals
(seconds).

```sh
/usr/bin/python3 -B -m unittest -v
sh install.sh
```

`install.sh` uses `sudo` for the shared files and system configuration. It
replaces the five files listed above and starts the timer in the invoking
desktop. Other desktop users can log out and back in, or run these commands
in their own graphical session:

```sh
systemctl --user daemon-reload
systemctl --user restart vdo-alerts.timer
```

If migrating from an earlier per-user setup, check `systemctl --user cat
vdo-alerts.service vdo-alerts.timer`. Files under `~/.config/systemd/user/`
override the global versions. Back up and remove any old local overrides,
then reload and restart the user timer as above.

## Verify and troubleshoot

```sh
systemctl list-timers vdo-usage.timer
systemctl --global is-enabled vdo-alerts.timer
systemctl --user list-timers vdo-alerts.timer
systemctl --user show vdo-alerts.service -p FragmentPath
journalctl -b -u vdo-usage.service -n 20
journalctl --user -b -u vdo-alerts.service -n 20
journalctl -b -t dmeventd -g 'VDO pool'
```

The timers should be active. Both services are one-shot jobs and normally
show `inactive (dead)` between checks. To refresh the sample and run one real
check, use:

```sh
sudo systemctl start vdo-usage.service
systemctl --user start vdo-alerts.service
```

Healthy pools below 80% produce no alert. Test desktop delivery independently:

```sh
notify-send --app-name='VDO Monitor' --icon=drive-harddisk 'VDO Monitor test' 'Desktop notification test'
```

The unit tests use simulated readings and mock notifications. They require
no root access and make no changes to the live monitor or storage.

## Disable

Disable the global desktop timer, stop it in the current desktop and disable
the collector:

```sh
sudo systemctl --global disable vdo-alerts.timer
systemctl --user daemon-reload
systemctl --user stop vdo-alerts.timer
sudo systemctl disable --now vdo-usage.timer
```

Other already-running desktops should also stop their user timer or log out
before the collector is stopped to avoid a missing-readings warning.
