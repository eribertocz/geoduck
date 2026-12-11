# Frequently asked questions

## Which DuckDB version do I need?

DuckDB 1.5.4 or later (1.5.6 or 2.x recommended), installed in the QGIS Python. **? › Environment diagnostics**
checks it and tells you how to install it.

## Is GeoDuck free? {#support}

Yes, and it stays the same for everyone (GPL-2.0-or-later). If it helps your work, you can
[support it on GitHub Sponsors](https://github.com/sponsors/eribertocz); it is optional.

## How do I install DuckDB? {#install-duckdb}

GeoDuck never installs anything by itself. To install DuckDB once:

1. In QGIS, open **Plugins › Python Console**.
2. Paste this line and press Enter:

    ```
    !pip install --user --no-deps duckdb==2.0.0
    ```

3. Restart QGIS.

It installs only `duckdb`, for your user, and leaves the NumPy and PyArrow that come with QGIS untouched. On
Windows this works with the OSGeo4W and standalone installers. If it fails, **? › Environment diagnostics** shows
the reason; copy it and [report a problem](report-a-problem.md).

## Does my data leave my computer?

No. Everything runs inside QGIS. Only the spatial extension is downloaded the first time, from the official
repository.

## Can I use GeoDuck without internet?

Yes. Without the spatial extension installed, GeoDuck works the same, but without spatial functions. You can
install it from a file (see [Common errors](errors.md#spatial)).

## Where are my queries saved?

Wherever you save them with Ctrl+S (`.sql` files). GeoDuck also keeps recovery copies while you type.

## Can I open the same database from another program?

Yes, if all of them open it **Read only**. A program that opens it for writing locks it for the others.

## What happens to my layers when I close the session?

**Copy** layers stay as they are. **Connected** layers become "unavailable" and come back when you start
GeoDuck and open their database (or by themselves, when the project opens).

## What stays on my computer if I uninstall GeoDuck?

GeoDuck's temporary files are deleted when QGIS closes (and, if QGIS closed suddenly, when GeoDuck starts next
time). Only these stay:

- **Its options in QGIS** (window, favorites, recent databases; never data or SQL), so that it is as you left it
  if you install it again. To delete them: QGIS › Settings › Options › Advanced, find the `geoduck`
  group and delete it.
- **The unsaved queries** you left open, in the `geoduck` folder of your QGIS profile (Settings › User
  Profiles › Open Active Profile Folder).
- **The `spatial` extension** in DuckDB's folder (`.duckdb` in your home folder): it belongs to DuckDB and other
  programs share it, so GeoDuck does not delete it.
