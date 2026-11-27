#!/usr/bin/env python3
"""Datalog setup codes, version 2: the reference implementation of SETUP_CODE.md.

A setup code tells the Datalog tab of VAE Diagwerk for BMW (app "C") or VAE Diagwerk for BMW Motorrad (app "M") which
values to record. It names values by numbers that keep their meaning (a named signal's, a DID, an MHD value's), so it
reads the same on every vehicle and app version; the app then picks what the vehicle has. Python 3.8 or later,
standard library only.

  python3 setup_code.py encode REPORT.json VALUE... [--time] [--gps] [--interval MS]
      VALUE is a module and a value: DME:engine_speed (a named signal), DME:4807 (a car DID), 0x12:4807 or 12:4807.
      The report is the vehicle's health report (JSON export); its `datalog` section says what each module has.
      Prints the code.
  python3 setup_code.py decode [REPORT.json] CODE
      Prints what the code picks: by name when a report is given, else by number (for either app).
  python3 setup_code.py test
      Checks this file against the test vectors in SETUP_CODE.md.

Or import it: encode(app, values, time=False, gps=False, interval_ms=None) and decode(app, code), where `values` is a
set of (address, kind, number) with kind "S" (signal), "D" (DID) or "M" (MHD value); and picks(report, texts), which
turns "DME:engine_speed" or "DME:4807" into such values with a report's help.
"""
import binascii
import json
import math
import re
import sys

VERSION = 2
APPS = {"C": "VAE Diagwerk for BMW", "M": "VAE Diagwerk for BMW Motorrad"}
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford's base32: no I, L, O, U
CHECK_BITS = 10
ADDRESS_BITS = 8
INTERVAL_BITS = 5
# The kinds of value, in the order a module's values are written, with how many numbers each holds.
KINDS = (("S", 128), ("D", 65536), ("M", 256))
UNIVERSE = dict(KINDS)
# The save intervals a code can name, by place. Fixed: new ones are added at the end, never in between.
INTERVALS_MS = [100, 150, 200, 250, 300, 400, 500, 750, 1000, 1500, 2000, 3000, 5000, 10000, 15000, 20000, 30000]
CAR_LINE = re.compile(r"^([0-9A-F]{4})(\*?) (.*)$")
MOTO_LINE = re.compile(r"^([a-z][a-z0-9_]*) (.*)$")


class SetupCodeError(ValueError):
    pass


# ---- Bits ----

class Writer:
    def __init__(self):
        self.bits = []

    def put(self, value, width):
        for i in range(width - 1, -1, -1):
            self.bits.append((value >> i) & 1)

    def gamma(self, n):
        """Elias gamma: one zero less than n (1 or more) has bits, then n."""
        length = n.bit_length()
        self.put(0, length - 1)
        self.put(n, length)

    def symbols(self):
        bits = self.bits + [0] * (-len(self.bits) % 5)
        return "".join(ALPHABET[int("".join(map(str, bits[i:i + 5])), 2)] for i in range(0, len(bits), 5))


class NotACode(Exception):
    pass


class Reader:
    def __init__(self, bits):
        self.bits = bits
        self.at = 0

    @property
    def left(self):
        return len(self.bits) - self.at

    def get(self, width):
        if width > self.left:
            raise NotACode()
        v = 0
        for _ in range(width):
            v = (v << 1) | self.bits[self.at]
            self.at += 1
        return v

    def gamma(self):
        zeros = 0
        while self.get(1) == 0:
            zeros += 1
            if zeros > 24:
                raise NotACode()
        return (1 << zeros) | self.get(zeros)


def rank_width(n, k):
    """Bits a rank of k picked of n takes: enough for C(n, k) - 1; none when there is one way."""
    c = math.comb(n, k)
    return (c - 1).bit_length() if c > 0 else 0


def rank(numbers):
    """The colex rank of the numbers (0-based): the sum of C(n_i, i + 1), ascending."""
    return sum(math.comb(p, i + 1) for i, p in enumerate(sorted(numbers)))


