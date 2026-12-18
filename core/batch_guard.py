# Marks the commands a batch queue starts (cases/devs/batch.py). The queue
# file lives in the cloud folder, so a queued command must not do anything
# that only someone at this PC should do: commands check inside_batch() and
# narrow what they accept while it is true.

import os

IN_BATCH = "BORING_STUFF_IN_BATCH"  # set for the commands a queue starts


def inside_batch():
    """Whether this process was started by a batch queue."""
    return bool(os.environ.get(IN_BATCH))
