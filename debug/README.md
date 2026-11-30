# debug/ - find out why pddtFoam aborts on exit (and test the whole pipeline) automatically

`pddtFoam` finishes its run (`End` in the log) but the process then aborts (glibc "corrupted size" /
"free(): invalid pointer", a crash in a static destructor inside the OpenFOAM libraries). This folder lets
GitHub Actions run the same tests on several images and compare the results, so nothing has to be typed on a phone.

## Run it
GitHub -> **Actions** -> **debug-variants** -> **Run workflow**. Choose variants (comma separated):

| variant | what it is | time |
|---|---|---|
| `slim` | your published `ghcr.io/<owner>/ddtfoam:latest` (pulled) | minutes |
| `dev` | your published `ghcr.io/<owner>/ddtfoam:dev` (pulled) | minutes |
| `amd64` | the x86 image `rm314159/ddtfoam:latest` (pulled, x86 runner) | minutes |
| `base` | built here from `debug/Dockerfile.variant`, same options as the published images | 1.5-3 h |
| `nostrip` | like `base` but binaries not stripped (useful backtraces) | 1.5-3 h |
| `O2` | `-O2` instead of `-O3`, not stripped | 1.5-3 h |
| `signedchar` | `-fsigned-char` (ARM `char` is unsigned), not stripped | 1.5-3 h |
| `O0g` | `-O0 -g` (full symbols; large, may exceed runner disk) | 2-4 h |

Architecture comparison: `amd64` pulls the x86 image (input `amd64_image`, default `rm314159/ddtfoam:latest`) and runs
on an x86 runner. Adding `-amd64` to a build variant (e.g. `base-amd64`) builds the *same recipe* on x86, so you can tell
"platform problem" (fails only on aarch64) from "problem in the recipe or in ddtFoam" (fails on both).

Start with the default `slim,dev,amd64`: if only `slim` crashes, the slim runtime image (missing library, stripping)
is the cause; if both crash, run `nostrip,O2,signedchar` to find the build option.

## What is tested (inside each container, `container_tests.sh`)
1. `help_simpleFoam`, `help_pddtFoam`, `help_ddtFoam` - does a trivial program crash on exit?
2. The real pipeline on a tiny case: `checkMesh`, `pddtFoam_run`, `mapFields`, `ddtFoam_run`
   (this also checks stage 2, which has not been run yet).
3. The shipped tutorial (`tutorial_Setup`, then `tutorial_pddtFoam` with a tiny `endTime`) when the image contains
   the ddtFoam sources (the x86 image does; `dev` does; `slim` does not).
4. Diagnostics: `malloc_check` (`MALLOC_CHECK_=3`), `gdb_help`/`gdb_run` (backtrace), `valgrind_help`
   (and `valgrind_run` if ticked).

## Results
* Each variant uploads an artifact `debug-<variant>`: `results.tsv`, one `.log` per test, `sysinfo.log`
  (versions, md5 of binaries), `ldd_pddtFoam.txt`, `solver_logs/`.
* The last job compares all variants: table of exit code / `End` per test (with the architecture of each image),
  the physics of the identical short run (T, p, combustion progress, flame position and their relative difference
  between images), first crash lines, gdb backtraces,
  first valgrind error, differences in libraries and binaries. It is shown on the run page (summary) and saved as
  the `comparison` artifact.

## Local use (podman)
```
python3 bin/easyddt debug/case
podman run --rm -v $PWD:/w ghcr.io/rezamarzban/ddtfoam:latest bash /w/debug/container_tests.sh /w/debug/case/foam /w/debug/out/slim
mkdir -p artifacts && mv debug/out/slim artifacts/debug-slim     # repeat for other images
python3 debug/compare.py artifacts
```

## Findings (first debug run, `slim` vs `dev`)
* Both images behave identically: `pddtFoam -help` and `ddtFoam -help` abort (exit 134), `simpleFoam -help` exits 0.
  So the cause is neither the slim image, `strip`, nor the case; building `nostrip`/`O2`/`signedchar` is unlikely to help.
* The whole short pipeline works: `checkMesh` and `mapFields` exit 0, `pddtFoam` and `ddtFoam` reach their end
  (`End` / `End of run.`) and write all time directories; only the process exit aborts.
* gdb: the abort is in `exit()` -> `_int_free` -> `malloc_consolidate`. valgrind (also over the full run): 105 errors in
  3 contexts, all the same: an invalid read/write/free of a `std::string` in `Foam::word::~word()` called from
  `__cxa_finalize` of `libbasicThermophysicalModels.so`; no invalid access happens during the solver run.
* Likely cause (not verified): ddtFoam links OpenFOAM's `libbasicThermophysicalModels.so` together with its own copies
  (`libmybasicThermophysicalModels.so`, `libmychemistryModel.so`, `libmyreactionThermophysicalModels.so`), so the same static
  `word` objects exist more than once and are destroyed twice at exit. This needs changes in ddtFoam's sources to remove.
* Practical handling: ignore the exit abort when the log ends with `End` (done in `Allrun`).
