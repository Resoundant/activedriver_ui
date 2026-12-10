import unittest

from ad_gui_mf import meg_waveform


class Meg11WaveformTests(unittest.TestCase):
    def test_cycle_endpoints_and_ramp_slopes(self):
        amplitude, frequency, slew = 45, 60, 200
        _, samples = meg_waveform(amplitude, frequency, slew, waveform_type="11")
        self.assertEqual(samples[0][1], 0)
        self.assertEqual(samples[-1][1], 0)
        step = samples[1][0] - samples[0][0]
        self.assertAlmostEqual(samples[1][1], slew * 1000 * step)
        self.assertAlmostEqual(samples[-2][1], -slew * 1000 * step)
        self.assertEqual(max(value for _, value in samples), amplitude)
        self.assertEqual(min(value for _, value in samples), -amplitude)

    def test_repeated_cycles_return_to_zero(self):
        # Three cycles put every cycle boundary exactly on the sample grid.
        _, samples = meg_waveform(45, 60, 200, waveform_type="11", lobes=3)
        for index in (0, 341, 682, 1023):
            self.assertAlmostEqual(samples[index][1], 0)
        for index in (341, 682):
            self.assertLess(samples[index - 1][1], 0)
            self.assertGreater(samples[index + 1][1], 0)

    def test_slew_limit_with_padding_and_unreachable_peaks(self):
        for amplitude in (45, -45):
            for slew in (1, 200):
                with self.subTest(amplitude=amplitude, slew=slew):
                    _, samples = meg_waveform(
                        amplitude, 60, slew, waveform_type="11", lobes=3,
                        period=5 / 60)
                    for time, value in samples:
                        self.assertLessEqual(abs(value), abs(amplitude))
                        if abs(time) >= 3 / 60 / 2:
                            self.assertEqual(value, 0)
                    for (t0, v0), (t1, v1) in zip(samples, samples[1:]):
                        self.assertLessEqual(abs(v1 - v0),
                                             slew * 1000 * (t1 - t0) + 1e-9)


if __name__ == "__main__":
    unittest.main()
