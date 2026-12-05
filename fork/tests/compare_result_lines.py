# Compare line-based test results of the fork with those of the stock build, allowing for
# results the stock build does not reproduce itself.
#
#   python fork/tests/compare_result_lines.py --stock <a.txt> <b.txt> ... --fork <c.txt> ...
#
# Each file has one result per line, in the same order. A few results of the stock build are not
# reproducible: an irregular mesh (n-gons, loose edges) now and then gives a different hash for a
# single evaluation. So the stock build is run several times. A fork result passes when it is
# equal to the result of at least one stock run for that line. Lines on which the stock runs
# disagree with each other are listed, so it stays visible how many there are.
import sys

args = sys.argv[1:]
stock_files = args[args.index("--stock") + 1:args.index("--fork")]
fork_files = args[args.index("--fork") + 1:]


def read(path):
    with open(path) as f:
        return f.read().splitlines()


stock = [read(path) for path in stock_files]
fork = [read(path) for path in fork_files]
count = len(stock[0])
if any(len(lines) != count for lines in stock + fork):
    print("FAILED: the files have different numbers of lines")
    sys.exit(1)

unstable = [i for i in range(count) if len({lines[i] for lines in stock}) > 1]
failed = []
for path, lines in zip(fork_files, fork):
    for i in range(count):
        if lines[i] not in {s[i] for s in stock}:
            failed.append((path, i))

print("lines=%d stock_runs=%d fork_runs=%d" % (count, len(stock), len(fork)))
print("lines the stock build does not reproduce: %d" % len(unstable))
for i in unstable:
    print("   %s" % stock[0][i][:60])
print("fork results not matching any stock run: %d" % len(failed))
for path, i in failed:
    print("   %s: %s" % (path, fork[0][i][:60]))
print("OK" if not failed else "FAILED")
sys.exit(1 if failed else 0)
