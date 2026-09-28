# HYDROLOCATE

A hydraulic digital twin for urban drainage, built on the DrainTwin engine and
the Bellinge open urban drainage case study (Odense, Denmark). It forecasts
where the network will surcharge and flood, ranks where a blockage would do
the most harm, detects and localises blockages against a healthy twin behind
an evidence gate, carries each incident through its lifecycle, recommends the
visit and checks it against the predicted water level before anyone goes down,
and shows all of it in a shared 3D console with an isolated WebXR adapter.

The system reads a real SWMM network, decides whether the sensors can see a
blockage at all, localises it to a set of conduits when they can, refuses when
the evidence does not separate a blockage from a wrong rain gauge or a drifting
instrument, plans the fastest safe way for a crew to physically reach the
candidates, and verifies afterwards against a counterfactual simulation.

## Why it is arranged this way

Three things distinguish it from a detector.

**Access is planned with the diagnosis, not after it.** A fault lives in the
hydraulic graph and a crew moves in the street graph; the two touch only at
manholes, and a tool can only reach a conduit if hose length, the narrowest
pipe on the path and the bend count allow it. When the evidence names a set of
pipes, the planner picks the chamber that covers the most posterior probability
per hour, so one trip both clears the likely fault and eliminates the rest.

**Uncertainty is measured, not assumed.** Channel sigma is the spread of
twin-minus-observation at each real structure over a storm three days before a
documented blockage. It is an order of magnitude larger than an instrument
accuracy, and using it changes the answer completely.

**The system is allowed to be silent.** Most conduits produce no signature the
existing instruments can distinguish from twin error. Saying so is the correct
output, and the blind-spot map says exactly where.

## Layout

```
draintwin/          the library
  inp.py            round-trippable SWMM .inp reader and writer
  network.py        graph, derived hydraulics, structural validation
  runner.py         SWMM execution and series extraction
  faults.py         blockage, sensor and calibration fault injection
  library.py        parallel simulation of the signature library
  localize.py       residuals, descriptors, signature matching, credible sets
  diagnosability.py resolution cells, blind spots, sensor placement
  access.py         dual-graph access planning over OSM streets
  gis.py            shapefile and GeoJSON import, field matching, SWMM writer
  catchments.py     the surface a GIS export does not contain, from manhole spacing
  rain.py           measured gauge records, and synthetic design storms
  geo.py            coordinate systems: degrees at the edges, metres in the middle
  site.py           one city as data, replacing the hard-coded case-study constants
  sensors.py        matching instruments to manholes, and calibrating their datums
  observations.py   reading recorded measurements onto the twin's clock
  report.py         a detection as a crew needs it, with latitude and longitude
  safety.py         twin-predicted confined-space entry window
  gate.py           the evidence gate and competing hypotheses
  verify.py         counterfactual verification with negative controls
  live.py           the same detection asked again every five minutes
  config.py         case-study constants, channels, regimes, measured sigma
  forecast.py       the forecast twin: scenarios, disturbances, ensembles, surcharge and flood risk
  vulnerability.py  harm if blocked, deposition indicators, sensor visibility under a storm
  maintenance.py    recommendations: tool, chamber, route, deadline, safety, refusals
  planning.py       a forecast scenario turned into a work list before the storm
  incident.py       the incident lifecycle and its allowed transitions
  closedloop.py     live forecasts, tracking, recommendations, interventions, verification
  room.py           the shared room: presence, selections and persistent notes

scripts/
  site_new.py             build a site from GIS layers plus a sensor list
  site_calibrate.py       measure the twin's bias and spread at each instrument
  detect.py               is anything blocked, where, how badly, how to reach it
  export_map.py           the network and an answer on a real basemap
  build_live.py           a healthy twin over days, for the live console
  build_forecast.py       every forecast scenario, then the blockage consequence sweep
  serve.py                the live console, its data stream and the reports
  import_gis.py           build a model from a utility GIS export
  fetch_roads.py          download the OSM street graph
  extract_observations.py pull date windows from the sensor archive
  real_event.py           twin against the documented July 2020 blockage
  build_library.py        blockage signatures, one run per conduit per regime
  build_eval.py           competing explanations and random held-out faults
  build_stratified.py     held-out faults on the detectable conduits
  build_placement.py      the same blockages recorded at every chamber
  evaluate.py             the whole evaluation, writes runs/results.json
  coverage_report.py      client-facing coverage report, standalone HTML
  episode.py              one event end to end, writes runs/episode.json
  export_scene.py         scene payload for the 3D viewer
  build_viewer.py         inject the scene into the viewer page

web/                the live console: React, React Three Fiber, Tailwind
viewer/             the first three.js viewer, plus the Leaflet map template
data/sites/         one JSON file per city
data/roads/         the street graph each site fetched
runs/               simulation outputs and results
data/               downloaded case-study data
```

