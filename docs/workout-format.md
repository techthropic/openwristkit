# The files of a workout

`owk sync` leaves one folder per workout, named after its start in UTC:

| File | What it is |
|---|---|
| `summary.bin`, `detail.bin` | exactly what the watch sent. Keep them: when a new field is understood, `owk export` decodes them again |
| `workout.json` | everything decoded |
| `route.gpx` | the route with time, altitude, heart rate and cadence, if there was GPS |

## workout.json

What the watch did not report is `null` or missing. The exception is `laps`, which keep the watch's own 0. Times inside (`t`) are milliseconds since 1970, UTC.

| Key | Contents |
|---|---|
| `schema` | 1. It goes up if something changes meaning |
| `start`, `activity`, `activity_code` | `outdoor_running`, `walking`, `strength_training`… and Zepp's number |
| `name` | the template used, if any |
| `rpe` | the effort you gave at the end, 1 to 10 |
| `external_hr_sensor` | whether a chest strap or similar was connected |
| `summary` | duration, distance, calories, heart rate, pace, cadence, climb, training effect, load, VO₂max. The unit is in the name |
| `hr_zones` | `limits` in bpm; `seconds` below zone 1, and then in zones 1 to 5 |
| `segments` | stretches between pauses: `paused`, and `points` with `lat`, `lon`, `altitude_m`, `hr`, `cadence_spm`, `stride_cm`, `pace_s_km`, `speed_m_s`, `distance_m`, `temperature_c` |
| `events` | `start`, `pause`, `resume`, `end` |
| `laps` | number, heart rate, kcal, duration. In strength templates also `block`, `exercise_id`, `watch_reps` (unreliable) and `weight_in_template_unit` |
| `strength_sets` | sets, in strength workouts without a template |
| `unknown` | records nobody has understood yet, with samples. **This is the place to look for new features** |

Points between pause and resume are in the JSON (`"paused": true`) and stay out of the GPX.

⚠ **Not checked against other apps:** the cadence of runs and walks goes into the GPX divided by two, as Garmin does, because readers double it.
