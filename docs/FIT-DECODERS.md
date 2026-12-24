# The FIT decoder: why fitdecode

Until December 2026, Headwind read FIT files with fitparse. Now it uses [fitdecode](https://github.com/polyvertex/fitdecode) (MIT). garmin-fit-sdk is faster, but its FIT Protocol License is not an OSI licence. It also adds device figures that Headwind must check first (see below).

## The switch (2026-12-23)

Only `services/parser._fit_messages` uses the library directly. It does these jobs:

- **It changes the times to naive UTC.** The times from fitdecode have a UTC mark. `_stable_id` makes a hash from the text of the start time. With `+00:00` in that text, each activity from a file would come in again with a new id.
- **It handles damaged files.**
  - An empty file is an error. (fitdecode reads it as a file without messages.)
  - A file that ends early keeps the points before the end. A file with some extra bytes after the end also keeps its points.
  - If fitdecode finds damage that it does not check for, it stops with only an `AssertionError` or `KeyError`. Headwind changes this to an error with a message.
  - FIT permits a header longer than 14 bytes, but fitdecode cannot read one. Headwind cuts it to 14 bytes.
- **It no longer reads one kind of damage.** In this case, the header gives a data length that is some bytes too short, so the data ends inside the last message. fitparse continued to read. fitdecode stops, and Headwind lists the file as one that it could not read. None of the 2,315 files has this damage.

We compared the output of `parse_fit` on that day, before and after the switch, with the same 2,315 files. The versions were Python 3.13, fitparse 1.2.0 and fitdecode 0.11.0. The scripts, `run.py` and `cmp2.py`, are in `~/headwind-local/fit-decoder-bench/2026-12-23/`. The results:

- **All ids are the same, and no file fails** with either library. 2,093 files give the same output.
- **129 files get lap `strokes`**, and no other change: 94 rides, 24 paddles, 6 open-water swims and 5 pool swims. No page shows the strokes of a lap. (For a pool swim, the page shows the strokes of its lengths.)
- **93 files get their sport**: 91 HIIT sessions and 2 padel games. Before, they came in as Other, with the name "Other Activity". The copy of the Garmin profile in fitparse is from 2019, and gives these sports only as numbers. In October, all three decoders gave Other, because Headwind did not map those names from a FIT file yet.
- **Time:** 1,111 s of CPU before and 631 s after (-43%), on a machine that also did other work. We also ran each 40th file (58 files) two times on a machine with less work: 22.1 and 20.0 s before, 12.4 and 12.2 s after. This is approximately 40% less.
- **A second import:** after the switch, the next import reads each file again. We imported 65 activities of the Strava export over a copy of real data, with each decoder. The Import page showed exactly the same 43 offers, and nothing else changed. An import does not offer to change the sport.
- **Damaged files:** we tested 60 files with 72 variants each (4,320 in total). The variants were cut files, changed, zeroed or removed bytes, incorrect sizes, and extra data after the end. The two libraries gave the same result, except for the header above and 15 files that only fitdecode reads.

## The evidence of October 2026

- **The method.** We ran the real `parse_fit` of Headwind, without changes, on all 2,315 FIT files of the test export (`~/headwind-local/strava-export.zip`, 403 MB). Each decoder ran below it through a substitute `fitparse` module. We compared each output field with the output of fitparse. The scripts, times and full reports are in `~/headwind-local/fit-decoder-bench/`, and README.md there tells you how to run them again. The versions were fitparse 1.2.0, fitdecode 0.11.0, garmin-fit-sdk 21.218.0 and Python 3.13. We compared the fields before `_map_sport` used the `sub_sport` of the session (the sport fix under Bugs). The sport has a separate check below.
  - **Time** for all of `parse_fit`:

    | Decoder | Total | Median for each file | Change |
    |---|---|---|---|
    | fitparse | 657 s | 0.138 s | |
    | fitdecode | 434 s | 0.094 s | −34% |
    | garmin-fit-sdk | 314 s | 0.067 s | −52% |

    A full import of the export takes approximately 16 minutes today. It would take approximately 4 or 6 minutes less. The decoders alone show a larger difference (13.3 / 6.1 / 3.8 s on 40 files), but the work of `parse_fit` itself stays. None of them gave errors, and two runs of fitparse gave the same output.
  - **Activity ids.** The two alternatives return datetimes with a UTC mark, and `_stable_id` makes a hash from `start.isoformat()`. Without a correction, each FIT activity gets a new id ('+00:00' in the key) and comes in a second time. If you change the times to naive UTC, all ids agree.
  - **fitdecode**: 2,186 of 2,315 files are the same. The other 129 only get a lap `strokes` value on rides, because fitdecode reads `total_cycles` as its `total_strokes` subfield. The activity page reads strokes only for pool lengths. There are no differences in the streams or the summary.
  - **garmin-fit-sdk**: 1,370 files are the same. It never disagrees with fitparse (no lap value is different). It adds values that fitparse does not find:
    - lap `mps` (1,591 laps), `cad` (1,298) and `strokes` (1,671).
    - `averageCadence` on 225 runs and `maxCadence` on 50. fitparse changes the name `avg_cadence` to `avg_running_cadence`, so `parse_fit` does not find it.
    - The `enhanced_avg_speed` / `enhanced_max_speed` of the device on newer Garmin watches (product 3290). `averageSpeed` changes on 370 files, and on all but 5 the change is less than 1%. For most files, the cause is the 3 decimals of the device against the distance / moving time of Headwind. `maxSpeed` changes on 163 files.
    - The record distance in Zwift files. 206 distance streams are different. All 206 end within 0.5% of the session distance, and with fitparse 190 of 206 do. The stream from the track is too short, for example 44,652 m against 44,818 m.
    - Barometric altitude and speed on 3 ski days. fitparse reads these on only some of the records.
  - **The defaults of garmin-fit-sdk.** `merge_heart_rates` (on by default) replaces the HR of the records with the `hr` messages of the file. The e-MTB ride 16246829413 then has an average of 143.9, and the session says 145. With this option off, the HR agrees with fitparse. Invalid floats are NaN, where fitparse gives None.
  - **What the extra device figures would change:**
    - A walk (13746796500) would get the `maxSpeed` of the device, 7.13 m/s (26 km/h), which is a GPS spike. Its track has 1.42. The cause is that `parse_fit` accepts any device maximum up to 30 m/s (`_MAX_PLAUSIBLE`), for all sports.
    - 4 other maximum values increase by more than 25%. All are possible (walks and slow rides at 3 to 3.6 m/s).
    - The `averageSpeed` of 4 pool swims would not include the rests (for example 0.81 to 0.98 m/s).
    - On one ski day (14766841875), the device average uses the timer time, and not the moving time (3.11 to 2.75 m/s).
  - **Sport and sub-sport.** Since the sport fix, `parse_fit` gets the sport from the `sport` and `sub_sport` names of the session (`_map_sport` → `sports.from_type`). Those names come from the copy of the Garmin FIT profile in each decoder. fitparse has SDK 20.8 (March 2019), fitdecode has 21.171 (2025), and garmin-fit-sdk has 21.218. If the profile does not have a value, the decoder returns only a number. fitparse does not have 32 sports and 51 sub-sports that garmin-fit-sdk has. For fitdecode, the numbers are 13 and 23. If two decoders have the same value, they give it the same name.
    - On the test export, the sport of no file changes. With `_map_sport` of the working tree, all three decoders give the same sport for all 2,315 files. fitparse returns numbers on 93 files: 91 `hiit` sessions (sport 62) and 2 padel games (sport 64 `racket`, sub-sport 85 `padel`). But all the decoders give Other for these.
    - Values that are not in the test export would change. With fitparse, these come in as Other, because they are numbers: `wheelchair_push_walk` (Walk), `wheelchair_push_run` (Run), `disc_golf` (Golf), `wakesurfing` (Surf) and `canoeing` (Paddle). Cycling + `e_bike_enduro` (EBikeRide) comes in as Ride. fitdecode does not have only `canoeing` and `e_bike_enduro`, and garmin-fit-sdk has all of them. This has an effect on uploaded FIT files today, and it stays if we keep fitparse. A Garmin sync gets the sport from the activity type in Garmin (`garmin.garmin_sport`).
    - A switch can also change the sport of a file that is already imported, because the next import reads each file again (`READER_LIBRARIES`). On the test export, no sport changes, but a second run must also compare `sportType`. The scan is `sports_of.py` / `sports_cmp.py`, and the profile comparison is `enums.py`, in `~/headwind-local/fit-decoder-bench/`.
