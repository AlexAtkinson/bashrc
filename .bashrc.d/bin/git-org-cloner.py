#!/usr/bin/env python3
"""
Clone all repositories of a GitHub organization (or user) in parallel.

Existing clones are skipped. With --pull, each existing clone has its default
branch fast-forwarded without changing the checked-out branch. If the GitHub
default and remote HEAD are unavailable, main and master are used if present:
  - If the default branch is checked out: git pull --ff-only
  - Otherwise:                            git fetch <remote> <default>:<default>

Authentication (needed for private repos and higher API rate limits) is taken
from GH_TOKEN, GITHUB_TOKEN, or `gh auth token`, in that order.
The token must have access to the private repositories. Git cloning also
requires SSH or HTTPS credentials with access to those repositories.
Cloning uses HTTPS by default; pass --ssh to use SSH instead.

Examples:
    git-org-cloner --org AlexAtkinson
    git-org-cloner --org AlexAtkinson --pull -j 8 --dest ~/git/alexatkinson
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path

try:
    from rich.console import Console, Group
    from rich.live import Live
    from rich.panel import Panel
    from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn, TimeElapsedColumn
    from rich.spinner import Spinner
    from rich.table import Table
    from rich.text import Text
    HAS_RICH = True
except ImportError:
    HAS_RICH = False

API = os.environ.get("GITHUB_API_URL", "https://api.github.com")

STYLES = {
    "cloned": "bold green",
    "updated": "bold cyan",
    "up to date": "green",
    "skipped": "dim",
    "failed": "bold red",
}


@dataclass
class Result:
    repo: str
    status: str
    detail: str = ""


def get_token():
    for var in ("GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(var):
            return os.environ[var]
    if shutil.which("gh"):
        proc = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    return None


def api_get_all(path, token):
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    items, page = [], 1
    while True:
        sep = "&" if "?" in path else "?"
        req = urllib.request.Request(f"{API}{path}{sep}per_page=100&page={page}", headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            batch = json.load(resp)
        items.extend(batch)
        if len(batch) < 100:
            return items
        page += 1


def list_repos(owner, token):
    try:
        return api_get_all(f"/orgs/{owner}/repos?type=all", token)
    except urllib.error.HTTPError as err:
        if err.code != 404:
            raise
    # Not an org; combine public repos with accessible private user repos.
    repos = api_get_all(f"/users/{owner}/repos?type=owner", token)
    if token:
        accessible = api_get_all("/user/repos?affiliation=owner,collaborator&visibility=all", token)
        seen = {repo["id"] for repo in repos}
        for repo in accessible:
            if repo["owner"]["login"].lower() == owner.lower() and repo["id"] not in seen:
                repos.append(repo)
                seen.add(repo["id"])
    return repos


def git(args, cwd=None):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    proc = subprocess.run(
        ["git", *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, check=False,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def last_line(text):
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for ln in lines:
        if ln.startswith(("fatal:", "error:", "!")):
            return " ".join(ln.split())
    return lines[-1] if lines else "unknown error"


def process_repo(repo, dest, pull, use_https, set_action):
    name = repo["name"]
    path = dest / name

    if not path.exists():
        set_action("cloning")
        url = repo["clone_url"] if use_https else repo["ssh_url"]
        rc, _, err = git(["clone", "--quiet", url, str(path)])
        if rc != 0:
            return Result(name, "failed", last_line(err))
        return Result(name, "cloned", repo.get("default_branch", ""))

    if not pull:
        return Result(name, "skipped", "already cloned")

    rc, _, _ = git(["rev-parse", "--git-dir"], cwd=path)
    if rc != 0:
        return Result(name, "failed", f"{path} exists but is not a git repo")

    set_action("pulling")
    default = repo.get("default_branch")
    if default:
        branches = [default]
    else:
        rc, refs, err = git(["ls-remote", "--symref", "origin", "HEAD",
                             "refs/heads/main", "refs/heads/master"], cwd=path)
        if rc != 0:
            return Result(name, "failed", f"cannot discover remote branches: {last_line(err)}")
        lines = [line.split() for line in refs.splitlines()]
        heads = [parts[1].removeprefix("refs/heads/") for parts in lines
                 if len(parts) == 3 and parts[0] == "ref:"
                 and parts[1].startswith("refs/heads/") and parts[2] == "HEAD"]
        if heads:
            branches = [heads[0]]
        else:
            remote_refs = {parts[1] for parts in lines if len(parts) == 2}
            branches = [branch for branch in ("main", "master")
                        if f"refs/heads/{branch}" in remote_refs]
        if not branches:
            return Result(name, "skipped", "no default branch or remote main/master")

    results = [update_branch(name, path, branch) for branch in branches]
    if len(results) == 1:
        return results[0]
    status = ("failed" if any(result.status == "failed" for result in results)
              else "updated" if any(result.status == "updated" for result in results)
              else "up to date")
    detail = "; ".join(f"{branch}: {result.status} ({result.detail})"
                       for branch, result in zip(branches, results))
    return Result(name, status, detail)


def update_branch(name, path, default):
    _, current, _ = git(["symbolic-ref", "--short", "-q", "HEAD"], cwd=path)
    _, remote, _ = git(["config", "--get", f"branch.{default}.remote"], cwd=path)
    remote = remote or "origin"
    _, before, _ = git(["rev-parse", "-q", "--verify", f"refs/heads/{default}"], cwd=path)

    if current == default:
        rc, _, err = git(["pull", "--ff-only", remote, default], cwd=path)
    else:
        # Fast-forwards the local default branch in place; refuses non-ff updates.
        rc, _, err = git(["fetch", remote, f"{default}:{default}"], cwd=path)
    if rc != 0:
        return Result(name, "failed", f"{default}: {last_line(err)}")

    _, after, _ = git(["rev-parse", "-q", "--verify", f"refs/heads/{default}"], cwd=path)
    if before == after:
        return Result(name, "up to date", default)
    if not before:
        return Result(name, "updated", f"{default} created at {after[:7]}")
    return Result(name, "updated", f"{default} {before[:7]}..{after[:7]}")


class Tracker:
    """Thread-safe record of in-flight repos for the status frame."""

    def __init__(self):
        self.lock = threading.Lock()
        self.active = {}

    def setter(self, name):
        def set_action(action):
            with self.lock:
                self.active[name] = (action, time.monotonic())
        return set_action

    def done(self, name):
        with self.lock:
            self.active.pop(name, None)

    def snapshot(self):
        with self.lock:
            return sorted(self.active.items(), key=lambda kv: kv[1][1])


def run(repos, args, dest):
    tracker = Tracker()
    counts = {k: 0 for k in STYLES}
    total = len(repos)

    def task(repo):
        set_action = tracker.setter(repo["name"])
        set_action("queued")
        try:
            return process_repo(repo, dest, args.pull, args.https, set_action)
        except Exception as exc:  # pylint: disable=broad-except
            return Result(repo["name"], "failed", str(exc))
        finally:
            tracker.done(repo["name"])

    console = Console(highlight=False) if HAS_RICH else None
    width = max((len(r["name"]) for r in repos), default=10)

    if HAS_RICH:
        progress = Progress(
            TextColumn("[bold]Overall"),
            BarColumn(bar_width=None),
            MofNCompleteColumn(),
            TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
            TimeElapsedColumn(),
            expand=True,
        )
        overall = progress.add_task("overall", total=total)
        spinners = {}

        def render():
            table = Table.grid(padding=(0, 1), expand=True)
            table.add_column(width=2)
            table.add_column(ratio=1, no_wrap=True)
            table.add_column(width=8)
            table.add_column(width=6, justify="right")
            now = time.monotonic()
            for name, (action, started) in tracker.snapshot():
                if action == "queued":
                    continue
                spinner = spinners.setdefault(name, Spinner("dots", style="cyan"))
                table.add_row(spinner, name, Text(action, style="yellow"), f"{now - started:4.1f}s")
            if not table.rows:
                table.add_row("", Text("idle", style="dim"), "", "")
            panel = Panel(
                table,
                title=f"[bold]{args.org}[/] → {dest}",
                subtitle=f"{args.threads} threads{' · pull' if args.pull else ''}",
                border_style="blue",
            )
            return Group(panel, progress)

    def report(res):
        counts[res.status] += 1
        if HAS_RICH:
            line = Text()
            line.append(f"{res.repo:<{width}}  ", style="bold")
            line.append(f"{res.status:<10}", style=STYLES[res.status])
            if res.detail:
                line.append(f"  {res.detail}", style="red" if res.status == "failed" else "dim")
            live.console.print(line)
            progress.advance(overall)
        else:
            done = sum(counts.values())
            print(f"[{done}/{total}] {res.repo:<{width}}  {res.status:<10}  {res.detail}", flush=True)

    executor = ThreadPoolExecutor(max_workers=args.threads)
    pending = {executor.submit(task, r) for r in repos}
    live = Live(render(), console=console, refresh_per_second=12, transient=False) if HAS_RICH else None
    try:
        if live:
            live.start()
        while pending:
            finished, pending = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
            for fut in finished:
                report(fut.result())
            if live:
                live.update(render())
    except KeyboardInterrupt:
        executor.shutdown(wait=False, cancel_futures=True)
        if live:
            live.stop()
        print("Interrupted.", file=sys.stderr)
        return 130
    finally:
        if live and live.is_started:
            live.update(Group(progress))
            live.stop()
            if not console.is_terminal:
                console.print()
    executor.shutdown(wait=True)

    summary = "  ".join(f"{k}: {v}" for k, v in counts.items() if v)
    if HAS_RICH:
        console.print(f"[bold]Done.[/] {summary}")
    else:
        print(f"Done. {summary}")
    return 1 if counts["failed"] else 0


def main():
    parser = argparse.ArgumentParser(
        prog="git-org-cloner",
        description="Clone all repos of a GitHub org/user in parallel; optionally update default branches.",
    )
    parser.add_argument("--org", required=True, help="GitHub organization or user")
    parser.add_argument("--pull", action="store_true",
                        help="fast-forward the default branch of already-cloned repos (checked-out branch is kept)")
    parser.add_argument("-j", "--threads", type=int, default=4, help="parallel workers (default: 4)")
    parser.add_argument("--dest", default=".", help="directory to clone into (default: current directory)")
    transport = parser.add_mutually_exclusive_group()
    transport.add_argument("--https", dest="https", action="store_true", default=True,
                           help="clone via HTTPS (default)")
    transport.add_argument("--ssh", dest="https", action="store_false", help="clone via SSH instead of HTTPS")
    parser.add_argument("--no-archived", action="store_true", help="exclude archived repositories")
    args = parser.parse_args()

    if args.threads < 1:
        parser.error("--threads must be >= 1")

    dest = Path(args.dest).expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)

    token = get_token()
    try:
        repos = list_repos(args.org, token)
    except urllib.error.HTTPError as err:
        print(f"ERROR: GitHub API returned {err.code} for '{args.org}': {err.reason}", file=sys.stderr)
        return 1
    except urllib.error.URLError as err:
        print(f"ERROR: Unable to reach GitHub API: {err.reason}", file=sys.stderr)
        return 1

    if args.no_archived:
        repos = [r for r in repos if not r.get("archived")]
    repos.sort(key=lambda r: r["name"].lower())

    if not repos:
        print(f"No repositories found for '{args.org}'.")
        return 0
    if not token:
        print("NOTICE: No GitHub token found; only public repos are listed.", file=sys.stderr)

    return run(repos, args, dest)


if __name__ == "__main__":
    sys.exit(main())
