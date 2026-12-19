"""Refresh Supreme Values on this PC and send changed snapshots to GitHub."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


REPOSITORY_NAME = "lithium1on/mm2-tradeutils"
REPOSITORY = f"https://github.com/{REPOSITORY_NAME}.git"
SNAPSHOT = "data/supremevalues.json"
VALUES = "TradeValues.luau"


def publish(args, log):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    def run(command, checkout, timeout=90, env=None):
        subprocess.run(
            command, cwd=checkout, stdout=log, stderr=subprocess.STDOUT,
            check=True, timeout=timeout, env=env, creationflags=flags,
        )

    with TemporaryDirectory(prefix="mm2-daily-refresh-") as work:
        checkout = Path(work)
        git = [str(args.git)]
        run([*git, "-c", "core.autocrlf=false", "clone", "--depth", "1",
             "--single-branch", "--branch", "main", REPOSITORY, "."], checkout)
        run([*git, "config", "core.autocrlf", "false"], checkout)

        before = (checkout / VALUES).read_bytes()
        refresh_env = os.environ.copy()
        for secret in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN"):
            refresh_env.pop(secret, None)
        python = Path(sys.executable)
        if python.name.lower() == "pythonw.exe":
            python = python.with_name("python.exe")
        run([str(python), "-u", "src/update_roblox_values.py"], checkout, timeout=240, env=refresh_env)
        values = (checkout / VALUES).read_bytes()
        if values == before:
            latest = subprocess.run(
                [str(args.gh), "api", f"repos/{REPOSITORY_NAME}/releases/latest", "--jq",
                 '.assets[] | select(.name == "TradeValues.luau") | .digest'],
                cwd=checkout, stdout=subprocess.PIPE, stderr=log, text=True,
                check=True, timeout=45, creationflags=flags,
            ).stdout.strip()
            if latest == "sha256:" + sha256(values).hexdigest():
                print("The latest release already contains these values.", file=log, flush=True)
            elif args.dry_run:
                print("The release needs a rebuild. Dry run skipped the workflow.", file=log, flush=True)
            else:
                run([str(args.gh), "workflow", "run", "refresh-values.yml", "--repo", REPOSITORY_NAME,
                     "--ref", "main", "-f", "use_saved_snapshot=true"], checkout)
                print("Sent the saved snapshot to GitHub Actions for publication.", file=log, flush=True)
            return
        if args.dry_run:
            print("Fresh values are available. Dry run skipped the push.", file=log, flush=True)
            return

        run([*git, "add", "--", SNAPSHOT, VALUES], checkout)
        run([*git, "commit", "-m", "Refresh Supreme Values snapshot"], checkout)
        helper = f'!"{args.gh.as_posix()}" auth git-credential'
        run([*git, "-c", "credential.helper=", "-c", f"credential.helper={helper}",
             "push", "origin", "HEAD:main"], checkout)
        print("Pushed the new values. GitHub Actions will publish the release.", file=log, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--git", type=Path, default=Path("git"))
    parser.add_argument("--gh", type=Path, default=Path("gh"))
    parser.add_argument("--log", type=Path, help="write the most recent refresh log to this file")
    parser.add_argument("--dry-run", action="store_true", help="fetch and build a snapshot without pushing")
    args = parser.parse_args()

    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
    log = args.log.open("w", encoding="utf-8") if args.log else sys.stdout
    try:
        print(f"Supreme Values refresh at {datetime.now(timezone.utc).isoformat()}", file=log, flush=True)
        publish(args, log)
    except (OSError, subprocess.SubprocessError) as error:
        print(f"Refresh failed: {error}", file=log, flush=True)
        return 1
    finally:
        if args.log:
            log.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
