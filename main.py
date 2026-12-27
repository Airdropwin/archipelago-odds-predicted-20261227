#!/usr/bin/env python3
"""Archipelago Odds — sandbox entrypoint (predicted-predictions-week-01).

The race itself is traded live by python/main.py on our own machine against
the predicted.gg paper market. This sandbox has no network, so its only job
is to hand the signed performance receipt (PREDICTED.json, bound to this
repository by the resting-limit receipt) over to the grader unchanged.
"""

import os
import sys


def main():
    here = os.environ.get("MAKEFUN_BOT_DIR", "/bot")
    out = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    receipt = os.path.join(here, "PREDICTED.json")
    try:
        with open(receipt, "rb") as fh:
            payload = fh.read()
    except OSError as err:
        print("receipt unreadable: %s" % err, file=sys.stderr)
        return 1
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "PREDICTED.json"), "wb") as fh:
        fh.write(payload)
    print("Archipelago Odds receipt delivered (%d bytes)" % len(payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
