"""Job application bot for LinkedIn and Naukri.

  python main.py login                 # sign in to LinkedIn + Naukri once (by hand)
  python main.py run                   # apply on both platforms
  python main.py run -p naukri --dry-run --max 5
  python main.py report                # summary + applications.csv
  python main.py review                # reopen jobs that need you, one by one
"""
from __future__ import annotations

import argparse
import sys

from bot.config import load_config
from bot.utils import log, setup_logging


def cmd_login(cfg) -> None:
    from bot.browser import Browser

    with Browser(cfg) as b:
        b.page.goto("https://www.linkedin.com/login")
        b.context.new_page().goto("https://www.naukri.com/nlogin/login")
        print("Sign in to LinkedIn and Naukri in the two browser tabs.", flush=True)
        print("Close the browser window when you are done.", flush=True)
        b.context.wait_for_event("close", timeout=0)
    print("Sessions saved in the browser profile. You can now run:  python main.py run", flush=True)


def cmd_check(cfg) -> None:
    """Open the saved browser profile and report whether each site is signed in."""
    from types import SimpleNamespace

    from bot.browser import Browser
    from bot.linkedin import LinkedInBot
    from bot.naukri import NaukriBot

    results = {}
    with Browser(cfg) as b:
        shim = SimpleNamespace(page=b.page)
        for name, bot in (("LinkedIn", LinkedInBot), ("Naukri", NaukriBot)):
            print(f"Checking {name}…", flush=True)
            try:
                results[name] = bot.ensure_logged_in(shim)
            except Exception as exc:  # network errors, page changes
                print(f"  {name}: could not check ({str(exc).splitlines()[0][:150]})", flush=True)
                results[name] = False
    for name, ok in results.items():
        print(f"{name}: {'signed in ✓' if ok else 'NOT signed in. Use Sign in to LinkedIn & Naukri.'}", flush=True)
    if not all(results.values()):
        raise SystemExit(1)


def cmd_run(cfg, platforms: list[str]) -> None:
    from bot.answers import AnswerEngine
    from bot.base import RunBudget
    from bot.browser import Browser
    from bot.db import JobDB
    from bot.external import ExternalApplier
    from bot.linkedin import LinkedInBot
    from bot.naukri import NaukriBot

    from bot.profiles import missing_fields

    missing = missing_fields(cfg.profile)
    if missing:
        raise SystemExit("Fill these in the profile before running (the bot won't guess them): "
                         + ", ".join(missing))

    db = JobDB(cfg.path("paths.database", "data/jobs.db"))
    engine = AnswerEngine(cfg)
    external = ExternalApplier(cfg, engine)
    budget = RunBudget(cfg)
    bots = {"linkedin": LinkedInBot, "naukri": NaukriBot}

    from bot.tabs import TabDesk

    def window_closed(exc: Exception) -> bool:
        return "has been closed" in str(exc) or "Target closed" in str(exc)

    closed = False
    with Browser(cfg) as browser:
        browser.desk = TabDesk(cfg, browser.context, db)
        for name in platforms:
            log.info("=== %s ===", name.upper())
            try:
                bots[name](cfg, browser, db, engine, external, budget).run()
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                if window_closed(exc):
                    closed = True
                    break
                log.exception("[%s] stopped: %s", name, exc)
        if closed:
            log.error("The bot's Chrome window was closed, so the run stopped. Leave that window open "
                      "while the bot works (minimising it is fine). Press Start to run again.")
        else:
            try:
                browser.desk.finish()
            except Exception as exc:
                if not window_closed(exc):
                    raise
    print_summary(db)


def print_summary(db) -> None:
    print("\nStatus by platform:")
    for row in db.summary():
        print(f"  {row['platform']:<9} {row['status']:<16} {row['n']}")
    pending = db.by_status("needs_review", "manual_required")
    if pending:
        print(f"\n{len(pending)} job(s) need you: see 'Waiting on you' in the dashboard.")


def cmd_report(cfg) -> None:
    from bot.db import JobDB

    db = JobDB(cfg.path("paths.database", "data/jobs.db"))
    out = cfg.base_dir / "applications.csv"
    n = db.export_csv(out)
    print_summary(db)
    print(f"\nWrote {n} rows to {out}")


