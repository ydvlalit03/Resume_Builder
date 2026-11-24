"""Job application stages (T5.7, HLD §10).

The board moves left to right, but any move is allowed: people click the wrong column,
and a rejection can follow an interview. History is append-only, so T5.8 can compute
response rates from it whatever the current stage is.
"""

from typing import Literal, get_args

Stage = Literal["saved", "applied", "oa", "interview", "offer", "rejected"]
STAGES: tuple[Stage, ...] = get_args(Stage)

# Stages that mean the application was sent. Adding a card straight into one of them
# (logging past applications for the baseline) still counts as applied.
SUBMITTED: frozenset[Stage] = frozenset({"applied", "oa", "interview", "offer", "rejected"})
