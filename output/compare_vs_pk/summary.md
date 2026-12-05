# Comparison against `pk` (113 queries)

Speedup = `pk` time / configuration time (above 1 = faster). Improved/regressed: speedup beyond ±10%. `*` = at least one timeout, counted as the timeout value (the time is a lower bound).

| configuration | total (s) | speedup (total) | speedup (geomean) | improved | unchanged | regressed | timeouts | indexes | failed | size | build (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 20261204-170829_claude-cli_claude-sonnet-5-5_exact_b20 | 167.8 | 5.57 | 5.16 | 87 | 1 | 25 | 0 | 19 | 0 | 2.2 GB | 43 |
| fkindexes | 227.0 | 4.12 | 3.51 | 83 | 2 | 28 | 0 | 23 | 0 | 1.6 GB | 36 |
| pk | 935.1* | 1.00 | 1.00 | 0 | 113 | 0 | 1 | 0 | 0 | 0 B | 0 |

## Largest changes per configuration

- **20261204-170829_claude-cli_claude-sonnet-5-5_exact_b20**: best 29a x2921.13, 6c x660.18, 27c x604.11, 28a x554.17, 29b x298.45; worst 18a x0.10, 10c x0.13, 17d x0.20, 17f x0.21, 17c x0.21
- **fkindexes**: best 29a x4601.23, 27c x2266.85, 28a x491.19, 29b x399.82, 29c x254.32; worst 10c x0.12, 17d x0.18, 6d x0.20, 17c x0.21, 30c x0.21
