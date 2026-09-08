# rpclat-probe

`rpclat` sends `eth_blockNumber` to every endpoint listed in a file, times each
call, and reports the spread of block heights so a lagging backend is visible
next to its latency. Runs are appended to a local SQLite file.

## Quick start

```
python rpclat.py endpoints.txt --samples 5
```

`endpoints.txt` holds one endpoint per line, either a bare URL or a name and a URL:

```
local   http://127.0.0.1:8545
edge    https://rpc-eu.node.local
archive https://rpc-archive.node.local
```

Blank lines and lines starting with `#` are ignored.

## Flags

| flag | default | meaning |
| --- | --- | --- |
| `endpoints` | required | path to the endpoint list |
| `--samples` | `5` | calls per endpoint; must be at least 1 |
| `--timeout` | `3.0` | per-request timeout in seconds |
| `--db` | `rpclat.sqlite3` | SQLite file that receives one row per endpoint per run |
| `--json` | off | print the summary object instead of the table |
| `--history` | unset | print the last N stored rows and exit |

## Output

```
endpoint            ok   median      min      max        block   lag
----------------------------------------------------------------------
local              5/5     4.12     3.80     6.10     21634879     0
edge               4/5    88.40    71.20   120.55     21634878     1
archive            0/5        -        -        -            -     -
```

`median`, `min`, and `max` are milliseconds over successful calls only.
`block` is the highest block reported during the run, and `lag` is the gap
between that value and the freshest block seen across all endpoints.

## Exit codes

| code | meaning |
| --- | --- |
| `0` | every endpoint answered at least once |
| `1` | one or more endpoints failed every sample |
| `2` | bad arguments, unreadable endpoint file, or invalid sample count |

## Stored history

Every run writes one row per endpoint, so drift is easy to query later:

```
sqlite3 rpclat.sqlite3 "select recorded_at, endpoint, median_ms, block from runs order by id desc limit 10"
```

## Tests

```
python -m unittest discover -s tests
```

The suite mocks the transport, so no network access is required.
