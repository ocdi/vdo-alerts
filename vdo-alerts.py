"""Check physical usage from vdostats, independently for each VDO pool."""
import json
import os
from pathlib import Path
import re
import subprocess
import time

POOLS = {
    "ubuntu--vg-vdorootpool-vpool": "/home",
    "vg_vdo-vdopool-vpool": "/code",
}
# Minimum percent used, reminder interval (seconds), severity
LEVELS = [(98, 60, "Emergency"), (95, 600, "Critical"),
          (90, 3600, "High"), (80, 86400, "Warning")]
SAMPLE = Path("/run/vdo-usage/current")
STATE = Path(os.environ["XDG_RUNTIME_DIR"]) / "vdo-alerts.json"


def readings(text):
    for line in text.splitlines():
        fields = line.split()
        if not fields:
            continue
        device = Path(fields[0]).name
        if re.fullmatch(r"dm-\d+", device):
            device = Path(f"/sys/block/{device}/dm/name").read_text().strip()
        mount = POOLS.get(device)
        if mount:
            total, used, free = map(int, fields[1:4])
            if total <= 0 or not 0 <= used <= total or free < 0:
                raise ValueError(f"Invalid vdostats counters for {mount}")
            yield mount, 100 * used / total, free / 1024**2


def notify(title, body, critical=False):
    result = subprocess.run(
        ["/usr/bin/notify-send", "--app-name=VDO Monitor", "--print-id",
         "--icon=drive-harddisk", "--urgency=critical" if critical else "--urgency=normal",
         title, body], capture_output=True, text=True, check=True, timeout=8)
    print(f"Notification {result.stdout.strip()}: {title} — {body}")


def check(state, mount, percent, free, now):
    previous, last = state.get(mount, (0, 0))
    for threshold, interval, label in LEVELS:
        if percent >= threshold:
            if threshold > previous or now - last >= interval:
                notify(f"{label}: {mount} VDO pool {percent:.2f}% full",
                       f"{free:.1f} GiB of physical space left. Free space or expand the pool.",
                       threshold >= 95)
                last = now
            state[mount] = (threshold, last)
            return
    state.pop(mount, None)


def journal_alerts(state, missing):
    """Relay the latest warning per pool once, without claiming it's a live reading."""
    events = subprocess.run(
        ["/usr/bin/journalctl", "-b", "-u", "dm-event.service", "-t", "dmeventd",
         "-o", "json", "--output-fields=MESSAGE", "--no-pager"],
        capture_output=True, check=True, text=True, timeout=8)
    latest = {}
    for line in events.stdout.splitlines():
        event = json.loads(line)
        match = re.search(r"VDO pool (\S+) is now ([\d.]+)% full", event["MESSAGE"])
        if match and POOLS.get(match[1]) in missing:
            latest[POOLS[match[1]]] = (float(match[2]), event)
    for mount, (percent, event) in latest.items():
        key = "journal:" + mount
        stamp = int(event["__REALTIME_TIMESTAMP"]) / 1_000_000
        if stamp <= max(state.get(key, 0), state.get("last_live", 0)):
            continue
        when = time.strftime("%d %b at %H:%M", time.localtime(stamp))
        notify(f"{mount} VDO space warning",
               f"LVM reported the pool {percent:.2f}% full on {when}. Live readings unavailable.",
               percent >= 95)
        state[key] = stamp


def main():
    now = time.clock_gettime(time.CLOCK_BOOTTIME)
    try:
        state = json.loads(STATE.read_text())
    except (FileNotFoundError, ValueError):
        state = {}
    try:
        if time.time() - SAMPLE.stat().st_mtime > 180:
            raise ValueError("VDO usage data is stale")
        samples = list(readings(SAMPLE.read_text()))
    except (OSError, ValueError) as error:
        if "missing_since" not in state:
            print(error)
        samples = []
    missing = set(POOLS.values())
    for mount, percent, free in samples:
        missing.discard(mount)
        check(state, mount, percent, free, now)

    if missing:
        # Allow time for the first reading at login or after resume.
        since = state.setdefault("missing_since", now)
        if now - since >= 60:
            # Ordinary desktop accounts may have no access to the system journal.
            try:
                journal_alerts(state, missing)
            except subprocess.SubprocessError as error:
                print(f"Journal fallback unavailable: {error}")
        if (now - since >= 120 and Path("/etc/systemd/system/vdo-usage.timer").exists()
                and now - state.get("fault_sent", -3600) >= 3600):
            notify("VDO usage unavailable",
                   f"Cannot check {', '.join(sorted(missing))}. Check vdo-usage.timer.")
            state["fault_sent"] = now
    else:
        state["last_live"] = time.time()
        state.pop("missing_since", None)
        state.pop("fault_sent", None)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(STATE)


if __name__ == "__main__":
    main()
