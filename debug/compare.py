#!/usr/bin/env python3
"""Compare the outputs of container_tests.sh from several image variants.

    python3 debug/compare.py <artifacts dir> [--md summary.md]

<artifacts dir> contains one folder per variant (debug-slim, debug-dev, ...), each with results.tsv,
sysinfo.log, ldd_pddtFoam.txt and the per-test logs. Prints (and optionally writes) a Markdown report.
"""
import argparse
import os
import re
import sys


def read(path):
    try:
        with open(path, errors="replace") as fh:
            return fh.read()
    except IOError:
        return ""


def load_variants(root):
    out = {}
    for d in sorted(os.listdir(root)):
        p = os.path.join(root, d)
        if os.path.isdir(p) and os.path.exists(os.path.join(p, "results.tsv")):
            out[re.sub(r"^debug-", "", d)] = p
    return out


def results(path):
    res, order = {}, []
    for line in read(os.path.join(path, "results.tsv")).splitlines():
        f = line.split("\t")
        if len(f) >= 3:
            res[f[0]] = dict(rc=f[1], end=f[2], sig=f[3] if len(f) > 3 else "")
            order.append(f[0])
    return res, order


def cell(r):
    if r is None:
        return "-"
    return "%s/%s" % (r["rc"], "End" if r["end"] == "yes" else "noEnd")


def first_block(text, pattern, n=22):
    lines = text.splitlines()
    for i, l in enumerate(lines):
        if re.search(pattern, l):
            return "\n".join(lines[i:i + n])
    return ""


def backtrace(text, n=14):
    return "\n".join([l for l in text.splitlines() if re.match(r"^#\d+ ", l)][:n])


def diff_lines(a, b):
    sa, sb = set(a.splitlines()), set(b.splitlines())
    return sorted(sa - sb), sorted(sb - sa)


def arch_of(path):
    m = re.search(r"^arch:\s*(\S+)", read(os.path.join(path, "sysinfo.log")), re.M)
    return m.group(1) if m else "?"


NUM = r"([-+]?\d+\.?\d*(?:[eE][-+]?\d+)?)"


def last_floats(text, pattern):
    found = None
    for m in re.finditer(pattern, text):
        found = tuple(float(x) for x in m.groups())
    return found


def solver_values(path):
    """Numbers from the last time step of the real (short) runs, to compare the physics across images."""
    p, d = read(os.path.join(path, "pddtFoam_run.log")), read(os.path.join(path, "ddtFoam_run.log"))
    rows = [
        ("pddtFoam time steps", (float(len(re.findall(r"^Time = ", p, re.M))),)),
        ("pddtFoam T min, max [K]", last_floats(p, r"T\s+min\.\.\.max\s*=\s*" + NUM + r"\s*\.\.\.\s*" + NUM)),
        ("pddtFoam p min, max [Pa]", last_floats(p, r"p\s+min\.\.\.max\s*=\s*" + NUM + r"\s*\.\.\.\s*" + NUM)),
        ("pddtFoam combustion progress [%]", last_floats(p, r"Combustion progress\s*=\s*" + NUM + "%")),
        ("ddtFoam time steps", (float(len(re.findall(r"^Time = ", d, re.M))),)),
        ("ddtFoam combustion progress [%]", last_floats(d, r"Combustion progress\s*=\s*" + NUM + "%")),
        ("ddtFoam flame position x [m]", last_floats(d, r"The flame is at x=\s*" + NUM)),
    ]
    return dict(rows)


def rel_diff(a, b):
    if a is None or b is None or len(a) != len(b):
        return None
    return max(abs(x - y) / max(abs(x), abs(y), 1e-30) for x, y in zip(a, b))


def glibc_of(path):
    m = re.search(r"^ldd .*?(\d+\.\d+)\s*$", read(os.path.join(path, "sysinfo.log")), re.M)
    return m.group(1) if m else "?"


def dup_count(path):
    return sum(int(x) for x in re.findall(r"defined in BOTH=(\d+)", read(os.path.join(path, "dup_symbols.txt"))))


def valgrind_errors(path, name="valgrind_help"):
    t = read(os.path.join(path, name + ".log"))
    m = re.search(r"ERROR SUMMARY:\s*(\d+) errors", t)
    return int(m.group(1)) if m else None


def progress(path, name):
    x = last_floats(read(os.path.join(path, name + ".log")), r"Combustion progress\s*=\s*" + NUM + "%")
    return x[0] if x else None


