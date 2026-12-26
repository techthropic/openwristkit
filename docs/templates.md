# Workout templates

A template is a small JSON file. `owk template FILE` shows what would be sent, and `owk template FILE --upload` sends it. Ready to copy, in [`examples/templates`](../examples/templates): pull day, leg day with weights, core circuit, push-ups that start again when your heart slows down, and running intervals.

```json
{
  "name": "Pull day",
  "sport": "strength",
  "blocks": [
    {"steps": [{"type": "warmup", "seconds": 180, "exercise": "Jump rope"}]},
    {"loops": 3, "steps": [
      {"type": "training", "reps": 6, "exercise": "Pull Up", "exercise_id": 64, "muscles": ["lats"]},
      {"type": "recover", "seconds": 90}
    ]}
  ]
}
```

| Key | Values |
|---|---|
| `sport` | `strength`, `running`, `core`, `indoor_fitness`, `jump_rope`, or its number |
| `blocks` | each one repeats its `steps` as many times as `loops` says (1 if missing) |
| `type` | `warmup`, `training`, `rest`, `recover`, `cooldown` |
| how it ends, **exactly one** | `seconds`, `reps`, `meters`, `kcal`, `hr_below`, `hr_above` (bpm), `button` |
| `exercise` | any text. The watch shows it as written |
| `exercise_id` | optional: the exercise in Zepp's own list. It comes back in each lap of the workout |
| `weight` | `{"value": 12.5, "unit": "kg"}`, or `lb`, or `rm` |
| `alert` | `{"type": "hr", "min": 130, "max": 150}`, also `pace` (seconds per km) and `cadence` |
| `muscles`, `secondary_muscles` | `lats`, `biceps`, `traps`, `chest`, `shoulders`, `triceps`, `quads`, `calves` |
| `note` | free text |

**[Exercise ids](exercises.md)**: the ones we know, with their names in English and Spanish.

- Uploading needs your Zepp account number (Zepp → Profile) as `zepp_user_id`.
- **Keep the id that `--upload` prints.** `--replace ID` changes that template; without it you get a second one. We do not know yet how to delete a template: do it on the watch or in Zepp.
- ⚠ **"Sync to all" in Zepp** sends Zepp's own versions again and overwrites yours if they share an id.
- Zepp does not see these templates, only the watch does.

**Checked on the watch:** strength templates with loops, repetitions, time, weight, own names, heart rate alerts and rests that end by heart rate. The examples use only those pieces, but these exact files have not been sent to a watch yet. **Seen in Zepp's traffic, but not uploaded by us yet:** running, with pace and cadence alerts. HIIT (sport 49: Tabata, EMOM, AMRAP) is not supported.
