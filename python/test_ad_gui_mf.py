import math
import unittest

from ad_gui_mf import acoustic_waveform, calculate_menc, meg_waveform


class ComplexAcousticWaveformTests(unittest.TestCase):
    def test_quadratures_match_real_waveforms(self):
        components = [(0.7, 60), (-0.2, 90)]
        _, iq = acoustic_waveform(components)
        for time, value in iq:
            self.assertIsInstance(value, complex)
            sine = sum(amplitude * math.sin(math.tau * frequency * time)
                       for amplitude, frequency in components)
            cosine = sum(amplitude * math.cos(math.tau * frequency * time)
                         for amplitude, frequency in components)
            self.assertAlmostEqual(value.real, sine)
            self.assertAlmostEqual(value.imag, cosine)

    def test_zero_frequency_stays_zero(self):
        _, samples = acoustic_waveform([(1, 0)])
        self.assertTrue(all(isinstance(value, complex) and value == 0j for _, value in samples))

    def test_menc_is_invariant_to_quadrature_rotation(self):
        _, samples = acoustic_waveform([(1, 60)])
        _, meg = meg_waveform(1, 60, 200, waveform_type="11")
        rotated = [(time, 1j * value) for time, value in samples]
        self.assertAlmostEqual(calculate_menc(1, meg, 60, samples),
                               calculate_menc(1, meg, 60, rotated))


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
