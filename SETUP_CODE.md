# Datalog setup codes

**VAE Diagwerk for BMW** (cars) and **VAE Diagwerk for BMW Motorrad** record live values in their **Datalog** tab: the
values a person picks, from the modules of their vehicle, a row at a time into a CSV file. A **setup code** picks them
for the person: a short code like `MDH4-E000-0F76-6332-7C1` that they enter in the app (**Datalog › Setup code ›
Enter a code › Pick these values**). The app then picks those values, the phone's clock or GPS position if the code
asks, and the save interval, and says by name what it picked.

A code names each value by a number that never changes its meaning, not by its place on a list. So a code keeps
working when the app is updated, and it works on any vehicle that has its values: a code for a car's engine speed and
boost pressure picks them on another car too, even where that car's engine software keeps them on other DIDs.

This page is for an AI assistant helping someone with a vehicle: how to choose values from a health report and give
the person a setup code for them. The health report's JSON (**Health report › Export › JSON**) lists what the vehicle
can record in its `datalog` section; [GUIDE.md](GUIDE.md) describes the rest of the file.

## When to offer one

When live values would answer the question better than the fault memory can: a boost or fuel complaint, a temperature
that runs high, a fault that only shows under load, checking a repair. Say which values you picked and why, what to do
while recording (a third-gear pull from 2,000 rpm, a 20-minute ride, idle until the fan runs), and give the code.

- **Pick few values.** A module answers its values one after another, so every value picked on a module makes its
  rows slower. Four to ten values a module keeps a row every 100 to 250 ms; dozens make it seconds.
- **Prefer named signals** (a car's values marked `*`, which its module's `signals` names; every Motorrad value is
  one). They are what people log most, they make the code shorter, and they fit other vehicles.
- **Pick from this vehicle's report.** It says what this vehicle has. A value the vehicle lacks is left out when the
  code is entered (the app says which); it never picks something else.
- **Don't promise a value answers.** Many values change only with the engine running, and a module may refuse a value
  in its current state. The app drops those from the log and says so.
- **Units are metric** in the log, whatever the person's display units.

## What the report gives

```
datalog {
  about
  setupCode   { version, app, guide }   version: 2, the format on this page; app: "C" (car) or "M" (Motorrad)
  intervalsMs [100, 150, 200, … 30000]  the save intervals a code can name
  signals     ["engine_speed", …]        the named signals: a signal's number is its place here (from 0)
  modules[]   { name, address, signals, values[] }
}
```

`address` is the module's diagnostic address as hex text (`"0x12"`). Each of `values` is one line.

**Car reports** (`app` `"C"`): a line is the value's DID, a `*` for a common one, its name and unit, or, for a value
made of several readings, those readings after a colon (the first eight, and how many more). Picking such a value
records all its readings. A module's `signals` names its common values the way a code does, with the DID that carries
each (`"engine_speed": "4807"`); one DID can carry two signals.

```
4807* Engine speed (rpm)
4AB0* Boost pressure, target (hPa)
4000 Engine measured values: Lambda controller 1; Lambda controller 2; Vehicle speed (km/h); …; and 16 more
```

Match a line with `^([0-9A-F]{4})(\*?) (.*)$`. The common values come first, then the rest, each in DID order.

**Motorrad reports** (`app` `"M"`): a line is the value's signal id, its name and its unit, or its readings after a
colon. Match it with `^([a-z][a-z0-9_]*) (.*)$`.

```
engine_speed Engine speed (rpm)
wheel_speeds Wheel speeds: front (km/h); rear (km/h)
```

A report without a `datalog` section, or with a `setupCode.version` other than 2, comes from an older app version:
ask for a report from an updated app, or tell the person which values to pick by name (each module's card in the
Datalog tab lists them).

## Making the code

**Run the reference implementation**, [`tools/setup_code.py`](tools/setup_code.py) (Python 3.8 or later, standard
library only; raw file at
`https://raw.githubusercontent.com/vandelayautollc/diagwerk-health-report/main/tools/setup_code.py`):

```
python3 setup_code.py encode report.json DME:engine_speed DME:boost_pressure EGS:trans_oil_temp --time --interval 250
python3 setup_code.py encode report.json DME:4000
python3 setup_code.py decode report.json MDH4-E000-0F76-6332-7C1
```

A value is its module (name, or address: `0x12`, `12`) and either a named signal (`engine_speed`) or, in a car report,
a DID (`4807`). A DID that carries named signals is written as those signals, so the code fits other cars too; any
other DID is written as itself. `--time` adds the phone's clock (UTC), `--gps` its position, `--interval MS` a row every
MS milliseconds (one of `intervalsMs`; left out, the app saves rows as often as the picks allow). `decode` lists what a
code picks: run it on your code before you give it.