def diagnosis(variants):
    names = list(variants)
    data = {v: results(variants[v])[0] for v in names}
    md = ["## Diagnosis (does the exit-time heap corruption come from duplicated OpenFOAM libraries?)", "",
          "| variant | arch | glibc | symbols defined in stock AND my* libs | valgrind errors (`-help`) | "
          "`~word` double destruction | `-help` exit | `-help` MALLOC_CHECK_=0 | "
          "short run exit |", "|---|---|---|---|---|---|---|---|---|"]
    facts = {}
    for v in names:
        d, path = data[v], variants[v]
        vg = valgrind_errors(path)
        word = "~word" in read(os.path.join(path, "valgrind_help.log"))
        row = dict(arch=arch_of(path), glibc=glibc_of(path), dup=dup_count(path), vg=vg, word=word,
                   rc=d.get("help_pddtFoam", {}).get("rc", "-"), rc0=d.get("help_malloc_check0", {}).get("rc", "-"),
                   run=d.get("pddtFoam_run", {}).get("rc", "-"))
        facts[v] = row
        md.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            v, row["arch"], row["glibc"], row["dup"], "-" if vg is None else vg, "yes" if word else "no",
            row["rc"], row["rc0"], row["run"]))

    fixes = sorted(set(re.match(r"fix_(.+?)_(?:build|help|valgrind|run)$", t).group(1)
                       for v in names for t in data[v] if re.match(r"fix_.+_(?:build|help|valgrind|run)$", t)))
    if fixes:
        md += ["", "### Candidate fixes (rebuilt from source inside each image)", "",
               "| variant | fix | build | `-help` exit | valgrind errors | short run exit/End | progress vs unfixed run |",
               "|---|---|---|---|---|---|---|"]
        for v in names:
            for f in fixes:
                if "fix_%s_build" % f not in data[v]:
                    continue
                g = lambda t: data[v].get("fix_%s_%s" % (f, t), {})
                run = g("run")
                p_fix, p_ref = progress(variants[v], "fix_%s_run" % f), progress(variants[v], "pddtFoam_run")
                same = "-" if p_fix is None or p_ref is None else ("same" if abs(p_fix - p_ref) <= 1e-6 * max(abs(p_ref), 1e-30) else "%.6g vs %.6g" % (p_fix, p_ref))
                md.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                    v, f, g("build").get("rc", "-"), g("help").get("rc", "-"),
                    valgrind_errors(variants[v], "fix_%s_valgrind" % f) if "fix_%s_valgrind" % f in data[v] else "-",
                    "%s/%s" % (run.get("rc", "-"), run.get("end", "-")) if run else "-", same))

    md += ["", "### Verdict (automatic, read with care)", ""]
    bad = [v for v, r in facts.items() if r["rc"] not in ("0", "-")]
    good = [v for v, r in facts.items() if r["rc"] == "0"]
    withdup = [v for v, r in facts.items() if r["dup"] > 0]
    word_x86 = [v for v, r in facts.items() if r["word"] and r["arch"] == "x86_64"]
    if withdup:
        md.append("* Symbols are defined in both the stock and the ddtFoam copies of the thermo libraries in: %s "
                  "(hypothesis precondition holds)." % ", ".join(withdup))
    if word_x86 and good:
        md.append("* valgrind sees the same `Foam::word::~word()` double destruction on x86_64 in %s, "
                  "even where the exit code is 0 (%s): the bug is in ddtFoam's library layout, and old glibc only "
                  "hides it." % (", ".join(word_x86), ", ".join(g for g in good if g in word_x86) or "none"))
    elif bad and good and not word_x86:
        md.append("* Crashes only on: %s; clean on: %s, and valgrind is clean on x86_64 -> look at platform/compiler "
                  "(see the differences below)." % (", ".join(bad), ", ".join(good)))
    relaxed = [v for v, r in facts.items() if r["rc"] not in ("0", "-") and r["rc0"] == "0"]
    if relaxed:
        md.append("* With MALLOC_CHECK_=0 the exit code becomes 0 in: %s (glibc's heap check is what aborts)."
                  % ", ".join(relaxed))
    ok_fix = sorted(set((f) for v in names for f in fixes
                        if data[v].get("fix_%s_help" % f, {}).get("rc") == "0"
                        and data[v].get("fix_%s_run" % f, {}).get("rc") == "0"))
    if ok_fix:
        md.append("* Fixes that remove the abort (help and run exit 0): %s. Check the `progress` column - it must "
                  "say `same`." % ", ".join(ok_fix))
    elif fixes:
        md.append("* No candidate fix removed the abort; see the fix build logs and valgrind output.")
    return md + [""]


