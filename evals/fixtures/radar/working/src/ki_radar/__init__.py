"""ki-radar: collects AI news into a daily digest."""
import argparse
from ki_radar.commands import first_run, run

def main(argv=None, *, http=None, now=None):
    parser = argparse.ArgumentParser(prog="ki-radar")
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run", help="collect and summarise today's news")
    run_parser.set_defaults(func=run)
    first = sub.add_parser("first-run", help="set up the profile, then run")
    first.set_defaults(func=first_run)

    args = parser.parse_args(argv)
    # TODO: wire the collector in
    args.func(args)
    return 78
