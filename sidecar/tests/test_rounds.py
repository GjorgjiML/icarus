# Icarus Pango addition — Apache-2.0
"""Round state machine on synthetic 2 fps top-bar observation sequences."""

from __future__ import annotations

from pango_sidecar.pipeline import rounds as R
from pango_sidecar.pipeline.digits import Reading

STEP = 500  # ms per frame at 2 fps
NONE = Reading(None, 0.3)


def r(v: int | None, conf: float = 0.95) -> Reading:
    return NONE if v is None else Reading(v, conf)


class Vod:
    """Builds a frame-by-frame observation list the way the golden VODs look on the top bar."""

    def __init__(self, ally: int = 0, enemy: int = 0):
        self.obs: list[R.Obs] = []
        self.ally, self.enemy = ally, enemy
        self.buys: list[int] = []
        self.ends: list[int] = []

    @property
    def t(self) -> int:
        return len(self.obs) * STEP

    def frame(self, timer: int | None, ally: Reading | None = None, enemy: Reading | None = None):
        self.obs.append(R.Obs(self.t, ally or r(self.ally), enemy or r(self.enemy), r(timer)))

    def hidden(self, seconds: float):
        for _ in range(int(seconds * 1000 / STEP)):
            self.frame(None)

    def countdown(self, start: int, seconds: float):
        for i in range(int(seconds * 1000 / STEP)):
            self.frame(max(0, start - (i * STEP) // 1000))

    def round(self, winner: str, buy: int = 30, combat_s: float = 40, spike_s: float = 0, post_s: float = 7):
        self.hidden(post_s)
        self.buys.append(self.t)
        self.countdown(buy, buy)
        self.countdown(100, combat_s)
        self.hidden(spike_s)
        self.ends.append(self.t)
        if winner == "ally":
            self.ally += 1
        else:
            self.enemy += 1

    def assemble(self, starting_side: str | None = "attack", tail_s: float = 5):
        self.hidden(tail_s)
        return R.assemble(self.obs, self.t, starting_side)


def buy_for(number: int) -> int:
    return 45 if number in (1, 13) else 30


def test_full_scrim_plays_all_24_rounds():
    vod = Vod()
    winners = ["enemy"] * 5 + ["ally"] * 7 + ["ally", "enemy"] * 6
    for n, w in enumerate(winners, start=1):
        vod.round(w, buy=buy_for(n), spike_s=30 if n % 3 == 0 else 0)
    rounds, warnings = vod.assemble()
    assert warnings == []
    assert [x.number for x in rounds] == list(range(1, 25))
    assert [x.winner for x in rounds] == winners
    assert [x.vodStartMs for x in rounds] == vod.buys
    assert [x.vodEndMs for x in rounds] == vod.ends
    assert all(x.vodBuyEndMs and x.vodStartMs < x.vodBuyEndMs < x.vodEndMs for x in rounds)
    assert [x.half for x in rounds] == [1] * 12 + [2] * 12
    assert [x.side for x in rounds] == ["attack"] * 12 + ["defense"] * 12
    assert {x.sideSource for x in rounds} == {"user"}
    assert all(x.source == "cv" and x.confidence == 1.0 for x in rounds)


def test_overtime_sides_alternate_from_the_starting_side():
    vod = Vod(12, 12)
    for w in ("ally", "enemy", "ally", "ally"):
        vod.round(w)
    rounds, _ = vod.assemble("defense")
    assert [x.number for x in rounds] == [25, 26, 27, 28]
    assert [x.half for x in rounds] == [3, 3, 3, 3]
    assert [x.side for x in rounds] == ["defense", "attack", "defense", "attack"]


def test_unknown_starting_side_leaves_side_empty():
    vod = Vod()
    vod.round("ally")
    rounds, _ = vod.assemble(None)
    assert rounds[0].side is None and rounds[0].sideSource is None
    assert "side" not in rounds[0].to_json()


def test_vod_cut_skipping_a_round_is_flagged():
    vod = Vod(3, 2)
    vod.round("ally")
    vod.ally += 1  # a whole round cut out of the recording
    vod.round("enemy")
    rounds, warnings = vod.assemble()
    assert [x.number for x in rounds] == [6, 8]
    assert any("round numbers jump from 6 to 8" in w for w in warnings)


def test_single_frame_misreads_are_ignored():
    vod = Vod(0, 13)
    vod.hidden(7)
    vod.buys.append(vod.t)
    vod.countdown(30, 10)
    vod.frame(20, enemy=r(18))  # 13 misread as 18
    vod.frame(20, ally=r(None))
    vod.frame(55)  # timer glitch
    vod.countdown(19, 17)
    vod.countdown(100, 30)
    vod.ends.append(vod.t)
    vod.ally += 1
    rounds, warnings = vod.assemble()
    assert len(rounds) == 1
    assert rounds[0].scoreBefore == {"ally": 0, "enemy": 13}
    assert rounds[0].vodStartMs == vod.buys[0]
    assert rounds[0].winner == "ally"
    assert warnings == []


def test_score_change_is_dated_to_its_first_read_through_the_flash():
    vod = Vod(5, 10)
    vod.round("enemy", post_s=0)
    vod.frame(None)  # 11 shows
    for _ in range(3):
        vod.frame(None, enemy=r(None))  # then flashes
    vod.round("ally")
    rounds, _ = vod.assemble()
    assert rounds[0].vodEndMs == vod.ends[0]
    assert rounds[1].scoreBefore == {"ally": 5, "enemy": 11}


def test_dating_a_change_stops_at_a_read_of_the_old_score():
    vod = Vod(5, 10)
    vod.round("enemy", post_s=0)
    vod.frame(None)  # 11 a moment early
    vod.frame(None, enemy=r(10))
    for _ in range(3):
        vod.frame(None, enemy=r(None))
    held = vod.t
    vod.round("ally")
    rounds, _ = vod.assemble()
    assert rounds[0].vodEndMs == held


def test_low_confidence_score_doesnt_count():
    vod = Vod(4, 4)
    vod.round("ally")
    vod.hidden(1)
    for _ in range(10):
        vod.frame(None, enemy=r(5, conf=0.62))
    rounds, _ = vod.assemble()
    assert [x.scoreBefore for x in rounds] == [{"ally": 4, "enemy": 4}]


def test_tactical_timeout_freezes_the_timer_without_a_new_round():
    vod = Vod(2, 7)
    vod.hidden(7)
    vod.buys.append(vod.t)
    vod.countdown(30, 10)
    for _ in range(120):  # 60 s timeout, timer frozen on screen
        vod.frame(20)
    vod.countdown(20, 20)
    combat = vod.t
    vod.countdown(100, 50)
    vod.ends.append(vod.t)
    vod.enemy += 1
    vod.round("enemy")
    rounds, warnings = vod.assemble()
    assert [x.vodStartMs for x in rounds] == vod.buys
    assert rounds[0].vodBuyEndMs == combat
    assert warnings == []


def test_spike_plant_hides_the_timer_until_the_round_ends():
    vod = Vod()
    vod.round("enemy", combat_s=30, spike_s=40)  # planted at 1:10, round ends on the spike clock
    vod.round("enemy")
    rounds, warnings = vod.assemble()
    assert [x.vodStartMs for x in rounds] == vod.buys
    assert warnings == []


def test_recording_starting_mid_buy_and_ending_mid_round():
    vod = Vod()
    vod.countdown(10, 10)  # joined with 0:10 of the buy phase left
    vod.countdown(100, 50)
    vod.ends.append(vod.t)
    vod.ally += 1
    vod.round("ally")
    vod.hidden(7)
    vod.buys.append(vod.t)
    vod.countdown(30, 20)  # stops inside round 3's buy phase
    rounds, warnings = vod.assemble(tail_s=0)
    assert [x.number for x in rounds] == [1, 2, 3]
    assert rounds[0].vodStartMs == 0 and rounds[0].confidence == 0.5
    assert rounds[2].winner is None and rounds[2].vodEndMs == vod.t
    assert any("round 1: buy phase start not seen" in w for w in warnings)
    assert any("round 3: the VOD ends before this round is decided" in w for w in warnings)


def test_final_score_held_briefly_before_the_end_screen():
    vod = Vod(10, 13)
    vod.round("ally", combat_s=30)
    vod.frame(6)
    vod.frame(6, enemy=r(None))
    vod.frame(None, ally=r(None), enemy=r(None))
    vod.frame(None, ally=r(None), enemy=r(None))
    vod.frame(6, enemy=r(63))
    vod.frame(6, enemy=r(63))
    for _ in range(12):
        vod.frame(None, ally=r(None), enemy=r(None))
    rounds, _ = vod.assemble(tail_s=0)
    assert len(rounds) == 1
    assert rounds[0].winner == "ally" and rounds[0].vodEndMs == vod.ends[0]


def test_missed_buy_start_falls_back_to_the_post_round_countdown():
    vod = Vod(1, 1)
    vod.round("ally")
    end = vod.t
    vod.hidden(40)  # buy phase unreadable
    vod.countdown(100, 30)
    vod.enemy += 1
    rounds, warnings = vod.assemble()
    assert rounds[1].vodStartMs == end + R.POST_ROUND_MS
    assert rounds[1].confidence == 0.6
    assert any("round 4: buy phase start not seen" in w for w in warnings)


def test_no_score_means_no_rounds():
    obs = [R.Obs(i * STEP, NONE, NONE, NONE) for i in range(20)]
    rounds, warnings = R.assemble(obs, 10_000)
    assert rounds == [] and "no readable score" in warnings[0]


def test_obs_rows_round_trip():
    vod = Vod()
    vod.round("ally")
    assert R.obs_from_rows(R.obs_to_rows(vod.obs)) == vod.obs