def unrank(r, k, n):
    """The k numbers below n of rank r, ascending; None when r is past the last."""
    if r >= math.comb(n, k):
        return None
    out, top = [], n
    for i in range(k, 0, -1):
        lo, hi = i - 1, top - 1
        while lo < hi:  # the largest c below top with C(c, i) <= r
            mid = (lo + hi + 1) // 2
            if math.comb(mid, i) <= r:
                lo = mid
            else:
                hi = mid - 1
        out.append(lo)
        r -= math.comb(lo, i)
        top = lo
    return out[::-1]


# ---- The code ----

def value_text(address, kind, number):
    """A value as the check's text names it: "12S3", "12D4AB0", "12M17"."""
    return "%02X%s%s" % (address, kind, "%04X" % number if kind == "D" else str(number))


def canonical(app, values, time=False, gps=False, interval_ms=None):
    """"DWC2-12S0-12S3-12D4AB0-18S1-TIME-GPS-250MS": the text the check is taken over."""
    order = "SDM"
    parts = ["DW%s%d" % (app, VERSION)]
    parts += [value_text(*v) for v in sorted(set(values), key=lambda v: (v[0], order.index(v[1]), v[2]))]
    if time:
        parts.append("TIME")
    if gps:
        parts.append("GPS")
    if interval_ms is not None:
        parts.append("%dMS" % interval_ms)
    return "-".join(parts)


def check(text):
    """The low 10 bits of the CRC-16/CCITT-FALSE (polynomial 0x1021, from 0xFFFF) of the text in ASCII."""
    return binascii.crc_hqx(text.encode("ascii"), 0xFFFF) & ((1 << CHECK_BITS) - 1)


def encode(app, values, time=False, gps=False, interval_ms=None):
    """The code for a set of (address, kind, number) values, the phone's time and GPS, and an interval (or None)."""
    values = set(values)
    if app not in APPS:
        raise SetupCodeError("no app %r: C (car) or M (Motorrad)" % app)
    if not values and not time and not gps:
        raise SetupCodeError("nothing to pick")
    for a, kind, n in values:
        if not 0 <= a <= 0xFF or kind not in UNIVERSE or not 0 <= n < UNIVERSE[kind]:
            raise SetupCodeError("no value %r" % ((a, kind, n),))
    w = Writer()
    w.put(int(time), 1)
    w.put(int(gps), 1)
    if interval_ms is None:
        w.put(0, 1)
    else:
        if interval_ms not in INTERVALS_MS:
            raise SetupCodeError("%d ms isn't one of the intervals: %s" % (interval_ms, INTERVALS_MS))
        w.put(1, 1)
        w.put(INTERVALS_MS.index(interval_ms), INTERVAL_BITS)
    addresses = sorted({a for a, _, _ in values})
    w.gamma(len(addresses) + 1)
    for a in addresses:
        w.put(a, ADDRESS_BITS)
        for kind, universe in KINDS:
            numbers = sorted(n for va, vk, n in values if va == a and vk == kind)
            w.gamma(len(numbers) + 1)
            if numbers:
                w.put(rank(numbers), rank_width(universe, len(numbers)))
    w.put(check(canonical(app, values, time, gps, interval_ms)), CHECK_BITS)
    s = w.symbols()
    return "-".join(s[i:i + 4] for i in range(0, len(s), 4))


def decode(app, code):
    """{"values": [(address, kind, number)...], "time", "gps", "intervalMs"} for a code of app; None when it isn't one."""
    symbols = [{"O": "0", "I": "1", "L": "1"}.get(c, c) for c in code.upper() if not c.isspace() and c != "-"]
    if not symbols or any(c not in ALPHABET for c in symbols):
        return None
    bits = [(ALPHABET.index(c) >> i) & 1 for c in symbols for i in range(4, -1, -1)]
    try:
        return _decode(app, bits)
    except NotACode:
        return None


