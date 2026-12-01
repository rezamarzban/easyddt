#!/bin/bash
# Runs inside an OpenFOAM/ddtFoam container and records everything needed to compare images.
#   container_tests.sh <generated case dir (contains pddtFoam/ ddtFoam/)> <output dir>
# Per test it writes <name>.log and one line to results.tsv:  name <TAB> exit code <TAB> reached "End"? <TAB> first crash line
CASE_SRC=${1:-/case}
OUT=${2:-/out}
mkdir -p "$OUT"
RES="$OUT/results.tsv"; : > "$RES"
export USER=root FOAM_SIGFPE=
BASHRC=""
for f in /opt/OpenFOAM/OpenFOAM-2.1.x/etc/bashrc /opt/openfoam211/etc/bashrc \
         /opt/OpenFOAM/OpenFOAM-2.1.1/etc/bashrc $(ls /opt/*/etc/bashrc /opt/*/*/etc/bashrc 2> /dev/null); do
    if [ -f "$f" ]; then BASHRC=$f; break; fi
done
echo "$BASHRC" > "$OUT/bashrc_path.txt"
if [ -z "$BASHRC" ]; then
    echo "no OpenFOAM etc/bashrc found under /opt" > "$OUT/error.txt"
    printf 'environment\t1\tno\tno OpenFOAM bashrc found\n' >> "$RES"
    exit 0
fi
source "$BASHRC" > "$OUT/env_source.log" 2>&1
set +e