def cmd_review(cfg) -> None:
    """Open each needs_review / manual_required job so you can finish it."""
    from bot.browser import Browser
    from bot.db import JobDB

    db = JobDB(cfg.path("paths.database", "data/jobs.db"))
    rows = db.by_status("needs_review", "manual_required")
    if not rows:
        print("Nothing to review.")
        return
    with Browser(cfg) as b:
        for i, r in enumerate(rows, 1):
            url = r["external_url"] or r["url"]
            print(f"\n[{i}/{len(rows)}] {r['title']} @ {r['company']}  ({r['platform']}, {r['status']}: {r['reason']})")
            print(f"  {url}")
            b.page.goto(url, wait_until="domcontentloaded")
            ans = input("  Finish it in the browser. [a]pplied / [s]kip for good / Enter = leave for later / [q]uit: ").strip().lower()
            if ans == "q":
                break
            if ans == "a":
                db.record(r["key"], r["platform"], "applied", "finished by hand")
            elif ans == "s":
                db.record(r["key"], r["platform"], "skipped", "skipped at review")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Apply to jobs on LinkedIn and Naukri.")
    ap.add_argument("-P", "--profile", help="profile name: uses profiles/<name>/config.yaml")
    ap.add_argument("-c", "--config", help="explicit config file (overrides --profile)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("profiles", help="list profiles")
    newp = sub.add_parser("new-profile", help="create profiles/<name>/")
    newp.add_argument("name")
    newp.add_argument("--from", dest="copy_from", help="copy settings from another profile")
    newp.add_argument("--label", default="")
    delp = sub.add_parser("delete-profile", help="move profiles/<name>/ to profiles/.trash/")
    delp.add_argument("name")
    sub.add_parser("login")
    sub.add_parser("check", help="check the saved LinkedIn/Naukri sign-in")
    run = sub.add_parser("run")
    run.add_argument("-p", "--platform", nargs="+", choices=["linkedin", "naukri"], default=["linkedin", "naukri"])
    run.add_argument("--dry-run", action="store_true", help="fill forms but never submit")
    run.add_argument("--max", type=int, help="override limits.max_applications_per_run")
    sub.add_parser("report")
    sub.add_parser("review")
    dash = sub.add_parser("dashboard", help="open the web dashboard on localhost")
    dash.add_argument("--port", type=int, default=8765)
    dash.add_argument("--no-browser", action="store_true")
    dash.add_argument("--profiles-dir", help="folder holding the profiles (default: profiles/)")
    args = ap.parse_args(argv)

    from bot import profiles

    if args.cmd == "dashboard":
        from bot.dashboard import serve

        return serve(args.profiles_dir or profiles.PROFILES_DIR, args.port, open_browser=not args.no_browser)
    if args.cmd == "profiles":
        for p in profiles.list_profiles():
            print(f"  {p['id']:<20} {p['label']}")
        return None
    if args.cmd == "new-profile":
        path = profiles.create_profile(args.name, label=args.label, copy_from=args.copy_from)
        print(f"Created {path}\nFill it in, put the resume next to it, then:  python main.py -P {args.name} login")
        return None

    if args.cmd == "delete-profile":
        if input(f"Type '{args.name}' to move this profile to profiles/.trash: ").strip() != args.name:
            print("Cancelled.")
            return None
        print(f"Moved to {profiles.delete_profile(args.name)}")
        return None

    config_path = args.config or (profiles.config_path(args.profile) if args.profile else "config.yaml")
    cfg = load_config(config_path, require_resume=args.cmd == "run")
    setup_logging(cfg.path("paths.logs", "logs"))

    if args.cmd == "login":
        cmd_login(cfg)
    elif args.cmd == "check":
        cmd_check(cfg)
    elif args.cmd == "run":
        cfg.dry_run = args.dry_run
        if args.max is not None:
            cfg.data.setdefault("limits", {})["max_applications_per_run"] = args.max
        try:
            cmd_run(cfg, args.platform)
        except KeyboardInterrupt:
            print("\nStopped.")
    elif args.cmd == "report":
        cmd_report(cfg)
    elif args.cmd == "review":
        cmd_review(cfg)


if __name__ == "__main__":
    sys.exit(main())