def _decode(app, bits):
    r = Reader(bits)
    time, gps = r.get(1) == 1, r.get(1) == 1
    interval = None
    if r.get(1) == 1:
        i = r.get(INTERVAL_BITS)
        if i >= len(INTERVALS_MS):
            return None
        interval = INTERVALS_MS[i]
    values, previous = set(), -1
    for _ in range(r.gamma() - 1):
        a = r.get(ADDRESS_BITS)
        if a <= previous:
            return None
        previous = a
        found = 0
        for kind, universe in KINDS:
            k = r.gamma() - 1
            if k > universe:
                return None
            if k == 0:
                continue
            if min(k, universe - k) > r.left:  # C(n, k) takes at least that many bits
                return None
            numbers = unrank(r.get(rank_width(universe, k)), k, universe)
            if numbers is None:
                return None
            values |= {(a, kind, n) for n in numbers}
            found += k
        if found == 0:
            return None
    want = r.get(CHECK_BITS)
    if r.left >= 5 or any(r.bits[r.at:]):
        return None
    if not values and not time and not gps:
        return None
    if check(canonical(app, values, time, gps, interval)) != want:
        return None
    return {"values": sorted(values, key=lambda v: (v[0], "SDM".index(v[1]), v[2])), "time": time, "gps": gps,
            "intervalMs": interval}


# ---- A report's values ----

def datalog_of(report):
    datalog = report.get("datalog")
    if not datalog:
        raise SetupCodeError("the report has no datalog section (exported by an older app version)")
    sc = datalog.get("setupCode", {})
    if sc.get("version") != VERSION or sc.get("app") not in APPS:
        raise SetupCodeError("the report lists its values for setup code version %r; this is version %d"
                             % (sc.get("version"), VERSION))
    return datalog


def module_of(datalog, text):
    """A module of the report given as its name ("DME"), "0x12" or "12"."""
    for m in datalog["modules"]:
        if text.upper() == m["name"].upper():
            return m
    try:
        a = int(text, 16)
    except ValueError:
        a = None
    for m in datalog["modules"]:
        if int(m["address"], 16) == a:
            return m
    raise SetupCodeError("no module %r in the report's datalog section" % text)


def picks(report, texts):
    """(app, values) for picks like "DME:engine_speed" or "DME:4807", checked against what the report's modules have.

    A car DID that carries named signals is written as those signals (the module's `signals`), so the code finds the
    same values on cars whose software has them on other DIDs; any other DID is written as itself."""
    datalog = report if "setupCode" in report else datalog_of(report)
    app = datalog["setupCode"]["app"]
    numbers = {s: i for i, s in enumerate(datalog["signals"])}
    values = set()
    for text in texts:
        module, _, name = text.partition(":")
        m = module_of(datalog, module)
        a = int(m["address"], 16)
        if app == "C":
            signals = m.get("signals", {})
            dids = {CAR_LINE.match(v).group(1) for v in m["values"]}
            if name in numbers:
                if name not in signals:
                    raise SetupCodeError("%s has no %s" % (m["name"], name))
                values.add((a, "S", numbers[name]))
            elif name.upper() in dids:
                carried = [s for s, did in signals.items() if did == name.upper()]
                values |= {(a, "S", numbers[s]) for s in carried} or {(a, "D", int(name, 16))}
            else:
                raise SetupCodeError("%s has no value %r: give a signal or a DID of its values" % (m["name"], name))
        else:
            have = {MOTO_LINE.match(v).group(1) for v in m["values"]}
            if name not in have:
                raise SetupCodeError("%s has no value %r: give one of its signals" % (m["name"], name))
            values.add((a, "S", numbers[name]))
    return app, values


