# Vivit Energy Portal RGC

Independent historical-energy version, based on Vivit Energy Portal 2.1.15.
Fork release: **2.2.0**. Existing entity unique IDs, statistics IDs, the
`repsol_vivit` domain and account configuration are preserved.

Original project: [danielmigueltejedor/vivit-energy-ha](https://github.com/danielmigueltejedor/vivit-energy-ha).
The original MIT license, attribution, tests and quality policies are retained.
See [the original README](README.upstream.md) for the account setup and original
integration features. This project is unofficial and is not affiliated with Repsol.

## Update ownership

Install releases from [RubenGarciaCaceres/vivit-energy-ha](https://github.com/RubenGarciaCaceres/vivit-energy-ha)
and point the Home Assistant integration manager to this repository. Do not remove the
configured Repsol account to change code-update ownership. Switching to this fork
must keep the same domain and all existing entity and statistic identifiers.

Automatic updates of the original project should remain disabled until that
switch is complete. A local Git commit alone does not protect the installation
from an update installed through the original repository.

## Energy data

- Imports the last 30 provider-dated days on first successful synchronization.
- Refreshes every six hours and re-reads the latest seven provider-dated days for corrections.
- Uses the source date from Repsol, not the current date minus an assumed delay.
- Imports hourly kWh and hourly variable EUR costs into two external statistics.
- Variable costs include the provider's variable taxes. Fixed power, rental and
  service costs are not added again to the variable-cost statistic.
- Adds period dates, daily summaries, import status, import timestamps and a
  reconciliation difference between hourly and daily provider values.

The Energy dashboard statistics are named **Repsol Vivit — Consumo de red** and
**Repsol Vivit — Coste variable de red**. Their IDs use the config-entry ID, not
customer or contract identifiers. The original delayed accumulated sensor is
not reclassified as a receipt-time total-increasing meter.

Europe/Madrid dates are converted to UTC hours, including daylight-saving days.
Missing, invalid or incomplete hourly days are rejected. Existing readings are
retained on failure; no missing reading becomes a zero. Provider rounding
differences are exposed, not redistributed between hours. A persistent cache
retains the fixed origin of cumulative sums so repeated imports and billing
resets cannot double count. If the cache is missing but statistics exist, the
import stops rather than resetting existing sums.

## Validation and maintenance

Run `python3 -m unittest discover -s tests -v`. Tests cover parsing, both DST
transitions, invalid readings, missing hours, corrections, repeated imports,
billing boundaries, restart persistence and provider failures.

Update this fork by fetching the `upstream` remote, reviewing changes on a branch,
and running all checks before publishing a new numbered fork release. Configure
the required `quality` check on the fork's default branch. The repository has an
MIT-licensed upstream history rather than a disconnected source-code snapshot.
Keep provider credentials in Home Assistant; do not copy them into this checkout.

The installed initial local extension identifies itself as `2.1.15+energy.1`.
The fork release is `2.2.0`; its code must be installed as a controlled
update after the repository switch, not by reinstalling the Repsol account.

Before installation a restricted backup of the original integration and Energy
preferences is saved under `/config/.integration-backups/`. Historical caches
are managed by Home Assistant's Store API under `.storage/repsol_vivit.history.*`.
Source rollback alone does not remove previously imported external statistics.
