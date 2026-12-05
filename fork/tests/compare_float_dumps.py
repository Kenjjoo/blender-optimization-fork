# Compares two value dumps written by the hair benchmarks (the .bin file next to the result).
#
#   blender -b --factory-startup --python fork/tests/compare_float_dumps.py -- <a.bin> <b.bin>
#   (or any Python 3: python compare_float_dumps.py <a.bin> <b.bin>)
#
# For every recorded case it prints how many values differ and the largest difference. Use it
# where the stock build is not bit-reproducible between runs: compare stock against stock to
# learn the size of that run-to-run difference, then stock against the fork.
import math
import struct
import sys


def load(path):
    records = {}
    with open(path, "rb") as f:
        data = f.read()
    offset = 0
    while offset < len(data):
        name_len, count = struct.unpack_from("ii", data, offset)
        offset += 8
        name = data[offset:offset + name_len].decode()
        offset += name_len
        records[name] = struct.unpack_from("%df" % count, data, offset)
        offset += count * 4
    return records


def main(path_a, path_b):
    a = load(path_a)
    b = load(path_b)
    worst = 0.0
    total_differing = 0
    for name in a:
        if name not in b or len(a[name]) != len(b[name]):
            print("%-40s MISSING OR DIFFERENT SIZE" % name)
            worst = float("inf")
            continue
        differing = 0
        largest = 0.0
        for x, y in zip(a[name], b[name]):
            if x != y and not (math.isnan(x) and math.isnan(y)):
                differing += 1
                largest = max(largest, abs(x - y))
        total_differing += differing
        worst = max(worst, largest)
        print("%-40s values=%d differing=%d largest_difference=%.3g" % (
            name, len(a[name]), differing, largest))
    print("TOTAL differing=%d largest_difference=%.3g" % (total_differing, worst))


if __name__ == "__main__":
    main(sys.argv[-2], sys.argv[-1])
