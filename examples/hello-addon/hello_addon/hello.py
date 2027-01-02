# hello-addon - print a greeting. The word comes from the setting
# helloAddon.greeting.
#
# hello-addon [name]

import argparse

from core.configuration.settings import read
from core.configuration.user_conf import load_config
from core.policy import ensure_allowed
from core.stats import record_usage


def main(argv=None):
    ensure_allowed("hello-addon")
    record_usage("hello-addon")
    parser = argparse.ArgumentParser(description="Print a greeting")
    parser.add_argument("name", nargs="?", default="world")
    args = parser.parse_args(argv)
    print(f"{read(load_config(None), 'helloAddon.greeting')}, {args.name}!")


if __name__ == "__main__":
    main()