# ---------------------------------------------------------------- locate the ddtFoam solvers
# Some images keep the solver binaries outside $FOAM_USER_APPBIN (e.g. built
# under /root/OpenFOAM/root-2.1.x while the shell's user dir is root-2.1.1).
if ! command -v pddtFoam > /dev/null 2>&1; then
    {
        echo "pddtFoam not on PATH; FOAM_USER_APPBIN=$FOAM_USER_APPBIN"
        find / -xdev \( -path /proc -o -path /sys \) -prune -o -type f \
             \( -name pddtFoam -o -name ddtFoam \) -print 2> /dev/null
        echo "--- candidate source trees:"
        find / -xdev -maxdepth 6 -type d -name 'ddtfoam-code*' 2> /dev/null
        echo "--- user platform dirs:"
        ls -d /root/OpenFOAM/*/platforms/* 2> /dev/null
    } > "$OUT/solver_search.txt" 2>&1
    for exe in $(grep -E '/(pddtFoam|ddtFoam)$' "$OUT/solver_search.txt"); do
        d=$(dirname "$exe")
        export PATH="$d:$PATH"
        [ -d "$d/../lib" ] && export LD_LIBRARY_PATH="$d/../lib:$LD_LIBRARY_PATH"
    done
fi
if ! command -v pddtFoam > /dev/null 2>&1; then
    printf 'solvers_missing\t1\tno\tpddtFoam/ddtFoam binaries not found in image (see solver_search.txt)\n' >> "$RES"
    echo "[debug] pddtFoam/ddtFoam are not installed in this image"
fi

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
    uname -a; echo "arch: $(uname -m)"; echo; cat /etc/os-release | head -3; echo
    echo "bashrc: $BASHRC"
    for c in g++-4.7 g++; do command -v $c > /dev/null && { $c --version | head -1; break; }; done
    ldd --version | head -1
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

if ! command -v gdb > /dev/null || ! command -v valgrind > /dev/null || ! command -v nm > /dev/null || ! command -v c++filt > /dev/null; then
    # binutils provides nm and c++filt, needed by the duplicate-symbol test (missing in the slim image)
    (apt-get update -qq && apt-get install -y -qq gdb valgrind binutils) > "$OUT/apt_diag.log" 2>&1
fi
run_test gdb_help         gdb -batch -ex run -ex bt --args pddtFoam -help
run_test gdb_run          bash -c 'cd /tmp/case2/pddtFoam && gdb -batch -ex run -ex bt --args pddtFoam'
run_test valgrind_help    valgrind --num-callers=30 --error-limit=no pddtFoam -help
if [ "${VALGRIND_RUN:-0}" = "1" ]; then
    T_LIMIT=3000 run_test valgrind_run bash -c 'cd /tmp/case2/pddtFoam && valgrind --num-callers=30 --error-limit=no pddtFoam'
fi


# ---------------------------------------------------------------- 4. the shipped ddtFoam tutorial (short)
TUT=$(find / -xdev -maxdepth 8 -type d -name pddtFoam_Tutorial 2> /dev/null | head -n 1)
echo "$TUT" > "$OUT/tutorial_path.txt"
if [ -n "$TUT" ]; then
    rm -rf /tmp/tut && cp -r "$TUT" /tmp/tut
    T_LIMIT=1500 run_test tutorial_Setup bash -c 'cd /tmp/tut && chmod +x Setup && ./Setup'
    T_LIMIT=900 run_test tutorial_pddtFoam bash -c 'cd /tmp/tut && sed -i "s/^endTime .*/endTime 5e-06;/; s/^writeInterval .*/writeInterval 5e-06;/" system/controlDict && pddtFoam'
fi

# ---------------------------------------------------------------- 5. hypothesis checks (duplicate libraries)
# H1: libmy*.so are copies of OpenFOAM's own thermo libraries, so the same static objects (e.g. the "word"
#     typeName of basicThermo) are defined, constructed and destroyed twice -> double free at exit.
MYLIB=$(grep -o '/[^ ]*libmybasicThermophysicalModels.so' "$OUT/ldd_pddtFoam.txt" | head -n 1)
MYDIR=$(dirname "${MYLIB:-/nonexistent/x}")
{
    for pair in basicThermophysicalModels:mybasicThermophysicalModels \
                reactionThermophysicalModels:myreactionThermophysicalModels \
                chemistryModel:mychemistryModel; do
        st=${pair%%:*}; my=${pair##*:}
        nm -D --defined-only "$FOAM_LIBBIN/lib$st.so" 2> /dev/null | awk '{print $3}' | sort -u > /tmp/sym_stock.txt
        nm -D --defined-only "$MYDIR/lib$my.so" 2> /dev/null | awk '{print $3}' | sort -u > /tmp/sym_my.txt
        echo "lib$st.so (stock) vs lib$my.so: stock=$(wc -l < /tmp/sym_stock.txt) my=$(wc -l < /tmp/sym_my.txt)" \
             "defined in BOTH=$(comm -12 /tmp/sym_stock.txt /tmp/sym_my.txt | wc -l)"
        comm -12 /tmp/sym_stock.txt /tmp/sym_my.txt | c++filt | grep -E 'typeName|::debug$' | head -n 12 | sed 's/^/    /'
    done
} > "$OUT/dup_symbols.txt" 2>&1
LD_DEBUG=libs pddtFoam -help 2>&1 | sed -n 's/.*calling init: //p' > "$OUT/load_order.txt"
LD_DEBUG=bindings pddtFoam -help 2>&1 | grep 'basicThermo8typeName' | head -n 20 > "$OUT/bindings_basicThermo.txt"

# H2: only glibc's stricter heap checks reveal the bug.  Does the exit code change when they are relaxed?
run_test help_malloc_check0   env MALLOC_CHECK_=0 pddtFoam -help
run_test help_malloc_check1   env MALLOC_CHECK_=1 pddtFoam -help
run_test run_malloc_check0    bash -c 'cd /tmp/case2/pddtFoam && MALLOC_CHECK_=0 pddtFoam'

# ---------------------------------------------------------------- 6. candidate fixes, built from the ddtFoam sources
# Each fix is a rebuilt copy of the ddtFoam tree (own lib/bin dirs) tested with: -help, valgrind -help, short run.
SRC=""
for d in $(find / -xdev -maxdepth 7 -type d -name 'ddtfoam-code*' 2> /dev/null); do
    if [ -f "$d/Allwmake" ]; then SRC=$d; break; fi
done
echo "${SRC:-none}" > "$OUT/ddtfoam_source.txt"

build_fix() {   # name  LIB_LIBS-flags  extra-leading-EXE_LIBS
    local n=$1 lf=$2 pre=$3 d=/tmp/fix_$1
    rm -rf "$d"; mkdir -p "$d/lib" "$d/bin"
    cp -a "$SRC" "$d/src"
    find "$d/src" -type d \( -name lnInclude -o -path '*/Make/linux64*' \) -prune -exec rm -rf {} + 2> /dev/null
    for o in src/thermophysicalModels/basic src/thermophysicalModels/reactionThermo \
             src/thermophysicalModels/chemistryModel BCs Fluxes; do
        [ -n "$lf" ] && printf '\nLIB_LIBS += %s\n' "$lf" >> "$d/src/$o/Make/options"
    done
    if [ -n "$pre" ]; then
        for o in Solver pSolver; do printf '\nEXE_LIBS := %s $(EXE_LIBS)\n' "$pre" >> "$d/src/$o/Make/options"; done
    fi
    ( export FOAM_USER_LIBBIN=$d/lib FOAM_USER_APPBIN=$d/bin
      cd "$d/src" && timeout 3000 ./Allwmake > "$OUT/fix_${n}_build.log" 2>&1 )
    local rc=$?
    [ -x "$d/bin/pddtFoam" ] || rc=1
    printf 'fix_%s_build\t%s\tno\t%s\n' "$n" "$rc" "$(grep -m1 -E 'Error|error:' "$OUT/fix_${n}_build.log" | cut -c1-160)" >> "$RES"
    return $rc
}

if [ "${RUN_FIXES:-1}" = "1" ] && [ -n "$SRC" ]; then
    for spec in "bsymbolic|-Wl,-Bsymbolic|" \
                "stockfirst||-lbasicThermophysicalModels" \
                "bsymbolic_stockfirst|-Wl,-Bsymbolic|-lbasicThermophysicalModels"; do
        IFS='|' read -r n lf pre <<< "$spec"
        if build_fix "$n" "$lf" "$pre"; then
            F=/tmp/fix_$n
            rm -rf /tmp/case_fix_$n; cp -r "$CASE_SRC" /tmp/case_fix_$n
            run_test "fix_${n}_help"      env PATH="$F/bin:$PATH" pddtFoam -help
            run_test "fix_${n}_valgrind"  env PATH="$F/bin:$PATH" valgrind --num-callers=30 --error-limit=no pddtFoam -help
            run_test "fix_${n}_run"       bash -c "cd /tmp/case_fix_$n/pddtFoam && PATH=$F/bin:\$PATH pddtFoam"
            rm -rf "$F"          # keep the runner disk small
        fi
    done
fi

# keep the solver logs of the real run next to the results
mkdir -p "$OUT/solver_logs"
cp /tmp/case/pddtFoam/log.* "$OUT/solver_logs/" 2> /dev/null
cp /tmp/case/ddtFoam/log.* "$OUT/solver_logs/" 2> /dev/null
ls /tmp/case/pddtFoam /tmp/case/ddtFoam > "$OUT/time_dirs.txt" 2>&1
echo "[debug] finished"
exit 0