## Looking at it

```bash
./.venv/bin/python scripts/build_live.py        # once, about six minutes
(cd web && npm install && npm run build)        # once
./.venv/bin/python scripts/serve.py
```

This opens the live console at <http://127.0.0.1:8000>. Readings arrive one
five-minute tick at a time over a server-sent event stream, and each tick is
judged as it arrives: the residual against a healthy twin over the last twelve
hours, the evidence gate, the shortlist and the crew plan. `web/` holds the
console's source; `npm run dev` there serves it with hot reload against the
same Python server.

There are two feeds.

**Real, July 2020.** Eleven days of the city's own instruments around a
blockage the utility documented on 23 to 28 July, replayed at up to three
hours a second. The detector is never told about the blockage. The healthy
storm on 20 July makes the meters disagree with the twin, and the gate dismisses
it: the residual points away from every blockage signature and disappears when
one instrument is set aside. The storm on the evening of 23 July opens an
incident at 19:05, and by 21:05 the gate asserts a blockage in a two-pipe
shortlist that contains the documented throttle pipe. The upstream meter reads
7 sigma high and the downstream one 7 sigma low, which is what water held back
by a restriction looks like. The incident stays open through the dry days that
follow, because a blockage does not clear when it stops raining, and the alarm
ends on 28 July, as the city's record does.

**Drill.** The evaluated June 2012 storm with synthetic instruments. Any pipe
can be blocked from the console, or a random visible one can be hidden and
revealed afterwards. The blockage comes from the signature library with the
measured noise added, and the detector sees only the meters. Blocking an
orange pipe is worth doing once: nothing is reported, which is the right
answer, since no meter can see it.

The camera is third person by default, and that is a decision rather than a
default. The job is watching a network: ten meters, a shortlist of pipes a
few hundred metres apart and a crew route through the streets. A first-person
view hides all of that. It earns its place for one thing, which is what a
crew does next, so any shortlisted pipe can be entered with a crawler camera
at true scale. The pipe shows its real diameter, the twin's water depth and
velocity at that moment, and the blockage sized to the estimated severity. It
is drawn part way along the pipe, because the twin names the pipe and not the
metre, and the view says so.

The earlier pages are still built and served under `/reports/`: the first 3D
viewer, the street map, the coverage report, the results and the speaker
guide. `--port` moves the server, `--build-only` gathers the reports into
`site/` without serving, and anything not yet built is listed with the command
that builds it.

## The forecast twin and the closed loop

```bash
./.venv/bin/python scripts/build_forecast.py --workers 9     # about 30 minutes, cached
```

Nine scenarios run as ensembles over the full network: dry weather, a 25 mm
two-hour storm, a 50 mm one-hour burst, 60 mm over twelve hours, the 29 June
2012 storm scaled by 1.5, and the heavy storm with the documented throttle pipe
75% blocked, with pump station G71F12P held off, with every outfall held a
metre above its invert, and a compound case. Each member perturbs the storm's
depth and timing. The spread is an assumed perturbation model, not a calibrated
weather ensemble, and no forecast here has been checked against a flood that was
later observed. "Flooding" is water leaving the network at a cover in a 1D model
with no pervious surface, not the extent of water in the street.