If you can only run code you write, this is the whole encoder; check it against the [test vectors](#test-vectors)
before using it:

```python
import binascii, math

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
KINDS = (("S", 128), ("D", 65536), ("M", 256))  # signal, DID, MHD value: how many numbers each holds
INTERVALS_MS = [100, 150, 200, 250, 300, 400, 500, 750, 1000, 1500, 2000, 3000, 5000, 10000, 15000, 20000, 30000]

def setup_code(app, values, time=False, gps=False, interval_ms=None):
    """app "C" or "M"; values: {(address, kind, number)}, e.g. {(0x12, "S", 0)} for a module 0x12's engine_speed
    (its place in the report's signals), {(0x12, "D", 0x4000)} for a car's DID 4000. Returns the code."""
    bits = []
    def put(value, width):
        bits.extend((value >> i) & 1 for i in range(width - 1, -1, -1))
    def gamma(n):  # Elias gamma, n >= 1
        put(0, n.bit_length() - 1)
        put(n, n.bit_length())
    put(int(time), 1)
    put(int(gps), 1)
    if interval_ms is None:
        put(0, 1)
    else:
        put(1, 1)
        put(INTERVALS_MS.index(interval_ms), 5)
    modules = sorted({a for a, _, _ in values})
    gamma(len(modules) + 1)
    for a in modules:
        put(a, 8)
        for kind, n in KINDS:
            numbers = sorted(x for b, k, x in values if b == a and k == kind)
            gamma(len(numbers) + 1)
            if numbers:
                rank = sum(math.comb(p, i + 1) for i, p in enumerate(numbers))
                put(rank, (math.comb(n, len(numbers)) - 1).bit_length())
    order = "SDM"
    text = "-".join(["DW%s2" % app] +
                    ["%02X%s%s" % (a, k, "%04X" % x if k == "D" else x)
                     for a, k, x in sorted(values, key=lambda v: (v[0], order.index(v[1]), v[2]))] +
                    (["TIME"] if time else []) + (["GPS"] if gps else []) +
                    (["%dMS" % interval_ms] if interval_ms is not None else []))
    put(binascii.crc_hqx(text.encode("ascii"), 0xFFFF) & 0x3FF, 10)
    bits += [0] * (-len(bits) % 5)
    s = "".join(ALPHABET[int("".join(map(str, bits[i:i + 5])), 2)] for i in range(0, len(bits), 5))
    return "-".join(s[i:i + 4] for i in range(0, len(s), 4))
```

To turn a car pick into values: a named signal is `(address, "S", its place in signals)`; a DID is every named signal
the module's `signals` gives that DID, or `(address, "D", int(did, 16))` when none does. A Motorrad pick is always
`(address, "S", its place in signals)`. `app` is `datalog.setupCode.app`.

**Don't work a code out by hand** or guess one. The check makes the app refuse it. If you can't run code, give the
values by name.

In the demo car's report ([`examples/demo-car-report.json`](examples/demo-car-report.json)), the DME's engine speed
alone is `114G-1XSG`. The DME's charging pressure (`4205`, which carries `boost_pressure`), engine speed, accelerator
pedal position, boost target, intake manifold pressure and charge air temperature, the EGS's engine torque and
transmission oil temperature, the phone's time and a row every 250 ms come to `MDH4-E000-0F76-6332-7C1`. In the demo
motorcycle's report ([`examples/demo-report.json`](examples/demo-report.json)), the engine's engine speed and throttle,
the ABS's lean angle, the phone's time and a row every 100 ms come to `M1H4-R01S-98BT-V8`.

## Giving it to the person

Give the code on its own line, as the app writes it (groups of four with dashes; case and dashes don't matter to the
app). Tell them where it goes: **Datalog › Setup code › Enter a code › Pick these values**. The code replaces what
they had picked. The app then lists what it picked; ask them to check it matches what you meant.

What the app may say:

- **"That isn't a setup code. Check it for typos."** The code was mistyped (or is the other app's code). Ask them to
  retype or paste it.
- **"Not on this car (2): …"** or **"Not on this motorcycle"**: the vehicle has no such values (another model's
  values, or a module it lacks). The rest were picked.
- **"… came from a newer version of the app. Update the app to pick them."** The code names values this app version
  doesn't know yet.

## The format, version 2

For anyone writing their own encoder or decoder. The bits, most significant first:

| Bits | What |
| --- | --- |
| 1 | The phone's time (TIME) |
| 1 | The phone's GPS position (GPS) |
| 1 | An interval is set |
| 5 | If set: its place in the intervals (0-based) |
| γ | The number of modules plus one |
| per module, ascending address: | |
| 8 | The module's address |
| per kind (signals, DIDs, MHD values): | |
| γ | The number of values of that kind plus one |
| w | If any: the rank of their numbers, in w = bit length of C(n, k) − 1 bits (n the kind's range, k the values; 0 bits when C(n, k) = 1) |
| 10 | The check |
| 0–4 | Zero bits up to a whole symbol |

- **Kinds.** A value is a number of one of three kinds, each with a fixed range n:
  - **signals** (`S`, n = 128): a named signal's place in the app's list (`signals` in the report).
  - **DIDs** (`D`, n = 65,536): a car value no named signal covers, by its 16-bit DID.
  - **MHD values** (`M`, n = 256): a car value read from the engine's RAM, as the MHD tuning software logs it, by the
    number of its name. The app offers these only once it has found MHD on the car, so they are never in a report; a
    code copied from the app may have them.

  Every module of the code writes all three kinds, an empty one as a single `1` bit.
- **The numbers never change.** The apps' lists of signals and of MHD values only grow: a new one is added at the
  end, and none is ever reordered, renamed or taken back. Because the width of a rank depends only on the kind's fixed
  range, adding values to an app never changes a code. A newer app's number past the end of an older app's list is
  reported as "came from a newer version of the app".
- **γ** is the Elias gamma code of n ≥ 1: as many `0` bits as n has bits less one, then n in binary.
- **The rank** of numbers x₁ < x₂ < … < xₖ is ∑ C(xᵢ, i), i from 1 to k: the combinatorial number system (colex
  order). It is below C(n, k).
- **The intervals** are, by place: `[100, 150, 200, 250, 300, 400, 500, 750, 1000, 1500, 2000, 3000, 5000, 10000,
  15000, 20000, 30000]` ms. A new interval is added at the end. An app whose slider lacks a code's interval takes its
  next longer one.
- **The check** is the low 10 bits of the CRC-16/CCITT-FALSE (polynomial 0x1021, initial value 0xFFFF, no reflection;
  Python's `binascii.crc_hqx(data, 0xFFFF)`) of the setup as ASCII text: `DW`, the app (`C` or `M`) and the version
  (`2`); each value as its module's address in two hex digits, its kind's letter and its number (a DID as four hex
  digits, the others in decimal), in order of address, then kind (S, D, M), then number; `TIME`; `GPS`; the interval in
  ms followed by `MS`; joined by dashes: `DWC2-12S0-12S7-12S8-18S0-TIME-250MS`. The code itself names neither the app
  nor the version; the check does, so a code of the other app is refused (all but about 1 in 1,000), as is all but
  about 1 in 2,000 mistyped codes.
- **Symbols.** Crockford's base32 (`0123456789ABCDEFGHJKMNPQRSTVWXYZ`), five bits each, in groups of four joined by
  `-`. Reading, ignore case, spaces and dashes; read `O` as `0` and `I` or `L` as `1`.
- **Reading** needs no report: a code says its values by number. It is refused when its module addresses aren't
  ascending, a count is past its kind's range, a rank is past C(n, k), a module it names has no values, it names
  nothing at all, an interval's place is past the list, it has five or more bits, or any `1` bit, after the check, or
  its check doesn't match.

### Test vectors

| App | Values | Check text | Code |
| --- | --- | --- | --- |
| C | 0x12 signal 0 | `DWC2-12S0` | `114G-1XSG` |
| C | 0x12 signals 0, 7, 8; 0x18 signal 0; TIME; 250 ms | `DWC2-12S0-12S7-12S8-18S0-TIME-250MS` | `MDH4-8009-Q310-3FM` |
| C | 0x12 signal 13, DIDs 4000 and 4826, MHD value 2; 0x18 DID D027; GPS | `DWC2-12S13-12D4000-12D4826-12M2-18DD027-GPS` | `9H4G-TRMA-PEQX-0465-D09X-7M` |
| C | TIME, GPS; 1000 ms | `DWC2-TIME-GPS-1000MS` | `X2HP` |
| M | 0x12 signals 0 and 2; 0x29 signal 9; TIME; 100 ms | `DWM2-12S0-12S2-29S9-TIME-100MS` | `M1H4-R01S-989W-1R` |

`python3 tools/setup_code.py test` checks the reference implementation against them. The apps' own tests hold the
same vectors.
