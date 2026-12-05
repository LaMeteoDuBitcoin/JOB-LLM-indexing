# Comparison against `fkindexes` (113 queries)

Speedup = `fkindexes` time / configuration time (above 1 = faster). Improved/regressed: speedup beyond ±10%. `*` = at least one timeout, counted as the timeout value (the time is a lower bound).

| configuration | total (s) | speedup (total) | speedup (geomean) | improved | unchanged | regressed | timeouts | indexes | failed | size | build (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 20261204-170829_claude-cli_claude-sonnet-5-5_exact_b20 | 167.8 | 1.35 | 1.47 | 67 | 30 | 16 | 0 | 19 | 0 | 2.2 GB | 43 |
| fkindexes | 227.0 | 1.00 | 1.00 | 0 | 113 | 0 | 0 | 23 | 0 | 1.6 GB | 36 |
| pk | 935.1* | 0.24 | 0.28 | 28 | 2 | 83 | 1 | 0 | 0 | 0 B | 0 |

## Largest changes per configuration

- **20261204-170829_claude-cli_claude-sonnet-5-5_exact_b20**: best 26c x34.68, 26a x32.46, 1b x29.67, 1d x20.69, 12b x12.43; worst 29c x0.15, 18a x0.26, 27c x0.27, 19c x0.28, 31c x0.54
- **pk**: best 10c x8.63, 17d x5.65, 6d x5.05, 17c x4.87, 30c x4.72; worst 29a x0.00, 27c x0.00, 28a x0.00, 29b x0.00, 29c x0.00
