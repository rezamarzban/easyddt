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


def report(variants):
    names = list(variants)
    data = {v: results(variants[v]) for v in names}
    tests = []
    for v in names:
        for t in data[v][1]:
            if t not in tests:
                tests.append(t)
    md = ["# easyddt debug comparison", "",
          "Cell = exit code / whether the log reached `End`. Exit 134 = abort (SIGABRT).", ""]
    md.append("| test | " + " | ".join(names) + " | |")
    md.append("|---|" + "---|" * (len(names) + 1))
    for t in tests:
        cells = [cell(data[v][0].get(t)) for v in names]
        flag = "**differs**" if len(set(cells)) > 1 else ""
        md.append("| %s | %s | %s |" % (t, " | ".join(cells), flag))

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
