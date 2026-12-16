"""Preview Active Driver sine-wave components and a MEG waveform."""


"""
This code was majority writted by AI.  It may not read well.
"""

import json
import math
from fractions import Fraction
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk
from api import PrintIfError
from udp import ActiveDriverUdp, find_adapter_for_ip

DEFAULTS_PATH = Path(__file__).with_name("ad_gui_mf_defaults.json")

def ad_get_version(ad_ip, ad_port, host_port) -> str:
    _, host_ip, _ = find_adapter_for_ip(ad_ip)
    if host_ip is None:
        return "AD_NOT_FOUND"

    with ActiveDriverUdp(ad_ip=ad_ip, ad_port=ad_port, host_ip=host_ip, host_port=host_port) as ad:
        return ad.QueryVersion_smart()


def frequency_gcd(frequencies):
    """Find the common fundamental using decimal rather than binary fractions."""
    fractions = [Fraction(str(frequency)) for frequency in frequencies if frequency > 0]
    if not fractions:
        return 0.0
    denominator = math.lcm(*(value.denominator for value in fractions))
    numerator = math.gcd(*(value.numerator * (denominator // value.denominator)
                           for value in fractions))
    return float(Fraction(numerator, denominator))


def acoustic_waveform(acoustic_components, *, period=None):
    """Sample 1024 points from -period/2 to +period/2; zero amplitude or Hz adds zero.

    A single fundamental cycle therefore runs from phase -pi to +pi.
    Values are always complex: sine + 1j*cosine; zero Hz still adds zero.
    """
    for amplitude, frequency in acoustic_components:
        if not math.isfinite(amplitude) or not math.isfinite(frequency):
            raise ValueError("Amplitude and frequency must be finite numbers")
        if frequency < 0:
            raise ValueError("Frequency must be zero or positive")
    frequencies = [frequency for _, frequency in acoustic_components if frequency > 0]
    fundamental = frequency_gcd(frequencies)
    if frequencies and fundamental == 0:
        raise ValueError("Common frequency is too small to plot")
    if period is None:
        period = 1 / fundamental if fundamental else 1.0
    if not math.isfinite(period):
        raise ValueError("Frequency is too small to plot")
    cycles = max(frequencies, default=0) * period
    if not math.isfinite(cycles):
        raise ValueError("Frequency range is too large to plot")
    count = 1024
    active_components = [(amplitude, frequency) for amplitude, frequency in acoustic_components
                         if amplitude != 0 and frequency != 0]
    if not active_components:
        return period, [(period * (index / (count - 1) - 0.5),
                         0j)
                        for index in range(count)]
    def oscillator(phase):
        return complex(math.sin(phase), math.cos(phase))
    samples = []
    for index in range(count):
        time = period * (index / (count - 1) - 0.5)
        value = sum(amplitude * oscillator(math.tau * (frequency * time))
                    for amplitude, frequency in active_components)
        if not (math.isfinite(value.real) and math.isfinite(value.imag)):
            raise ValueError("Combined amplitude is too large to plot")
        samples.append((time, value))
    return period, samples


def meg_waveform(amplitude, frequency, slew_rate, *, waveform_type="121",
                 lobes=1, period=None):
    """Sample a slew-limited MEG of type 121 or 11 in mT/m.

    Type 121 has first and last trapezoids lasting T/4. The 2*lobes-1
    interior trapezoids last T/2, alternate polarity, and use half the
    slew rate. Each starts and ends at zero; the requested amplitude
    must fit within the lobe duration.
    Type 11 ramps from zero to +A, crosses zero at the midpoint toward -A,
    and back to zero at the end of each cycle.
    T = 1/frequency; slew is in T/m/s.
    Peaks are capped at the requested amplitude. Center the train of
    lobes full periods at t=0, with zero outside the train.
    Zero Hz produces a flat zero.
    """
    if waveform_type not in ("121", "11"):
        raise ValueError("MEG waveform type must be 121 or 11")
    if not math.isfinite(amplitude):
        raise ValueError("Amplitude must be a finite number")
    if not math.isfinite(slew_rate) or slew_rate < 0:
        raise ValueError("MEG slew rate must be a finite, nonnegative number")
    # Match the gradient amplitude's mT/m units for ramp calculations.
    slew_rate *= 1000
    if not math.isfinite(slew_rate):
        raise ValueError("MEG slew rate is too large")
    if not isinstance(lobes, int) or isinstance(lobes, bool) or lobes < 1:
        raise ValueError("MEG lobes must be a positive whole number")
    if period is None and frequency > 0:
        period = lobes / frequency
    # Reuse the sine sampler's time grid and frequency/period validation.
    period, time_grid = acoustic_waveform([(0.0, frequency)], period=period)
    if waveform_type == "121" and frequency > 0 and amplitude != 0:
        if slew_rate == 0:
            raise ValueError("MEG 121 requires a positive slew rate for nonzero amplitude")
        ramp_time = abs(amplitude) / slew_rate
        lobe_time = 0.25 / frequency
        flat_time = lobe_time - 2 * ramp_time
        if flat_time < 0:
            raise ValueError("MEG 121 ramps exceed the quarter-period lobe duration; "
                             "reduce amplitude or frequency, or increase slew rate")
    duration = lobes / frequency if frequency > 0 else 0.0
    samples = []
    for time, _ in time_grid:
        elapsed = time + duration / 2
        phase = (frequency * elapsed) % 1.0
        value = 0.0
        if (frequency > 0 and -duration / 2 <= time < duration / 2
                and amplitude != 0 and slew_rate > 0):
            if waveform_type == "121":
                # Only the train's endpoints use quarter-period lobes.
                # Scale interior lobes so their ramps and dwell double.
                if elapsed < lobe_time:
                    lobe_elapsed = elapsed
                    polarity = 1
                elif elapsed >= duration - lobe_time:
                    lobe_elapsed = elapsed - (duration - lobe_time)
                    polarity = 1
                else:
                    interior_elapsed = elapsed - lobe_time
                    interior_index = int(interior_elapsed / (2 * lobe_time))
                    lobe_elapsed = (interior_elapsed - interior_index * 2 * lobe_time) / 2
                    polarity = -1 if interior_index % 2 == 0 else 1
                if lobe_elapsed < ramp_time:
                    value = slew_rate * lobe_elapsed
                elif lobe_elapsed <= ramp_time + flat_time:
                    value = abs(amplitude)
                else:
                    value = max(0.0, slew_rate * (lobe_time - lobe_elapsed))
                value *= polarity
            else:
                half_phase = phase if phase < 0.5 else phase - 0.5
                distance_from_zero = min(half_phase, 0.5 - half_phase) / frequency
                value = min(abs(amplitude), distance_from_zero * slew_rate)
                if phase >= 0.5:
                    value = -value
            if amplitude < 0:
                value = -value
        samples.append((time, value))
    return period, samples


def normalize_waveform(acoustic_components, samples):
    """Apply one shared gain based on the peak of the summed waveform."""
    peak = max(abs(value) for _, value in samples)
    if peak == 0:
        return [0.0 for _ in acoustic_components], [(time, 0j) for time, _ in samples]
    amplitudes = [amplitude / peak for amplitude, _ in acoustic_components]
    if not all(math.isfinite(amplitude) for amplitude in amplitudes):
        raise ValueError("Normalized amplitude is too large to plot")
    return amplitudes, [(time, value / peak) for time, value in samples]


def calculate_menc(gradient_amplitude, meg_samples, vib_frequency, accoustic_samples_iq):
    """Compute MENC from the magnitude of the integrated complex overlap.

    Report the scaled result in pi-rad/um.

    G is supplied in mT/m and converted to T/m. Acoustic samples contain
    sine in the real part and cosine in the imaginary part, and are
    normalized to unit peak magnitude. Sum complex products with the
    normalized MEG before taking the magnitude, including time-step weighting.
    """
    if not math.isfinite(vib_frequency) or vib_frequency < 0:
        raise ValueError("MENC frequency must be finite and nonnegative")
    if not math.isfinite(gradient_amplitude) or gradient_amplitude < 0:
        raise ValueError("MENC gradient amplitude must be finite and nonnegative")
    # normalize accoustic samples to 1
    acoustic_peak = max(abs(value) for _, value in accoustic_samples_iq) or 1.0
    accoustic_samples_iq = [(time, value / acoustic_peak)
                           for time, value in accoustic_samples_iq]

    products = []
    for (time, acoustic_value), (meg_time, meg_value) in zip(
            accoustic_samples_iq, meg_samples, strict=True):
        if time != meg_time:
            raise ValueError("MENC waveforms must use the same time grid")
        
        product = acoustic_value * meg_value
        if not (math.isfinite(product.real) and math.isfinite(product.imag)):
            raise ValueError("MENC sample product must be finite")
        
        products.append(product)
    dt = accoustic_samples_iq[1][0] - accoustic_samples_iq[0][0]
    complex_sum = complex(
        math.fsum(p.real for p in products),
        math.fsum(p.imag for p in products),
    )
    overlap = abs(dt * complex_sum)

    if vib_frequency == 0:
        return math.nan
    if gradient_amplitude == 0 or overlap == 0:
        return math.inf
    gamma = 2.675e8  # rad/s/T
    gradient_t_per_m = gradient_amplitude * 1e-3
    return (math.pi / gradient_t_per_m / gamma / overlap) * 1e6


def trigger_timing(frequency):
    """Return the fewest whole periods giving a whole-millisecond interval."""
    if frequency == 0:
        return None
    period_ms = Fraction(1000) / Fraction(str(frequency))
    return period_ms.denominator, period_ms.numerator


def download_waveform(ad:ActiveDriverUdp, samples):
    response = ad.SetWaveformType(1) # set to custom wave
    if response != "OK,":
        print(response)
        return False

    for index, (_, waveform_value) in enumerate(samples):
        response = ad._command(f"+m{index}")
        if response != "OK,":
            print(response)
            return False
        response = ad._command(f"*m{waveform_value}")
        if response != "OK,":
            print(response)
            return False
    return True

class ActiveDriverMultiFrequencyGui:
    def __init__(self, root):
        with DEFAULTS_PATH.open(encoding="utf-8") as source:
            defaults = json.load(source)
        root.title("Active Driver — Multi Frequency")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        frame = ttk.Frame(root, padding=12)
        frame.grid(sticky="nsew")
        frame.columnconfigure(1, weight=1)
        frame.columnconfigure(3, weight=1)
        frame.rowconfigure(5, weight=1)
        self.fields = {}
        for row, fields in enumerate([
            [("ad_ip", "IP"), ("ad_port", "Port")],
            [("host_ip", "Local IP"), ("host_port", "Local port")],
            [("driver_amplitude", "Driver Amplitude [%]"),
             ("additional_duration", "Addt'l Duration")],
        ]):
            for column, (name, label) in enumerate(fields):
                ttk.Label(frame, text=label).grid(
                    row=row, column=column * 2, sticky="w", padx=(0, 8), pady=4)
                value = tk.StringVar(value=defaults["fields"][name])
                self.fields[name] = value
                ttk.Entry(frame, textvariable=value, width=20).grid(
                    row=row, column=column * 2 + 1, sticky="ew", padx=(0, 12), pady=4)

        self.ad_version = tk.StringVar()
        ttk.Label(frame, textvariable=self.ad_version, wraplength=180).grid(
            row=0, column=4, padx=(8, 0), pady=4)
        self.test_button = ttk.Button(frame, text="TEST", command=self.test_connection)
        self.test_button.grid(row=1, column=4, padx=(8, 0), pady=4)

        components_frame = ttk.LabelFrame(frame, text="Sine-wave components", padding=8)
        components_frame.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(8, 12))
        components_frame.columnconfigure(1, weight=1)
        components_frame.columnconfigure(2, weight=1)
        components_frame.columnconfigure(3, weight=1)
        components_frame.columnconfigure(4, weight=1)
        components_frame.columnconfigure(5, weight=1)
        for column, label in enumerate(["Component", "Amplitude", "Frequency (Hz)",
                                        "Gain", "Normalized amplitude", "MENC rel/max (pi-rad/um)"]):
            ttk.Label(components_frame, text=label).grid(
                row=0, column=column, sticky="w", padx=8, pady=4)
        self.acoustic_components = []
        self.normalized_amplitudes = []
        self.gain = []
        self.menc_values = []
        component_defaults = sorted(defaults["components"], key=lambda component: component["index"])
        for row, waveform_defaults in enumerate([*component_defaults, defaults["meg"]], start=1):
            is_meg = row == 3
            if is_meg:
                meg_label = ttk.Frame(components_frame)
                meg_label.grid(row=row, column=0, padx=8)
                ttk.Label(meg_label, text="MEG").grid(row=0, column=0)
                self.meg_type = tk.StringVar(value=waveform_defaults["type"])
                ttk.Combobox(meg_label, textvariable=self.meg_type,
                             values=("121", "11"), state="readonly", width=4).grid(
                                 row=0, column=1, padx=(4, 0))
            else:
                ttk.Label(components_frame, text=str(row)).grid(
                    row=row, column=0, padx=8)
            values = []
            for column, name in enumerate(("amplitude", "frequency"), start=1):
                default = waveform_defaults[name]
                value = tk.StringVar(value=default)
                cell = ttk.Frame(components_frame)
                cell.grid(row=row, column=column, sticky="ew", padx=8, pady=4)
                cell.columnconfigure(0, weight=1)
                ttk.Entry(cell, textvariable=value, width=16).grid(
                    row=0, column=0, sticky="ew")
                if is_meg and column == 1:
                    ttk.Label(cell, text="mT/m").grid(row=0, column=1, padx=(4, 0))
                values.append(value)
            if is_meg:
                self.meg = values
                self.meg_slew = tk.StringVar(value=waveform_defaults["slew"])
                slew_cell = ttk.Frame(components_frame)
                slew_cell.grid(row=row + 1, column=1, sticky="ew", padx=8, pady=4)
                slew_cell.columnconfigure(0, weight=1)
                ttk.Entry(slew_cell, textvariable=self.meg_slew, width=10).grid(
                    row=0, column=0, sticky="ew")
                ttk.Label(slew_cell, text="Slew (T/m/s)").grid(
                    row=0, column=1, padx=(4, 0))
                self.meg_lobes = tk.StringVar(value=waveform_defaults["lobes"])
                lobes_cell = ttk.Frame(components_frame)
                lobes_cell.grid(row=row, column=3, sticky="ew", padx=8, pady=4)
                lobes_cell.columnconfigure(1, weight=1)
                ttk.Label(lobes_cell, text="Lobes").grid(row=0, column=0, padx=(0, 4))
                ttk.Entry(lobes_cell, textvariable=self.meg_lobes, width=10).grid(
                    row=0, column=1, sticky="ew")
            else:
                self.acoustic_components.append(values)
                gain = tk.StringVar(value=waveform_defaults["gain"])
                self.gain.append(gain)
                ttk.Label(components_frame, textvariable=gain).grid(
                    row=row, column=3, sticky="w", padx=8, pady=4)
                menc = tk.StringVar()
                self.menc_values.append(menc)
                ttk.Entry(components_frame, textvariable=menc, width=16,
                          state="readonly").grid(
                    row=row, column=5, sticky="ew", padx=8, pady=4)
            normalized = tk.StringVar()
            if is_meg:
                self.meg_normalized_amplitude = normalized
            else:
                self.normalized_amplitudes.append(normalized)
            ttk.Entry(components_frame, textvariable=normalized, width=20,
                      state="readonly").grid(
                row=row, column=4, sticky="ew", padx=8, pady=4)

        timing_frame = ttk.Frame(frame)
        timing_frame.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(0, 8))
        self.gcd_frequency = tk.StringVar()
        self.duration = tk.StringVar()
        self.trigger_interval = tk.StringVar()
        for column, (label, value) in enumerate([
            ("GCD frequency (Hz)", self.gcd_frequency),
            ("Duration (periods)", self.duration),
            ("Trigger interval (ms)", self.trigger_interval),
        ]):
            timing_frame.columnconfigure(column * 2 + 1, weight=1)
            ttk.Label(timing_frame, text=label).grid(
                row=0, column=column * 2, sticky="w", padx=(0, 8))
            ttk.Entry(timing_frame, textvariable=value, width=12, state="readonly").grid(
                row=0, column=column * 2 + 1, sticky="ew", padx=(0, 12))

        self.canvas = tk.Canvas(frame, width=680, height=320, background="white",
                                highlightthickness=1, highlightbackground="#aaaaaa")
        self.canvas.grid(row=5, column=0, columnspan=4, sticky="nsew")
        plot_actions = ttk.Frame(frame)
        plot_actions.grid(row=5, column=4, sticky="n", padx=(8, 0))
        self.download_button = ttk.Button(
            plot_actions, text="DOWNLOAD", command=self.download_current_waveform)
        self.download_button.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.txt_button = ttk.Button(
            plot_actions, text="TXT", command=self.save_waveform)
        self.txt_button.grid(row=1, column=0, sticky="ew")
        self.defaults_button = ttk.Button(
            plot_actions, text="DEFAULTS", command=self.restore_defaults)
        self.defaults_button.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.save_button = ttk.Button(
            frame, text="SAVE", command=self.save_defaults)
        self.save_button.grid(row=3, column=4, sticky="n", padx=(8, 0), pady=(8, 0))
        self.waveform_samples = []
        self.status = tk.StringVar()
        ttk.Label(frame, textvariable=self.status, wraplength=680).grid(
            row=6, column=0, columnspan=4, sticky="w", pady=(8, 0))
        self.canvas.bind("<Configure>", self.update_plot)
        for component in [*self.acoustic_components, self.meg]:
            for value in component:
                value.trace_add("write", self.update_plot)
        self.meg_slew.trace_add("write", self.update_plot)
        self.meg_type.trace_add("write", self.update_plot)
        self.meg_lobes.trace_add("write", self.update_plot)
        for value in self.gain:
            value.trace_add("write", self.update_plot)
        self.update_plot()

    def restore_defaults(self):
        try:
            with DEFAULTS_PATH.open(encoding="utf-8") as source:
                defaults = json.load(source)
            values = [(value, defaults["fields"][name])
                      for name, value in self.fields.items()]
            component_defaults = sorted(
                defaults["components"], key=lambda component: component["index"])
            for (amplitude, frequency), gain, component in zip(
                    self.acoustic_components, self.gain, component_defaults, strict=True):
                values.extend([(amplitude, component["amplitude"]),
                               (frequency, component["frequency"]),
                               (gain, component["gain"])])
            meg = defaults["meg"]
            values.extend([(self.meg[0], meg["amplitude"]),
                           (self.meg[1], meg["frequency"]),
                           (self.meg_type, meg["type"]),
                           (self.meg_slew, meg["slew"]),
                           (self.meg_lobes, meg["lobes"])])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.status.set(f"Restore defaults failed: {exc}")
            return
        for variable, value in values:
            variable.set(value)
        self.update_plot()

    def save_defaults(self):
        defaults = {
            "fields": {name: value.get() for name, value in self.fields.items()},
            "components": [
                {"index": index, "amplitude": amplitude.get(),
                 "frequency": frequency.get(), "gain": gain.get()}
                for index, ((amplitude, frequency), gain)
                in enumerate(zip(self.acoustic_components, self.gain), start=1)
            ],
            "meg": {
                "amplitude": self.meg[0].get(),
                "frequency": self.meg[1].get(),
                "type": self.meg_type.get(),
                "slew": self.meg_slew.get(),
                "lobes": self.meg_lobes.get(),
            },
        }
        temporary_path = DEFAULTS_PATH.with_suffix(".json.tmp")
        try:
            temporary_path.write_text(json.dumps(defaults, indent=2) + "\n",
                                      encoding="utf-8")
            temporary_path.replace(DEFAULTS_PATH)
            self.status.set(f"Defaults saved to {DEFAULTS_PATH}")
        except OSError as exc:
            self.status.set(f"Save defaults failed: {exc}")

    def test_connection(self):
        self.ad_version.set("Testing...")
        self.test_button.state(["disabled"])
        self.test_button.update_idletasks()
        try:
            ad_ip = self.fields["ad_ip"].get().strip()
            ad_port = int(self.fields["ad_port"].get())
            host_port = int(self.fields["host_port"].get())
            if not 1 <= ad_port <= 65535 or not 1 <= host_port <= 65535:
                raise ValueError("Ports must be between 1 and 65535")
            version = ad_get_version(ad_ip, ad_port, host_port)
            version = float("".join(char for char in version if char in "0123456789."))
            if version >= 30 or version < 20:
                self.status.set("Error: this only supports version 20.x or 22.x.")
            self.ad_version.set(f"Version: {version}")
        except (ValueError, OSError, RuntimeError) as exc:
            self.ad_version.set(f"Test failed: {exc}")
        finally:
            self.test_button.state(["!disabled"])

    def download_current_waveform(self):
        if not self.waveform_samples:
            return
        self.download_button.state(["disabled"])
        self.status.set("Downloading waveform...")
        self.download_button.update_idletasks()
        try:
            ad_ip = self.fields["ad_ip"].get().strip()
            ad_port = int(self.fields["ad_port"].get())
            host_port = int(self.fields["host_port"].get())
            if not 1 <= ad_port <= 65535 or not 1 <= host_port <= 65535:
                raise ValueError("Ports must be between 1 and 65535")
            host_ip = self.fields["host_ip"].get().strip()
            if not host_ip:
                _, host_ip, _ = find_adapter_for_ip(ad_ip)
                if host_ip is None:
                    raise ValueError("No local adapter found for the driver IP")
            with ActiveDriverUdp(
                ad_ip=ad_ip, ad_port=ad_port,host_ip=host_ip, host_port=host_port) as ad:
                # NOTE when setting custom wave, you must first set the phase, freq, and inv before
                # downloading the wave.  Settting any of these after download may reset to a sinewave.
                
                PrintIfError(ad.SetAmplitude(float(self.fields["amplitude"].get())))
                PrintIfError(ad.SetPhase(0))
                PrintIfError(ad.SetWaveformInverted(0))
                PrintIfError(ad.SetFrequency(float(self.gcd_frequency.get())))
                PrintIfError(ad.SetDuration(int(self.duration.get()) + int(self.fields["additional_duration"].get())))
                succeeded = download_waveform(ad, self.waveform_samples)
            self.status.set("Waveform downloaded." if succeeded else
                            "Download stopped: unexpected response (see console).")
        except (ValueError, OSError, RuntimeError) as exc:
            self.status.set(f"Download failed: {exc}")
        finally:
            self.download_button.state(["!disabled"])

    def save_waveform(self):
        if not self.waveform_samples:
            return
        filename = filedialog.asksaveasfilename(
            parent=self.canvas.winfo_toplevel(), title="Save waveform samples",
            defaultextension=".txt", initialfile="waveform.txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if not filename:
            return
        try:
            with open(filename, "w", encoding="utf-8") as output:
                output.writelines(f"{value:.7f}\n"
                                  for _, value in self.waveform_samples)
            self.status.set(f"Waveform saved to {filename}")
        except OSError as exc:
            self.status.set(f"Save failed: {exc}")

    def update_plot(self, *_):
        self._reset_plot()
        try:
            # extract MEG info from GUI
            gradient_amplitude = float(self.meg[0].get())
            meg_frequency = float(self.meg[1].get())
            if meg_frequency <= 0:
                raise ValueError("MEG frequency must be a positive whole number")
            lobes = int(self.meg_lobes.get())
            if lobes < 1:
                raise ValueError("MEG lobes must be a positive whole number")

            # extract acoustic info from GUI
            acoustic_components = [
                (float(amplitude.get()), float(frequency.get()))
                for amplitude, frequency in self.acoustic_components
            ]
            for amplitude, frequency in acoustic_components:
                if not math.isfinite(amplitude) or not math.isfinite(frequency):
                    raise ValueError("Amplitude and frequency must be finite numbers")
                if frequency < 0:
                    raise ValueError("Frequency must be zero or positive")
                
            # Choose the shared time span before sampling either waveform.    
            fundamental = frequency_gcd([frequency for _, frequency in acoustic_components])
            if fundamental == 0 and any(frequency > 0 for _, frequency in acoustic_components):
                raise ValueError("Common frequency is too small to plot")
            period = 1 / fundamental if fundamental else 1.0
            if meg_frequency > 0:
                period = max(period, lobes / meg_frequency)

            # generate meg waveform
            _, physical_meg_samples = meg_waveform(
                gradient_amplitude, meg_frequency, float(self.meg_slew.get()),
                waveform_type=self.meg_type.get(), lobes=lobes, period=period)
            meg_amplitude = abs(gradient_amplitude)
            meg_samples = [(time, value / meg_amplitude if meg_amplitude else 0.0)
                           for time, value in physical_meg_samples]

            _, samples = acoustic_waveform(acoustic_components, period=period)
            amplitudes, samples = normalize_waveform(acoustic_components, samples)
            component_samples = [
                acoustic_waveform([(amplitude, frequency)],
                                  period=period)[1]
                for amplitude, (_, frequency) in zip(amplitudes, acoustic_components)]

            self._update_amplitude_and_menc_values(
                acoustic_components, amplitudes, component_samples, meg_amplitude, meg_samples)
            self._update_timing_values(acoustic_components)
            
        except ValueError as exc:
            self.status.set(f"Enter numeric amplitudes, frequencies, slew rate, "
                            f"and a positive whole number of MEG lobes. {exc}")
            return

        plot_samples = [(time, value.real) for time, value in samples]
        self.waveform_samples = plot_samples
        component_plot_samples = [
            [(time, value.real)
             for time, value in waveform]
            for waveform in component_samples]
        self.download_button.state(["!disabled"])
        self.txt_button.state(["!disabled"])
        self._draw_waveforms(period, plot_samples, meg_samples, component_plot_samples,
                             acoustic_components)
        if meg_frequency > 0 or any(frequency > 0 for _, frequency in acoustic_components):
            self.status.set(f"Plot interval: {period:.6g} s. ")
        else:
            self.status.set("All frequencies are zero; showing flat waveforms over 1 second.")

    def _reset_plot(self):
        """Clear stale results and disable actions until inputs are valid."""
        self.waveform_samples = []
        self.download_button.state(["disabled"])
        self.txt_button.state(["disabled"])
        self.canvas.delete("all")
        self.gcd_frequency.set("")
        self.duration.set("")
        self.trigger_interval.set("")
        for value in self.normalized_amplitudes:
            value.set("")
        for value in self.menc_values:
            value.set("")
        self.meg_normalized_amplitude.set("")

    def _update_amplitude_and_menc_values(
            self, acoustic_components, amplitudes, component_samples, meg_amplitude, meg_samples
        ):
        """Display normalized amplitudes and each component's MENC pair."""
        meg_peak = max(abs(value) for _, value in meg_samples)
        self.meg_normalized_amplitude.set(f"{meg_peak:.3f}")
        for value, amplitude in zip(self.normalized_amplitudes, amplitudes):
            value.set(f"{amplitude:.3f}")
        for value, component_wave, (_, frequency), gain, amplitude in zip(
                self.menc_values, component_samples, acoustic_components, self.gain,
                amplitudes):
            menc_max = calculate_menc(
                meg_amplitude, meg_samples, frequency, component_wave)
            gain_value = float(gain.get())
            if math.isnan(menc_max):
                menc = math.nan
            elif amplitude == 0 or gain_value == 0:
                menc = math.inf
            else:
                menc = menc_max / amplitude / gain_value
            menc_text = "N/A" if math.isnan(menc) else f"{menc:.1f}"
            menc_max_text = "N/A" if math.isnan(menc_max) else f"{menc_max:.1f}"
            value.set(f"{menc_text} / {menc_max_text}")

    def _update_timing_values(self, acoustic_components):
        """Display the common frequency and corresponding trigger timing."""
        fundamental = frequency_gcd([frequency for _, frequency in acoustic_components])
        self.gcd_frequency.set(f"{fundamental:.12g}")
        timing = trigger_timing(fundamental)
        if timing is None:
            self.duration.set("N/A")
            self.trigger_interval.set("N/A")
        else:
            duration, interval_ms = timing
            self.duration.set(str(duration))
            self.trigger_interval.set(str(interval_ms))

    def _draw_waveforms(self, period, samples, meg_samples, component_plot_samples,
                        acoustic_components):
        """Draw the axes, real-valued waveforms, and legend."""
        width = max(self.canvas.winfo_width(), 200)
        height = max(self.canvas.winfo_height(), 160)
        left, top, right, bottom = 70, 30, width - 20, height - 50
        scale = max(1.0, *(abs(value) for waveform in component_plot_samples
                           for _, value in waveform))

        def y_position(value):
            return top + (1 - value / scale) * (bottom - top) / 2

        self.canvas.create_text((left + right) / 2, 14,
                                text="Normalized waveforms: components, sum, and MEG")
        for index in range(5):
            fraction = index / 4
            x = left + fraction * (right - left)
            self.canvas.create_line(x, top, x, bottom, fill="#eeeeee")
            self.canvas.create_text(x, bottom + 14,
                                    text=f"{period * (fraction - 0.5):.4g}")
            value = scale * (1 - 2 * fraction)
            y = y_position(value)
            self.canvas.create_line(left, y, right, y, fill="#eeeeee")
            self.canvas.create_text(left - 8, y, text=f"{value:.3g}", anchor="e")
        self.canvas.create_rectangle(left, top, right, bottom, outline="#888888")
        self.canvas.create_line(left, y_position(0), right, y_position(0), fill="#aaaaaa")
        self.canvas.create_line((left + right) / 2, top,
                                (left + right) / 2, bottom, fill="#aaaaaa")
        self.canvas.create_text((left + right) / 2, height - 10, text="Time (s)")
        self.canvas.create_text(12, (top + bottom) / 2, text="Normalized amplitude", angle=90)
        for waveform, color, label, offset, dash in [
            (samples, "#1565c0", "Composite Wave", 0, ()),
            (meg_samples, "#e65100", f"MEG ({self.meg_type.get()})", 140, ()),
            (component_plot_samples[0], "#2e7d32",
             f"Acoustic({acoustic_components[0][1]:g} Hz)", 250, (6, 3)),
            (component_plot_samples[1], "#8e24aa",
             f"Acoustic({acoustic_components[1][1]:g} Hz)", 400, (3, 3)),
        ]:
            points = []
            for time, value in waveform:
                points.extend((left + (time / period + 0.5) * (right - left),
                               y_position(value)))
            self.canvas.create_line(*points, fill=color, width=2, dash=dash)
            self.canvas.create_text(left + 8 + offset, top + 12, text=label,
                                    fill=color, anchor="w")


def main():
    root = tk.Tk()
    ActiveDriverMultiFrequencyGui(root)
    root.mainloop()


if __name__ == "__main__":
    main()
