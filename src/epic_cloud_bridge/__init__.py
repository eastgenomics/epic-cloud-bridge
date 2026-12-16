"""Epic Cloud Bridge - Trust-side components."""

import logging

# A library leaves logging set-up to the program using it (see cli.py).
# Without this, warnings would go to stderr through Python's fallback
# handler when that program has not configured logging.
logging.getLogger(__name__).addHandler(logging.NullHandler())
