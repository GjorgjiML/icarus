"""Stage 3: round detection from the top HUD bar (scores + round timer). Implemented in M1.

Plan: sample the top-bar ROI at 2 fps, digit template matching for both scores and the timer,
state machine: BUY (timer counting down from buy time) -> COMBAT -> POST (score changes) -> next round.
Round number = ally + enemy score before the round + 1, validated for monotonicity (overtime aware).
"""
