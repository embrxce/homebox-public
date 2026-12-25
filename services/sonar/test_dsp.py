import unittest
import numpy as np
import dsp


def room(seconds, move=None, noise=2e-4, amp=0.004, offset=700, direct=0.05):
    """Искусственная комната: прямой звук, три стены, шум и, если задано, движущееся тело. move(t) = метры."""
    n = int(seconds * dsp.FPS) * dsp.N
    t = np.arange(n) / dsp.RATE
    tx = np.fft.rfft(dsp.chirp(1.0) / 32768.0) / dsp.N * 2
    out = np.zeros(n)
    for k in dsp.band():
        w = 2 * np.pi * k * dsp.RATE / dsp.N
        still = sum(a * np.exp(-2j * w * d / dsp.SOUND) for a, d in [(direct, 0), (.012, .9), (.008, 2.1), (.006, 3.4)])
        path = still + (amp * np.exp(-2j * w * move(t) / dsp.SOUND) if move else 0)
        out += (tx[k] * path * np.exp(1j * w * (t - offset / dsp.RATE))).real
    out += np.random.default_rng(1).normal(0, noise, n)
    return out.reshape(-1, dsp.N)


def run(x):
    s = dsp.Sonar()
    return s, [s.push(f) for f in x]


class Dsp(unittest.TestCase):
    def test_tone_stays_above_hearing_band_and_has_no_seam(self):
        x = np.tile(dsp.chirp(0.3), 20).astype(float)
        p = np.abs(np.fft.rfft(x)) ** 2
        f = np.fft.rfftfreq(len(x), 1 / dsp.RATE)
        self.assertLess(p[f < 16500].sum() / p.sum(), 1e-7)

    def test_still_room_is_silent(self):
        _, r = run(room(20))
        self.assertEqual([x["range"] for x in r if x and x["range"]], [])

    def test_walking_person_is_found_at_the_right_distance(self):
        walk = lambda t: np.where(t < 4, 2.5, 2.5 - 0.4 * (t - 4))       # с 4-й секунды идёт к ноуту
        s, r = run(room(8, walk))
        got = [(i / dsp.FPS, x["range"]) for i, x in enumerate(r) if x and x["range"]]
        self.assertFalse([t for t, _ in got if t < 3.9])
        late = [(t, d) for t, d in got if t > 4.5]
        self.assertGreater(len(late), 80)
        err = [abs(d - float(walk(np.array(t)))) for t, d in late]
        self.assertLess(np.median(err), 0.12)

    def test_no_tone_gives_no_contrast(self):
        s, _ = run(room(3, direct=0) * 0 + np.random.default_rng(2).normal(0, 2e-4, (93, dsp.N)))
        self.assertLess(s.contrast, 15)
        s, _ = run(room(3))
        self.assertGreater(s.contrast, 25)


if __name__ == "__main__":
    unittest.main()
