# ddtFoam: probable bugs and limitations (found while building easyddt)

ddtFoam itself is **not modified** by easyddt. This file records what was observed, how sure we are, and how
easyddt copes. "Probable" means supported by evidence but not proven by a fix.

## 1. Abort at process exit (probable bug: duplicated library symbols)
**Symptom.** `pddtFoam` and `ddtFoam` finish the run (log ends with `End` / `End of run.`, all time directories are
written) and then abort with `*** Error in 'pddtFoam': corrupted size vs. prev_size` (exit 134). `pddtFoam -help` and
`ddtFoam -help` abort the same way; `simpleFoam -help`, `checkMesh` and `mapFields` do not.

**Evidence (arm64, Ubuntu 16.04, glibc 2.23, gcc 4.7 -O3).**
* Identical in the slim and dev images, so the container, `strip` and the case are not the cause.
* gdb: the abort is in `exit()` -> `_int_free` -> `malloc_consolidate`.
* valgrind over a whole run: ~100 errors in 3 contexts, all `std::string` use-after-free inside `Foam::word::~word()` called
  from `__cxa_finalize` of `libbasicThermophysicalModels.so`; no invalid access while the solver runs.
* `LD_DEBUG=bindings`: the symbol `Foam::basicThermo::typeName` (a static `word`) exists in OpenFOAM's own
  `libbasicThermophysicalModels.so` **and** in ddtFoam's `libmybasicThermophysicalModels.so`; all references, including
  those of the stock libraries, bind to the `my` copy. Both libraries therefore destroy the same object at exit.
* ddtFoam builds `libmybasicThermophysicalModels`, `libmychemistryModel` and `libmyreactionThermophysicalModels` that are
  modified copies of OpenFOAM classes with the same names, and links them together with the stock libraries.
* `MALLOC_CHECK_=0` turns the abort into a segmentation fault (139); `MALLOC_CHECK_=1` prints the message but exits 0;
  `=3` aborts.

**Not verified.** How many other symbols are duplicated (the first duplicate-symbol count was invalid because `nm`/`c++filt`
were missing in the slim image; fixed in `debug/container_tests.sh`), and whether the same happens on x86_64 (the x86 image
test failed to build). Candidate fixes (`-Wl,-Bsymbolic`, stock library first) are prepared in `debug/` but were not needed
and are not applied.

**Impact.** None on the results; only the exit code is wrong.
**In easyddt.** `Allrun` treats a run as successful when the log ends with `End`, prints a note and continues. A crash before
`End` is still a failure. Do not use `MALLOC_CHECK_=0`.

## 2. Hard-coded chemistry: H2 / O2 / N2 only
Species `H2`, `O2`, `N2` are used by name and index in `createFields.H`, `lookupc.H`, `react.H` and in the fresh-gas thermo
(`unburnedThermo`, `eUnburnedThermo`). The laminar flame speed is a compiled polynomial in the H2 fraction for H2/air
(`compute_sL.H`, correlations `Ettner` / `Ardey`). Other fuels, other oxidizers or diluents cannot be expressed in input files;
easyddt therefore rejects them. The chemistry tables are H2/air (`cTable`, `tignTable`, O'Conaire mechanism); regenerating them
for another O2/N2 ratio is possible, but the flame speed correlation would stay wrong.

## 3. Time directory names must use 9 decimals
`controlDict` sets `timeFormat fixed; timePrecision 9;`, so the start directory must be `0.000000000` (not `0`) and the
second stage starts in e.g. `0.008000000`. Using `0` gives `cannot find file .../0.000000000/U`. easyddt writes the right names.

## 4. Two-stage workflow only exists as tutorial scripts
`pddtFoam` (low Mach) runs first, then `mapFields` maps the last time onto the `ddtFoam` case. This is not documented beyond the
tutorial `Setup` scripts and the short `readme.pdf`. easyddt generates both stages and `Allrun`.

## 5. Tutorials are not portable
The tutorial folders contain prebuilt binary helpers (named `run`) next to the scripts, and their `Setup` scripts depend on
them. Such binaries only work on the architecture they were built for (probably x86); they are not usable on arm64.
Mesh generation and field setup are replaced in easyddt by pure Python.

## 6. Tables have fixed ranges and no documented behaviour outside them
`cTable`: H2 0-60 % (mole), p 1e4-1.5e7 Pa, Tu 250-1590 K. `tignTable`: H2 1-60 %, p 1e4-1e7 Pa, T 800-2000 K; ignition delays
are capped at 10 s (log10 = 1). The pressure grid is coarse at low pressure. easyddt checks the case against these ranges,
but the solver's behaviour when a cell leaves them during a run was not tested.

## 7. Age and portability
The sources date from 2014 and target OpenFOAM 2.1.x only (not drop-in for newer versions). Building needs an old compiler
(gcc 4.7 was used) and, on aarch64, patches of the OpenFOAM wmake rules.

## Reproducing the diagnosis
`debug/README.md` and the workflows `debug-variants` and `exit-crash-matrix` rerun all tests on several images
(slim/dev, other optimisation levels, x86/arm64) and write one comparison table.
