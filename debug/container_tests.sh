#!/bin/bash
# Runs inside an OpenFOAM/ddtFoam container and records everything needed to compare images.
#   container_tests.sh <generated case dir (contains pddtFoam/ ddtFoam/)> <output dir>
# Per test it writes <name>.log and one line to results.tsv:  name <TAB> exit code <TAB> reached "End"? <TAB> first crash line
CASE_SRC=${1:-/case}
OUT=${2:-/out}
mkdir -p "$OUT"
RES="$OUT/results.tsv"; : > "$RES"
export USER=root FOAM_SIGFPE=
source /opt/OpenFOAM/OpenFOAM-2.1.x/etc/bashrc > "$OUT/env_source.log" 2>&1
set +e

rm -rf /tmp/case /tmp/case2
cp -r "$CASE_SRC" /tmp/case
cp -r "$CASE_SRC" /tmp/case2          # fresh copy for the diagnostic re-runs

run_test() {   # name command...
    local name=$1; shift
    timeout "${T_LIMIT:-1800}" "$@" > "$OUT/$name.log" 2>&1
    local rc=$?
    local reached=no
    grep -q '^End' "$OUT/$name.log" && reached=yes
    local sig
    sig=$(grep -m1 -E "Error in|SIGSEGV|SIGABRT|SIGFPE|FATAL|Segmentation|core dumped|corrupted|invalid" "$OUT/$name.log" | cut -c1-160)
    printf '%s\t%s\t%s\t%s\n' "$name" "$rc" "$reached" "$sig" >> "$RES"
    echo "[debug] $name: exit $rc, End=$reached"
}

# ---------------------------------------------------------------- system information
{
    uname -a; echo; cat /etc/os-release | head -3; echo
    command -v g++-4.7 > /dev/null && g++-4.7 --version | head -1
    dpkg -l 2> /dev/null | grep -E ' (libc6|libgcc1|libstdc\+\+6|libopenmpi[0-9.]*|openmpi-bin) ' | awk '{print $2, $3}'
    echo; env | grep -E '^(WM_|FOAM_|MPI_)' | sort
    echo; ls -l "$(which pddtFoam)" "$(which ddtFoam)" "$FOAM_LIBBIN/libOpenFOAM.so" 2>&1
    echo; md5sum "$(which pddtFoam)" "$(which ddtFoam)" "$FOAM_LIBBIN/libbasicThermophysicalModels.so" "$FOAM_LIBBIN/libOpenFOAM.so" 2>&1
} > "$OUT/sysinfo.log" 2>&1
ldd "$(which pddtFoam)" 2>&1 | sed 's/ (0x[0-9a-f]*)//' | sort > "$OUT/ldd_pddtFoam.txt"

# ---------------------------------------------------------------- 1. does a trivial exit crash?
run_test help_simpleFoam  simpleFoam -help
run_test help_pddtFoam    pddtFoam -help
run_test help_ddtFoam     ddtFoam -help

# ---------------------------------------------------------------- 2. the real pipeline (short)
run_test checkMesh        bash -c 'cd /tmp/case/pddtFoam && checkMesh'
run_test pddtFoam_run     bash -c 'cd /tmp/case/pddtFoam && pddtFoam'
run_test mapFields        bash -c 'cd /tmp/case/ddtFoam && rm -rf processor* && { mapFields ../pddtFoam -consistent || mapFields ../pddtFoam; }'
run_test ddtFoam_run      bash -c 'cd /tmp/case/ddtFoam && ddtFoam'

# ---------------------------------------------------------------- 3. diagnostics on a fresh copy
run_test malloc_check     bash -c 'cd /tmp/case2/pddtFoam && MALLOC_CHECK_=3 pddtFoam'

if ! command -v gdb > /dev/null || ! command -v valgrind > /dev/null; then
    (apt-get update -qq && apt-get install -y -qq gdb valgrind) > "$OUT/apt_diag.log" 2>&1
fi
run_test gdb_help         gdb -batch -ex run -ex bt --args pddtFoam -help
run_test gdb_run          bash -c 'cd /tmp/case2/pddtFoam && gdb -batch -ex run -ex bt --args pddtFoam'
run_test valgrind_help    valgrind --num-callers=30 --error-limit=no pddtFoam -help
if [ "${VALGRIND_RUN:-0}" = "1" ]; then
    T_LIMIT=3000 run_test valgrind_run bash -c 'cd /tmp/case2/pddtFoam && valgrind --num-callers=30 --error-limit=no pddtFoam'
fi

# keep the solver logs of the real run next to the results
mkdir -p "$OUT/solver_logs"
cp /tmp/case/pddtFoam/log.* "$OUT/solver_logs/" 2> /dev/null
cp /tmp/case/ddtFoam/log.* "$OUT/solver_logs/" 2> /dev/null
ls /tmp/case/pddtFoam /tmp/case/ddtFoam > "$OUT/time_dirs.txt" 2>&1
echo "[debug] finished"
exit 0
