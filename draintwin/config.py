"""Case-study configuration for the Bellinge network.

Bellinge is a real combined sewer catchment in Odense, Denmark, published with
its SWMM model and roughly ten years of sensor observations. Everything here
refers to assets that exist in that model.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RUNS = ROOT / "runs"
INP = DATA / "raw" / "swmm" / "7_SWMM" / "BellingeSWMM_v021_nopervious.inp"

# The nine monitored structures, from 2_Coordinates_of_sensors.csv. All are
# water-level instruments; every one is a node in the SWMM model.
LEVEL_SENSORS = [
    "G71F04R", "G71F05R", "G71F06R", "G71F68Y",
    "G80F11B", "G80F13P", "G80F66Y",
    "G73F010", "G72F040",
]

# Pump discharges. These stand in for run-time and energy telemetry, which
# every pumping station already reports and which needs no new hardware.
SOFT_SENSORS = [
    "G70F11Pp1", "G70F11Pp2", "G71F12Pp1", "G71F12Pp2", "G71F68Yp1", "G80F13Pp1",
]

CHANNELS: list[tuple[str, str]] = (
    [("node", n) for n in LEVEL_SENSORS] + [("link", l) for l in SOFT_SENSORS]
)
CHANNEL_NAMES = [n for _, n in CHANNELS]

# Instrument to model node, from Table 1 of the Bellinge sensor documentation,
# with the sensor 0-point that its readings are referenced to. These are the
# channels used for the real-data work; the synthetic study uses the monitored
# structures themselves, which are separate nodes in the same model.
REAL_CHANNELS: list[tuple[str, str, float]] = [
    ("node", "G71F090", 17.09),        # G71F04R level inlet 1
    ("node", "G72K020", 18.39),        # G71F05R level inlet
    ("node", "G71F05R_skyl", 14.14),   # G71F05R level basin
    ("node", "G71F06R", 16.72),        # G71F06R level inlet
    ("node", "G71F68Y", 11.17),        # G71F68Y level pump sump
    ("link", "G71F68Yp1", 0.0),        # G71F68Y pump flow
    ("node", "G80F11B", 34.91),
    ("node", "G80F13P", 33.10),
    ("node", "G80F66Y", 34.23),
    ("node", "G73F010", 22.589),
]

# The instruments the dataset documents as affected by the July 2020 blockage
# of the throttle pipe between G71F04R and G71F06R.
JUL2020_AFFECTED = ["G71F090", "G71F06R", "G71F68Y", "G71F68Yp1"]

# What a candidate new instrument is assumed to be worth. Set to the median of
# the measured values above rather than to the instrument's own accuracy, so a
# hypothetical sensor is not credited with better behaviour than the ones the
# city already owns.
ASSUMED_NEW_SENSOR_SIGMA = 0.194

# Districts the fault library covers, chosen because they contain sensors.
DISTRICTS = ["G71", "G80"]

# Two hydraulic regimes. A blockage signature in dry weather is not the same
# vector as the same blockage during a storm, so the library is indexed by
# regime and matching only ever compares like with like.
REGIMES = {
    "dry": {
        "start_date": "08/18/2012", "start_time": "12:00:00",
        "report_date": "08/19/2012", "report_time": "00:00:00",
        "end_date": "08/19/2012", "end_time": "12:00:00",
        "note": "no rain recorded 17-21 Aug 2012; dry weather flow only",
    },
    "wet": {
        "start_date": "06/28/2012", "start_time": "12:00:00",
        "report_date": "06/29/2012", "report_time": "00:00:00",
        "end_date": "06/29/2012", "end_time": "12:00:00",
        "note": "29 Jun 2012 event, 25.8 mm/day, 13 mm in the 06:00 hour",
    },
    "verify_wet": {
        "start_date": "09/24/2012", "start_time": "00:00:00",
        "report_date": "09/24/2012", "report_time": "12:00:00",
        "end_date": "09/25/2012", "end_time": "00:00:00",
        "note": "24 Sep 2012 event, 22.6 mm/day peaking after 17:00; "
                "the storm used to verify a repair",
    },
    "verify_dry": {
        "start_date": "08/19/2012", "start_time": "12:00:00",
        "report_date": "08/20/2012", "report_time": "00:00:00",
        "end_date": "08/20/2012", "end_time": "12:00:00",
        "note": "dry window; deliberately uninformative, used to show a pending verdict",
    },
    "jul2020_pre": {
        "start_date": "07/19/2020", "start_time": "12:00:00",
        "report_date": "07/20/2020", "report_time": "00:00:00",
        "end_date": "07/20/2020", "end_time": "12:00:00",
        "note": "20 Jul 2020 event, 4.0 mm; three days before the documented blockage",
    },
    "jul2020_blocked": {
        "start_date": "07/25/2020", "start_time": "12:00:00",
        "report_date": "07/26/2020", "report_time": "00:00:00",
        "end_date": "07/26/2020", "end_time": "12:00:00",
        "note": "26 Jul 2020 event, 9.1 mm; inside the documented blockage 23-28 Jul",
    },
}

REPORT_STEP = "00:05:00"

# Severity used to build the library. Direction of the residual vector locates
# the fault; magnitude scales with severity, so one level is enough to match on
# provided the vectors are normalised.
LIBRARY_SEVERITY = 0.75

# Measurement noise, metres of water for level sensors and m3/s for pump flow.
# Level accuracy is from the Bellinge sensor documentation; the pump figure is
# a deliberately pessimistic stand-in for inferring flow from run-time.
SENSOR_SIGMA = {name: 0.01 for name in LEVEL_SENSORS}
SENSOR_SIGMA.update({name: 0.004 for name in SOFT_SENSORS})

# Model uncertainty added in quadrature to sensor noise. An urban drainage twin
# is not accurate to the millimetre and pretending otherwise turns every storm
# into a fault alarm.
MODEL_SIGMA_FRACTION = 0.06     # of the channel's own dynamic range
MODEL_SIGMA_FLOOR = 0.02        # metres, or m3/s for flow channels

# Measured rather than assumed: the standard deviation of (observation - twin)
# at each monitored structure over the 20 Jul 2020 storm, three days before the
# documented blockage. The twin's standing offset at a structure is bias and is
# removed first, because what a change detector has to beat is the spread, not
# the offset. Produced by scripts/real_event.py. Where a channel has a measured
# value it overrides the heuristic above, which is optimistic by an order of
# magnitude at the larger structures.
EMPIRICAL_MODEL_SIGMA = {
    "G71F06R": 0.041,
    "G71F68Y": 0.685,
    "G71F68Yp1": 0.026,
    "G73F010": 0.017,
    "G80F11B": 0.279,
    "G80F13P": 0.317,
    "G80F66Y": 0.531,
    "G71F090": 0.109,
    "G72K020": 0.063,
    "G71F05R_skyl": 0.610,
    # the same two structures as they are named in the synthetic channel set
    "G71F04R": 0.109,
    "G71F05R": 0.610,
}