def describe(report, setup):
    """The lines decode prints: each value by module and name when the report has it, else by number."""
    datalog = report["datalog"] if report else None
    out = []
    for a, kind, n in setup["values"]:
        m = None
        if datalog:
            m = next((x for x in datalog["modules"] if int(x["address"], 16) == a), None)
        where = "%s 0x%02X" % (m["name"], a) if m else "module 0x%02X" % a
        what = None
        if datalog and kind == "S" and n < len(datalog["signals"]):
            sig = datalog["signals"][n]
            what = sig
            if m and datalog["setupCode"]["app"] == "C" and sig in m.get("signals", {}):
                did = m["signals"][sig]
                what = next((v for v in m["values"] if v.startswith(did)), sig) + " [%s]" % sig
            elif m:
                what = next((v for v in m["values"] if v.split(" ")[0] == sig), sig)
        elif datalog and kind == "D" and m:
            what = next((v for v in m["values"] if v.startswith("%04X" % n)), None)
        if what is None:
            what = {"S": "signal %d", "D": "DID %04X", "M": "MHD value %d"}[kind] % n
            if datalog:
                what += " (not in this report)"
        out.append("%s %s" % (where, what))
    out.append("time: %s, GPS: %s, interval: %s" % (setup["time"], setup["gps"],
                                                   "%d ms" % setup["intervalMs"] if setup["intervalMs"] else
                                                   "as fast as the picks allow"))
    return out


# ---- Test vectors (SETUP_CODE.md; the app's SetupCodeTest holds the same) ----

VECTORS = [
    ("C", {(0x12, "S", 0)}, False, False, None, "114G-1XSG"),
    ("C", {(0x12, "S", 0), (0x12, "S", 7), (0x12, "S", 8), (0x18, "S", 0)}, True, False, 250, "MDH4-8009-Q310-3FM"),
    ("C", {(0x12, "S", 13), (0x12, "D", 0x4000), (0x12, "D", 0x4826), (0x12, "M", 2), (0x18, "D", 0xD027)},
     False, True, None, "9H4G-TRMA-PEQX-0465-D09X-7M"),
    ("C", set(), True, True, 1000, "X2HP"),
    ("M", {(0x12, "S", 0), (0x12, "S", 2), (0x29, "S", 9)}, True, False, 100, "M1H4-R01S-989W-1R"),
]


def _test():
    for app, values, time, gps, interval, want in VECTORS:
        got = encode(app, values, time, gps, interval)
        assert got == want, (values, got, want)
        back = decode(app, got.lower().replace("-", " "))
        assert back is not None and set(back["values"]) == values and (back["time"], back["gps"], back["intervalMs"]) \
            == (time, gps, interval), back
        other = "M" if app == "C" else "C"
        assert decode(other, got) is None, (app, got)  # the other app's check doesn't match
    # One symbol mistyped: refused but for about 1 in 1,000 (the 10-bit check; what doesn't parse is refused before it).
    tried = accepted = 0
    for app, *_, code in VECTORS:
        s = code.replace("-", "")
        for i in range(len(s)):
            for c in ALPHABET:
                if c != s[i]:
                    tried += 1
                    if decode(app, s[:i] + c + s[i + 1:]) is not None:
                        accepted += 1
    assert accepted * 100 < tried, (accepted, tried)
    print("ok: %d vectors; %d of %d one-symbol typos got through" % (len(VECTORS), accepted, tried))


def main(argv):
    if argv[:1] == ["test"]:
        _test()
        return 0
    if len(argv) >= 2 and argv[0] == "decode":
        report = None
        if argv[1].lower().endswith(".json"):
            with open(argv[1], encoding="utf-8") as f:
                report = json.load(f)
            code = " ".join(argv[2:])
            apps = [datalog_of(report)["setupCode"]["app"]]
        else:
            code = " ".join(argv[1:])
            apps = list(APPS)
        for app in apps:
            setup = decode(app, code)
            if setup:
                if not report:
                    print("a code of %s (app %s)" % (APPS[app], app))
                print("\n".join(describe(report, setup)))
                return 0
        raise SetupCodeError("that isn't a setup code%s: check it for typos" % (" of this app" if report else ""))
    if len(argv) >= 3 and argv[0] == "encode":
        with open(argv[1], encoding="utf-8") as f:
            report = json.load(f)
        texts, time, gps, interval = [], False, False, None
        args = iter(argv[2:])
        for arg in args:
            if arg == "--time":
                time = True
            elif arg == "--gps":
                gps = True
            elif arg == "--interval":
                interval = int(next(args))
            else:
                texts.append(arg)
        app, values = picks(report, texts)
        print(encode(app, values, time, gps, interval))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except SetupCodeError as e:
        print("setup code: %s" % e, file=sys.stderr)
        sys.exit(1)
