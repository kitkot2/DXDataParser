# DXDataParser

Convert Agilent OpenLab chromatography data to CSV, JSON, and text reports.
DXDataParser provides a desktop app and a command-line interface. Conversion
runs locally. The source CLI uses Python 3.10+ and its standard library.

## Install the desktop app

For packaged releases, choose the asset for your system from
[GitHub Releases](https://github.com/kitkot2/DXDataParser/releases).

| Platform | Asset | Installation |
|---|---|---|
| macOS 14.4 or later, Apple Silicon | `DXDataParser-<version>-macOS-arm64.dmg` | Open the image, drag **DXDataParser.app** to **Applications**, and launch it from there. |
| Ubuntu 24.04, x86-64 | `dxdataparser_<version>_amd64.deb` | Install the downloaded package with `apt`, then open **DXDataParser** from the applications menu. |
| Windows 10, x64 | `DXDataParser-<version>-windows-x64-setup.exe` | Run Setup, then open **DXDataParser** from the Start menu. Setup installs for the current user. |

Desktop packages include CPython 3.14.10, OpenSSL 3.5.10 LTS, and Qt 6.12.1.
The Ubuntu package includes Qt's X11 and Wayland plugins and requires glibc
2.39 or newer.

The macOS build uses an ad-hoc signature. See
[Apple's Gatekeeper instructions](https://support.apple.com/en-us/102445) if
macOS asks you to approve the downloaded app.

For the Ubuntu package, run the following from the download directory:

```sh
sudo apt install ./dxdataparser_1.0.0_amd64.deb
```

On Windows, Setup uses Microsoft Visual C++ Runtime x64 version 14.51.36247
or later when it is already installed. Otherwise, Setup downloads the
Redistributable directly from Microsoft and checks its digital signature
before running it. That step requires internet access and may prompt for
administrator approval.

## Convert data

### Desktop app

1. Drag files or folders into the window, or use **Add files** and **Add folder**.
2. Choose an output folder outside the input folders.
3. Enable **Include retention time** to add time in minutes to signal CSVs.
   Use **Advanced options** to choose report formats and which DX members to export.
4. Select **Convert**. **Cancel** keeps completed results and discards the
   incomplete output. **Open output folder** opens the results.

### Command line

From the repository directory with Python 3.10+:

```sh
python3 -m dxdataparser convert "/path/to/cal" --output "/path/to/export"
python3 -m dxdataparser convert "/path/to/injection.dx" --output "/path/to/export" --include-time
python3 -m dxdataparser convert --help
```

With the Ubuntu package installed, use `dxdataparser convert` with the same
arguments. The `python3 main.py` shortcut converts the repository's
`Data_to_parse/` directory into `Output/`.

The converter reads inputs in place and preserves existing outputs. Use a new
output directory to repeat a full batch. Other inputs continue processing when
one fails. The CLI exits with `0` on success, `1` for conversion failures, `2`
for invalid usage, and `130` for an interruption.

## Supported formats

| Input | Output |
|---|---|
| Agilent OpenLab ZIP `.dx` | Folder containing signal CSVs and metadata reports |
| Binary `.ch` (179/OL), `.uv` (131/OL) | One CSV per signal |
| `.scml`, `.acaml`, `.acmd`, `.mfx`, `.xml` | Structured JSON and readable TXT reports |
| `.rx`, `.amx`, `.pmx` | Original companion files copied alongside the results |

A result folder keeps its `.sirslt` or `.rslt` name in the output. CH CSVs have
an `intensity` column. UV CSVs have one column per wavelength in nanometers.
`--include-time` prepends `rt_min` to both.

- `--mode clean` (default) exports DX signals and their ACMD/XML reports.
  `--mode full` also copies auxiliary archive members such as `.IT` and `.UVD`.
- `--metadata both` (default) writes JSON and TXT. Use `--metadata json` or
  `--metadata txt` to select one format.

JSON reports include normalized fields for injections, channels, devices, and
file inventories, along with the parsed XML tree. ACMD reports inside a DX
archive link trace IDs to archive members and exported CSVs. SCML reports
include decoded embedded XML and list any failed blocks under `warnings`.

## Build desktop packages

Create a build environment on each target operating system with CPython
3.14.10 and OpenSSL 3.5.10. Check the versions used by the build interpreter:

```sh
python -c "import sys, ssl; print(sys.version); print(ssl.OPENSSL_VERSION)"
```

- On Ubuntu 24.04, build CPython with `--enable-shared` and link it against
  OpenSSL 3.5.10. Install OpenSSL under the custom Python prefix and configure
  CPython with `--with-openssl-rpath=auto`.
- On macOS, use a dedicated copy of the CPython framework and its arm64
  OpenSSL 3.5.10 libraries built from source. Keep `libssl.3.dylib` and
  `libcrypto.3.dylib` in the framework's `lib` directory and set the former
  to load the latter via `@loader_path/libcrypto.3.dylib`.
- On Windows, use the x64 CPython 3.14.10 NuGet package and update its
  `DLLs\libssl-3.dll` and `DLLs\libcrypto-3.dll` from the CPython team's
  [OpenSSL 3.5.10 binaries](https://github.com/python/cpython-bin-deps/tree/openssl-bin-3.5.10/amd64).

On Ubuntu and Windows, install `PySide6-Essentials==6.12.1` and
`PyInstaller==6.22.3` in the build environment. The macOS 14.4 build uses
`PyInstaller==6.22.3` and PySide6 and Shiboken6 6.12.1 built from the matching
Qt for Python sources.

On macOS, install the Qt 6.12.1 SDK with arm64 support and Qt Base, Qt SVG and
Qt Tools. Set `QT_SDK` to that installation and export `LLVM_INSTALL_DIR`
pointing to the Qt-provided libclang 22.1.8 installation. With CMake, Ninja,
setuptools, and wheel available, run from the extracted `pyside-setup` source
directory:

```sh
MACOSX_DEPLOYMENT_TARGET=14.4 python setup.py bdist_wheel \
  --qtpaths="$QT_SDK/bin/qtpaths" --ignore-git --standalone --limited-api=yes \
  --macos-arch=arm64 --macos-deployment-target=14.4 --no-qt-tools \
  --module-subset=Core,Gui,Widgets,UiTools,Network,DBus,OpenGL,OpenGLWidgets,Svg
```

Install the resulting PySide6 and Shiboken6 wheels into the macOS build
environment. For a local arm64 build, use `python -m wheel tags` to change the
wheel platform tag to `macosx_14_0_arm64` if pip rejects the 14.4 wheel tag.
If the generated wheel filename repeats `6.12.1` before `cp310`, remove the
duplicate version from the filename before retagging.
The app's minimum macOS version is set from the bundled binaries.

Prepare the Qt license texts and source archive once per release:

```sh
python scripts/prepare_qt_notices.py 1.0.0
```

Reuse the generated `dist/qt-notices/` directory on each build machine. Set
`DXDATA_QT_NOTICES` to its path if it is stored elsewhere.

| Platform | Build command | Output in `dist/` |
|---|---|---|
| macOS, Apple Silicon | `scripts/build_macos.sh python 1.0.0` | Ad-hoc-signed `.app`, DMG and ZIP |
| Ubuntu 24.04, x86-64 | `scripts/build_linux.sh python 1.0.0` | Debian package |
| Windows, x64, with NSIS 3.12 | `.\scripts\build_windows.ps1 -Version 1.0.0` | Setup executable |

The Windows script accepts `-MakeNsis` with the full compiler path. Build all
three packages from the same commit. Publish the generated `*-notices.txt`
files and `DXDataParser-1.0.0-qt-sources.tar` alongside the installers on the
release page so recipients can find the source and notices at download time.
The repository ignores `dist/`, local data and the optional reference snapshot.

The installed notices are available under `Contents/Resources/` in the
macOS app, in the Windows installation directory, and in
`/usr/share/doc/dxdataparser/` on Ubuntu.

## Verification

Run the standard-library tests:

```sh
python3 -m unittest discover -s tests -v
```

The tests generate synthetic CH, UV, and metadata fixtures. The binary readers
were also compared against chromConverter 0.7.5 on two Agilent OpenLab result
sets. With a local reference archive containing the original CSVs and time axes,
run the full comparison using:

```sh
python3 -m dxdataparser convert "/path/to/cal" --output "/path/to/check" --include-time
python3 tests/verify_reference.py "/path/to/cal-r-reference.zip" "/path/to/check"
```

For the default CSV schema, omit `--include-time` and add `--without-time` to the
verification command.

The macOS 1.0.0 bundle targets macOS 14.4 and was exercised on macOS 26.6
on Apple Silicon. On Ubuntu 24.04, the 1.0.0 package was checked with the
CLI and Qt's offscreen backend. Desktop previews were also exercised on
Ubuntu 24.04 with X11 and Wayland.

On a clean Windows 10 Enterprise LTSC 2021 x64 virtual machine, Setup
downloaded and installed Microsoft Visual C++ Runtime x64 14.52.37029.0.
The installed app opened its desktop interface and converted a synthetic
input with the CLI. Reinstallation and uninstallation also succeeded.

## How to cite DXDataParser

If you use DXDataParser in research, please cite it in your paper or report.
Include the release version or the Git commit you used. Citation metadata is
available in [CITATION.cff](CITATION.cff). On GitHub, use **Cite this repository**
to copy the citation as APA or BibTeX.

> Kotenko, N. *DXDataParser* [Computer software]. [GitHub repository](https://github.com/kitkot2/DXDataParser)

## License

DXDataParser is released under the [MIT License](LICENSE). DXDataParser is
unaffiliated with Agilent Technologies.

### Third-party licenses

| Component | Role | License |
|---|---|---|
| CPython | Python runtime and standard library bundled in desktop packages | [Python Software Foundation License and bundled software notices](https://docs.python.org/3.14/license.html) |
| PySide6 and Shiboken6 | Qt bindings and binding runtime | LGPL v3, GPL v2, or GPL v3 for the community packages. [PySide6 Essentials](https://pypi.org/project/PySide6-Essentials/6.12.1/) · [Shiboken6](https://pypi.org/project/shiboken6/6.12.1/) |
| Qt 6 | GUI libraries and platform plugins | LGPL v3 for the Qt libraries used by the app. [Qt licensing](https://doc.qt.io/qt-6/licensing.html) · [Third-party code used in Qt](https://doc.qt.io/qt-6/licenses-used-in-qt.html) |
| OpenSSL 3.5 | Native dependency bundled in the desktop packages | [Apache License 2.0](https://openssl-library.org/source/license/) |
| ICU 73.2 | Unicode support bundled in the Linux package | [Unicode license and third-party notices](https://github.com/unicode-org/icu/blob/release-73-2/icu4c/LICENSE) |
| PyInstaller | Desktop bundler and bootloader | GPL v2 with a distribution exception. Selected files use Apache License 2.0. [PyInstaller license](https://www.pyinstaller.org/en/stable/license.html) |
| NSIS | Windows installer with LZMA compression | zlib/libpng for NSIS and Common Public License 1.0 with a linking exception for its LZMA module. [NSIS licenses](https://nsis.sourceforge.io/License) |
| chromConverter 0.7.5 | R reference for parser verification only | GPL v3 or later. [CRAN package and citation](https://cran.r-project.org/web/packages/chromConverter/index.html) |

[Nikita Kotenko](mailto:kotenko.na@phystech.edu)