def report(variants):
    names = list(variants)
    data = {v: results(variants[v]) for v in names}
    tests = []
    for v in names:
        for t in data[v][1]:
            if t not in tests:
                tests.append(t)
    md = ["# easyddt debug comparison", ""]
    md += diagnosis(variants)
    md += ["Cell = exit code / whether the log reached `End`. Exit 134 = abort (SIGABRT).", ""]
    archs = {v: arch_of(variants[v]) for v in names}
    md.append("| test | " + " | ".join("%s (%s)" % (v, archs[v]) for v in names) + " | |")
    md.append("|---|" + "---|" * (len(names) + 1))
    for t in tests:
        cells = [cell(data[v][0].get(t)) for v in names]
        flag = "**differs**" if len(set(cells)) > 1 else ""
        md.append("| %s | %s | %s |" % (t, " | ".join(cells), flag))

    vals = {v: solver_values(variants[v]) for v in names}
    md += ["", "## Same case, last time step (physics check across images)", ""]
    md.append("| quantity | " + " | ".join(names) + " | max rel. diff vs `%s` |" % names[0])
    md.append("|---|" + "---|" * (len(names) + 1))
    for q in vals[names[0]]:
        cells = []
        for v in names:
            x = vals[v].get(q)
            cells.append("-" if x is None else ", ".join("%.6g" % y for y in x))
        diffs = [rel_diff(vals[names[0]].get(q), vals[v].get(q)) for v in names[1:]]
        diffs = [d for d in diffs if d is not None]
        md.append("| %s | %s | %s |" % (q, " | ".join(cells), "%.2e" % max(diffs) if diffs else "-"))

    md += ["", "## First crash line per test", ""]
    for t in tests:
        sigs = {v: data[v][0].get(t, {}).get("sig", "") for v in names}
        if any(sigs.values()):
            md.append("* `%s`" % t)
            for v in names:
                if sigs[v]:
                    md.append("    * %s: `%s`" % (v, sigs[v]))

    exits = [(t, [data[v][0].get(t, {}).get("rc") for v in names]) for t in tests if t.startswith("help_")]
    md += ["", "## Reading the table", ""]
    for t, rcs in exits:
        if any(r not in (None, "0") for r in rcs):
            md.append("* `%s` fails in: %s" % (t, ", ".join(v for v, r in zip(names, rcs) if r not in (None, "0"))))
    md.append("* If the `help_*` tests crash too, the abort happens in OpenFOAM's start-up/exit code, "
              "independent of the case. If only `pddtFoam_run` crashes, look at the solver run.")
    arch_set = sorted(set(archs.values()))
    if len(arch_set) > 1:
        md.append("* Architectures compared: %s. A test that fails only on one architecture points at the "
                  "platform (compiler/ABI/libc); one that fails on all of them is in ddtFoam itself." % ", ".join(arch_set))
    md.append("* A variant that passes where the others fail points at the changed build option "
              "(strip, -O level, signed char) or at the slim runtime image.")

    md += ["", "## Backtraces (gdb)", ""]
    for v in names:
        for t in ("gdb_help", "gdb_run"):
            bt = backtrace(read(os.path.join(variants[v], t + ".log")))
            if bt:
                md += ["### %s / %s" % (v, t), "```", bt, "```"]

    md += ["", "## First valgrind error", ""]
    for v in names:
        for t in ("valgrind_help", "valgrind_run"):
            blk = first_block(read(os.path.join(variants[v], t + ".log")), r"Invalid|uninitialised|Mismatched|Process terminating")
            if blk:
                md += ["### %s / %s" % (v, t), "```", blk, "```"]

    md += ["", "## Differences against `%s`" % names[0], ""]
    base = names[0]
    for v in names[1:]:
        for fname, title in (("ldd_pddtFoam.txt", "shared libraries"), ("sysinfo.log", "system info / binaries")):
            only_a, only_b = diff_lines(read(os.path.join(variants[base], fname)), read(os.path.join(variants[v], fname)))
            if only_a or only_b:
                md.append("### %s vs %s: %s" % (base, v, title))
                md.append("```")
                md += ["- " + x for x in only_a[:40]] + ["+ " + x for x in only_b[:40]]
                md.append("```")
    return "\n".join(md) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("artifacts")
    ap.add_argument("--md", help="also write the report to this file")
    a = ap.parse_args()
    variants = load_variants(a.artifacts)
    if not variants:
        sys.exit("no results.tsv found under " + a.artifacts)
    text = report(variants)
    print(text)
    if a.md:
        with open(a.md, "w") as fh:
            fh.write(text)


if __name__ == "__main__":
    main()
