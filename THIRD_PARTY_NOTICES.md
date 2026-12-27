# Third-party notices

## Default exercise library

The bundled default exercise catalogue (`app/data/exercise_library/exercises.json`: exercise names, target and
secondary muscles, equipment, step-by-step instructions, and the file names of the demonstration GIFs) is a
snapshot of the public repository

* https://github.com/mohamedatef90/exercise-library — commit `a63d9e0c26a1c233439531f33f035139f5c41464`
  (see `app/data/exercise_library/manifest.json`), maintained by Mohamed Atef.

According to that repository's README:

* the project is "licensed under the MIT License";
* the exercise data is "sourced from ExerciseDB" (https://rapidapi.com/justin-WFnsXH_t6/api/exercisedb);
* the GIF demonstrations are "community-contributed and curated".

### Open licensing questions (verified 2026-12-21)

* The repository contains **no `LICENSE` file** (the URL referenced by the README returns 404), so the MIT claim is
  unverified and no copyright notice was available to reproduce.
* The README does not state the licence terms of ExerciseDB, nor the origin and licence of the GIFs.

Before using FitCoach Bot commercially with the default library, confirm the licensing with the repository owner
and/or ExerciseDB, or replace the GIFs with media you own (admins can replace or delete any GIF in the bot).
The default library can be switched off entirely with `DEFAULT_LIBRARY_ENABLED=false`.

GIF files are not redistributed inside this project: they are fetched from the pinned upstream commit at runtime and
cached in the local `storage/` folder.


## Exercise data and GIF expansion (hasaneyldrm/exercises-dataset)

The expanded exercise library (`app/data/exercise_library/extra.json`) adds 277 exercises
with GIF animations from commit `7455efae41b330c265e7cd4b78dfa848e7ce5ebd` of
https://github.com/hasaneyldrm/exercises-dataset .

- Dataset (names, categories, equipment, instructions): MIT License (see that repository's `LICENSE`).
- Media (GIF animations): property of **Gym visual — https://gymvisual.com/**, redistributed there
  with permission at 180×180. Their use is governed by Gym visual's Terms & Conditions of Use:
  https://gymvisual.com/content/3-terms-and-conditions-of-use . Review those terms before
  commercial use; this project does not grant any rights beyond them.