The consequence sweep blocks each of the 170 candidate pipes in turn under the
heavy storm and compares the result with the healthy forecast. That gives harm if
blocked (extra flood volume, newly surcharged and flooded chambers, how much
sooner) and whether the existing meters would see it. It is a consequence
ranking, not a prediction that any pipe will block: the record holds one
documented blockage, which is nothing to fit a likelihood to. Under the heavy
storm, 39 of the 40 most harmful blockages would be invisible to the meters the
city has.

The console's Forecast mode shows the scenario's water in violet, chambers as
the forecast clock reaches their critical time, the ranked pipes hatched in
magenta and the work list: preventive visits, readiness at chambers that flood
with every pipe clear, pump-station visits, and temporary loggers tested against
the simulated blockage before they are recommended. In Live mode a forecast can
be issued from any tick, spun up on the rain recorded so far; the instruments
are then tracked against it and a forecast they have left behind says so.
Detection always uses the measured-rain twin, never the forecast.

Every recommendation goes through the entry check at the moment work would
start (after travel and set-up) against the worst forecast member: depth on
arrival, rate of rise, the safe window less a 15-minute evacuation allowance,
whether the work fits, whether the prediction reaches the end of the work.
Refused options are kept with their reasons. It is decision support in front of
the statutory confined-space procedure, not a substitute for it; gas is not
modelled.

An incident moves through normal, anomaly, evaluating, asserted, persistent,
verifying, and resolved or dismissed. A crew report opens verification: in a
drill the next storm is simulated with the fault cleared and still present, in
the replay the recorded readings after the report decide, and with no qualifying
storm the answer is pending.

## Shared room and XR

Everyone who opens the console with the same `?room=` sees the others' cameras
and selections and the notes left on pipes and chambers, which the server keeps
on disk. There is no authentication; the server binds to localhost.

`web/src/xr/` holds a WebXR adapter: a tabletop network, controller-ray
selection of pipes and chambers, squeeze to stand inside the selected pipe, and
an info panel on the controller. It has been exercised under IWER, Meta's WebXR
emulator (`?xr=emulate`, emulating a Quest 3). It has not been run on a physical
headset. OpenXR runtimes reach a browser through WebXR; there is no native
OpenXR client.

## Running it on another city

The system reads a hydraulic model, but most utilities have GIS and a sensor
list. Point it at both and it builds the rest.

```bash
./.venv/bin/python scripts/site_new.py --name Odense \
    --nodes Manholes.shp --links Links.shp \
    --sensors sensors.csv --join-field ObjectID --dwf 0.00002 \
    --out data/sites/odense.json
```

`sensors.csv` needs a name, a latitude and a longitude per instrument, and a
type if it is not a level gauge. Column names are matched loosely, so
`Station`, `Latitude`, `Longitude`, `Measurement` works and so does
`id, lat, lon, kind`. Semicolon files and comma decimals are read as they come.

Four things happen that would otherwise be typed in by hand.

**The surface is invented, because GIS does not contain it.** This is the part
that decides whether the whole exercise works. An asset database holds pipes and
manholes; a twin also needs the ground above them, or the pipes only ever carry
dry-weather sewage, nothing fills, and a blockage moves no water level anywhere
a meter can see. That is measured, not asserted:

| | strongest blockage signature | pipes ever detectable |
|---|---|---|
| GIS import, no surface | 0.2 | 0 of 60 |
| real hydraulic model, storm | 12.8 | 8 of 88 |

against a detection threshold near 4 in both. So every manhole is given the
ground closer to it than to any other manhole, capped at the distance runoff
plausibly travels to an inlet. That is a Voronoi tessellation with a radius cap,
which is what a drainage engineer does by hand with no survey.

The radius is the only parameter that materially matters, and it is not a
guess. Bellinge publishes both an asset database and a surveyed catchment map,
so it can be swept against a known answer:

| radius | 25 m | 30 m | 35 m | 40 m | 55 m |
|---|---|---|---|---|---|
| share of the surveyed 270.5 ha | 0.66 | 0.84 | **1.01** | 1.14 | 1.45 |

Hence the 35 m default. One town is one town, so where a utility knows its own
connected area, `--connected-area-ha` solves for the radius by bisection
instead. Everything the delineation assumes is printed and written into the
import report.

Rain comes either from the utility's own gauge with `--rain`, which operational
use requires because matching a real observation only means anything if the twin
saw the same storm, or from a synthetic Chicago design storm of a stated depth
and duration. The synthetic one is honest for asking whether a blockage could
ever be seen here and dishonest for anything compared against a measurement,
and it says so on the way past.



**The coordinate system is read, not assumed.** A shapefile states it in its
`.prj`, GeoJSON in its header. Where a layer says nothing and the numbers are
plainly degrees, degrees are assumed; where they are plainly a projected grid
and nothing says which one, the import stops and asks, because guessing wrong
there is not recoverable. Whatever is settled on is projected into a metre grid
and stamped into the model, since SWMM has no field for it. Metres are not a
preference: every length, slope and hose reach downstream is a distance, and a
degree of longitude is 111 km at the equator and 64 km in Denmark.

**Instruments are matched to manholes by position.** A utility knows an
instrument by a tag and a location. The model knows a manhole by whatever a
modeller called it, and the two names are routinely different. Matching is by
distance and is then checked: an instrument that lands 3 km from the nearest
manhole is reported as unmatched rather than quietly attached to the wrong
chamber.

**Datums are seeded from the model and then measured.** A level instrument
reports depth above some local reference and the twin reports depth above the
modelled invert. The invert is used as a first guess, good to within about a
tenth of a metre, and calibration replaces it with a measured figure.

Then fetch streets, and calibrate against a period the utility believes was
healthy:

```bash
./.venv/bin/python scripts/fetch_roads.py --site data/sites/odense.json
./.venv/bin/python scripts/site_calibrate.py --site data/sites/odense.json \
    --window quiet_week --observations data/observations/quiet_week
```

Both write back into the site file, so a site is the only thing anything
downstream needs to be handed.

Calibration writes two numbers per channel into the site file. The bias is the
twin's standing disagreement with the instrument, and it is recorded rather
than absorbed into the datum, because folding it in would centre the residuals
just as well and would also erase the evidence that the model is half a metre
out at a particular structure. The spread is what remains once the bias is
gone, and every detection threshold is expressed in multiples of it.

Build the signature library for that site, and then ask it questions:

```bash
./.venv/bin/python scripts/build_library.py --site data/sites/odense.json --workers 8
./.venv/bin/python scripts/detect.py --site data/sites/odense.json --regime storm \
    --observations data/observations/2024-03-11 --out runs/answer.json
./.venv/bin/python scripts/export_map.py --site data/sites/odense.json \
    --answer runs/answer.json
```

`detect.py` also takes `--simulate <conduit> --severity 0.7` instead of
observations, which injects a blockage and hides it from everything downstream.
That is how the thing is tested when no fault happens to be running.

### What the importer decides for you

Field names are matched automatically against a table of common utility naming
in three passes, exact then prefix then substring, with short ambiguous aliases
restricted to exact matches. Whatever it could not match is printed, and
`--map` takes a JSON file naming the fields by hand. Diameters are read as
millimetres or metres depending on the values. Pipes drawn backwards are turned
to run downhill, because a GIS layer is digitised in survey order as often as in
flow order. Pipes with no recorded size are kept so the network stays connected,
given the median size of the pipes they meet, and flagged in the model so they
can be excluded from any hydraulic claim. Where several pipes end at one manhole
a short outlet is added, because a hydraulic outfall takes only one incoming
pipe. Every one of those decisions is written to a `.import.json` report beside
the model.

`--drop-decommissioned`, `--node-where` and `--link-where` filter records before
import. `--keep-fragments` keeps disconnected pieces instead of the largest.

### What it will refuse to do

