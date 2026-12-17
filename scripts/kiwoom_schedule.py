"""Register local, read-only Kiwoom market snapshot jobs on Windows.

Credentials remain in the original TXT files. The ignored local config stores
only file paths. No orders, account queries, or repository data uploads.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from kiwoom_rest import KST, KiwoomClient, KiwoomError
from kiwoom_snapshot import fetch_batch

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".kiwoom-private"
CONFIG = PRIVATE / "schedule.json"
SLOTS = ("0930", "1200", "1430", "2010")
PREFIX = "Mode2-Kiwoom-"
PS_REGISTER = r"""
$ErrorActionPreference = 'Stop'
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
foreach ($slot in @('0930','1200','1430','2010')) {
    $hour = [int]$slot.Substring(0,2)
    $minute = [int]$slot.Substring(2,2)
    $at = [DateTime]::Today.AddHours($hour).AddMinutes($minute)
    $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At $at
    $arg = '-u "' + $env:MODE2_SCHEDULE_SCRIPT + '" run ' + $slot
    $action = New-ScheduledTaskAction -Execute $env:MODE2_SCHEDULE_PYTHON -Argument $arg -WorkingDirectory $env:MODE2_SCHEDULE_ROOT
    $name = 'Mode2-Kiwoom-' + $slot
    Register-ScheduledTask -TaskName $name -Description 'Read-only local SOR market snapshots; market-day guard; no trading' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
    $task = Get-ScheduledTask -TaskName $name
    $info = Get-ScheduledTaskInfo -TaskName $name
    Write-Output ('REGISTERED ' + $task.TaskName + ' | ' + $task.State + ' | Next: ' + $info.NextRunTime.ToString('yyyy-MM-dd HH:mm:ss'))
}
"""
PS_STATUS = r"""
$ErrorActionPreference = 'Stop'
foreach ($slot in @('0930','1200','1430','2010')) {
    $name = 'Mode2-Kiwoom-' + $slot
    $task = Get-ScheduledTask -TaskName $name
    $info = Get-ScheduledTaskInfo -TaskName $name
    Write-Output ('TASK ' + $task.TaskName + ' | ' + $task.State + ' | Next: ' + $info.NextRunTime.ToString('yyyy-MM-dd HH:mm:ss') + ' | Result: ' + $info.LastTaskResult)
}
"""

def require_windows():
    if os.name != "nt":
        raise KiwoomError("Install and run this scheduler on the Windows PC with the registered Kiwoom IP.")

def select_key_paths():
    import tkinter as tk
    from tkinter import filedialog
    window = tk.Tk()
    window.withdraw()
    window.attributes("-topmost", True)
    try:
        app = filedialog.askopenfilename(parent=window, title="Select Kiwoom App Key TXT",
                                         filetypes=[("Text files", "*.txt")])
        if not app:
            raise KiwoomError("App Key selection cancelled.")
        secret = filedialog.askopenfilename(parent=window, title="Select Kiwoom App Secret TXT",
                                            filetypes=[("Text files", "*.txt")])
        if not secret:
            raise KiwoomError("App Secret selection cancelled.")
        if Path(app).resolve() == Path(secret).resolve():
            raise KiwoomError("Select two different credential files.")
        return {"app_path": str(Path(app).resolve()), "secret_path": str(Path(secret).resolve())}
    finally:
        window.destroy()

def read_keys(config):
    try:
        keys = tuple(Path(config[name]).read_text(encoding="utf-8-sig").strip()
                     for name in ("app_path", "secret_path"))
    except (OSError, UnicodeError, KeyError, TypeError):
        raise KiwoomError("Credential files unavailable; reinstall task setup.") from None
    if not all(keys):
        raise KiwoomError("Credential file is empty.")
    return keys

def powershell(code, env=None):
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive",
                             "-Command", code], env=env)
    if result.returncode:
        raise KiwoomError("Windows task command failed; check output above.")

def check_timezone():
    if datetime.now().astimezone().utcoffset() != timedelta(hours=9):
        raise KiwoomError("Windows local clock must be UTC+09:00 (Korea).")

def slot_is_current(now, slot):
    target = now.replace(hour=int(slot[:2]), minute=int(slot[2:]), second=0, microsecond=0)
    return now.weekday() < 5 and timedelta(0) <= now - target <= timedelta(minutes=5)

def install():
    require_windows()
    check_timezone()
    config = select_key_paths()
    # Full token validation and a read-only 3-stock sample before scheduling.
    app, secret = read_keys(config)
    client = KiwoomClient(app, secret, mode="live")
    client.authenticate()
    codes = ["005930", "000660", "034020"]
    test = fetch_batch(client, codes, "SOR", {})
    if set(test) != set(codes):
        raise KiwoomError("Preflight did not return all three sample stocks.")
    print("PREFLIGHT OK (3/3 SOR quotes; credentials not printed)")
    PRIVATE.mkdir(exist_ok=True)
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    tmp.replace(CONFIG)
    env = dict(os.environ)
    env.update(MODE2_SCHEDULE_SCRIPT=str(Path(__file__).resolve()),
               MODE2_SCHEDULE_PYTHON=sys.executable,
               MODE2_SCHEDULE_ROOT=str(ROOT))
    powershell(PS_REGISTER, env)
    print("REGISTRATION COMPLETE: four local Windows tasks.")
    print("PC must be awake, online and logged in to this Windows user at scheduled times.")
    print("No credential values stored in scheduler configuration or uploaded.")
    print("Market-wide coverage and first scheduled live run still need verification.")
    return 0

def execute(slot, manual=False):
    require_windows()
    check_timezone()
    now = datetime.now(KST)
    PRIVATE.mkdir(exist_ok=True)
    logs = PRIVATE / "logs"
    logs.mkdir(exist_ok=True)
    path = logs / (now.strftime("%Y%m%d_%H%M%S") + "_" + slot + ".log")
    with path.open("w", encoding="utf-8") as log:
        def note(message):
            print(message, file=log, flush=True)
            print(message, flush=True)
        note("Start: " + now.isoformat() + " | slot: " + slot)
        if not manual and not slot_is_current(now, slot):
            note("MISSED SLOT: outside 5-minute schedule window or weekend; no stale snapshot saved.")
            return 2
        try:
            config = json.loads(CONFIG.read_text(encoding="utf-8"))
            app, secret = read_keys(config)
            env = dict(os.environ, KIWOOM_APP_KEY=app, KIWOOM_APP_SECRET=secret,
                       PYTHONIOENCODING="utf-8")
            cmd = [sys.executable, "-u", str(ROOT / "scripts" / "kiwoom_snapshot.py"),
                   "--all", "--save", "--venue", "SOR", "--slot", slot]
            if not manual:
                cmd.append("--market-day-check")
            result = subprocess.run(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
            note("Exit code: " + str(result.returncode))
            note("Finish: " + datetime.now(KST).isoformat())
            return result.returncode
        except (KiwoomError, OSError, ValueError):
            note("FAILED: credential config or data collector unavailable. No credentials printed.")
            return 1

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("install")
    sub.add_parser("status")
    sub.add_parser("test", help="Collect a labeled manual full-market snapshot; no scheduled timestamp")
    run = sub.add_parser("run")
    run.add_argument("slot", choices=SLOTS)
    args = parser.parse_args()
    try:
        if args.command == "install":
            return install()
        if args.command == "status":
            require_windows()
            powershell(PS_STATUS)
            return 0
        if args.command == "test":
            return execute("manual", manual=True)
        return execute(args.slot)
    except (KiwoomError, OSError, ImportError) as exc:
        print("Scheduler failed:", exc)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