A site with fewer than three usable channels is written but will not localise,
and says so. Localisation compares the direction of a response across channels,
and with fewer than three there is no direction, only a magnitude, so every
candidate pipe looks identical. Instruments that match no manhole, sit too far
from one, or have no datum are listed as problems on the site rather than
silently dropped.

## Reproducing

The case study is itself a site, at `data/sites/bellinge.json`, so the general
path above is what the numbers below were produced with. Its sensor list is
nine water-level instruments and one pump flow, given as latitude and longitude;
matching reproduces the mapping that was previously typed in from a PDF,
including the two instruments whose tag differs from the model node they read
(`G71F04R` reads `G71F090`, `G71F05R` reads `G72K020`), and calibration
reproduces the measured spreads in `config.py` to three decimals.

```bash
python3 -m venv .venv && ./.venv/bin/pip install pyswmm numpy pandas scipy networkx scikit-learn pyproj
./.venv/bin/python tests/test_geo.py
./.venv/bin/python tests/test_gis.py
./.venv/bin/python tests/test_surface.py
./.venv/bin/python tests/test_live.py
./.venv/bin/python tests/test_forecast.py
./.venv/bin/python tests/test_incident.py
./.venv/bin/python tests/test_maintenance.py
./.venv/bin/python tests/test_room.py
./.venv/bin/python tests/test_serve_api.py
./.venv/bin/python tests/test_closedloop.py     # slow: runs SWMM
node tests/test_map_template.js
./.venv/bin/python scripts/fetch_roads.py
./.venv/bin/python scripts/build_library.py --workers 8
./.venv/bin/python scripts/build_eval.py --workers 8
./.venv/bin/python scripts/build_stratified.py --workers 8
./.venv/bin/python scripts/build_placement.py --workers 8
./.venv/bin/python scripts/evaluate.py
./.venv/bin/python scripts/episode.py
./.venv/bin/python scripts/export_scene.py && ./.venv/bin/python scripts/build_viewer.py
./.venv/bin/python scripts/coverage_report.py
./.venv/bin/python scripts/build_live.py
(cd web && npm install && npm run build)
```

The case-study data is not in this repository. `data/raw` is populated from the
Bellinge collection at <https://doi.org/10.11583/DTU.c.5029124>: the SWMM model
and rain series, the asset database, and the cleaned sensor archive. Street
geometry comes from OpenStreetMap through the Overpass API.

On macOS, `pip`-installed SWMM binaries may arrive with an invalid ad-hoc
signature and be killed on import. Re-sign them once:

```bash
codesign --force -s - .venv/lib/python3*/site-packages/swmm/toolkit/*.dylib
```

## Modelling choices worth knowing

A blockage is injected by scaling the conduit cross-section so the flow area
falls by exactly the blockage fraction, plus a Borda-Carnot expansion loss for
the constriction. It is applied to the whole conduit because SWMM conduits are
prismatic, which overstates storage loss on long reaches.

Signatures are held at one severity and unit-normalised, so direction locates
the fault and magnitude scales with severity. They are indexed by hydraulic
regime, because a blockage in dry weather is not the same vector as the same
blockage during a storm.

Model error is treated as white noise at the measured per-channel spread. Real
twin error is autocorrelated, so this is optimistic in a way the published
numbers do not capture.

The live console measured how optimistic. Over the healthy 20 July storm the
lag-one correlation of the residual at a five-minute step is 0.94 to 0.996 at
every structure except one pump sump, so the six-sample smoothing removes far
less of it than the white-noise null assumes. With the published threshold of
4.1 sigma the replay raises an alarm on that healthy storm and at the start of
the feed. For recorded data the live engine therefore draws its null from an
AR(1) process with each channel's own correlation, measured on the same healthy
storm the spreads came from and nowhere else. The threshold rises to 7.3 sigma,
the false alarms go, and the documented blockage still clears it by 1.5 to
2.2 times. The drill keeps the white null, because its noise is white by
construction, and reproduces the published 4.85 exactly.
