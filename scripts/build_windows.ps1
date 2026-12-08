param(
    [string] $Python = 'python',
    [string] $MakeNsis = 'makensis',
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string] $Version = '0.0.0'
)

$ErrorActionPreference = 'Stop'
if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') {
    throw 'Build this package on x64 Windows.'
}

$project = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $project 'dist'
$release = "DXDataParser-$Version-windows-x64"
$name = "$release-setup.exe"
$output = Join-Path $dist $name
$notice = Join-Path $dist "$release-notices.txt"
if ((Test-Path -LiteralPath $output) -or (Test-Path -LiteralPath $notice)) {
    throw "Move the existing Windows build before building again."
}
$notices = $env:DXDATA_QT_NOTICES
if (-not $notices) {
    $notices = Join-Path $dist 'qt-notices'
}

$scratch = Join-Path ([IO.Path]::GetTempPath()) ('dxdata-win-build-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $scratch | Out-Null
$originalConfig = $env:PYINSTALLER_CONFIG_DIR
try {
    & $Python -c 'import sys; sys.exit(0 if sys.maxsize > 2**32 else 1)'
    if ($LASTEXITCODE -ne 0) { throw 'A 64-bit Python interpreter is required.' }

    $env:PYINSTALLER_CONFIG_DIR = Join-Path $scratch 'cache'
    $ui = Join-Path $project 'ui'
    $entry = Join-Path $project 'dxdataparser_gui.py'
    & $Python -m PyInstaller --noconfirm --clean --onedir --name DXDataParser `
        --hide-console hide-early --add-data "${ui}:ui" --specpath $scratch `
        --workpath (Join-Path $scratch 'work') --distpath (Join-Path $scratch 'dist') $entry
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed (exit $LASTEXITCODE)." }

    $bundle = Join-Path $scratch 'dist\DXDataParser'
    $runtimeDlls = @(Get-ChildItem -LiteralPath (Join-Path $bundle '_internal') -Recurse -File |
        Where-Object { $_.Name -match '^(msvcp|vcruntime|concrt|vcomp|vcamp|vccorlib)140(_[a-z0-9_]+)?\.dll$' })
    if ($runtimeDlls.Count -eq 0) { throw 'Could not determine the bundled Visual C++ Runtime version.' }
    $minimumRuntime = $runtimeDlls | ForEach-Object {
        $info = $_.VersionInfo
        if ($info.FileMajorPart -ne 14) { throw "Unrecognized Runtime version in $($_.Name)." }
        [version]::new($info.FileMajorPart, $info.FileMinorPart, $info.FileBuildPart, 0)
    } | Sort-Object -Descending | Select-Object -First 1
    $runtimeNames = ($runtimeDlls | ForEach-Object { $_.Name.ToLowerInvariant() } |
        Sort-Object -Unique) -join ','
    $cleanup = Join-Path $scratch 'remove-old-runtime.nsh'
    $runtimeDlls | ForEach-Object {
        $relative = $_.FullName.Substring($bundle.Length + 1)
        'Delete "$INSTDIR\{0}"' -f $relative
        Remove-Item -LiteralPath $_.FullName
    } | Set-Content -LiteralPath $cleanup -Encoding Ascii
    Write-Output "Microsoft Visual C++ Runtime x64 $minimumRuntime or later: $runtimeNames"

    $compilerVersion = (& $MakeNsis /VERSION | Out-String).Trim().TrimStart('v')
    if ($LASTEXITCODE -ne 0) { throw 'Could not determine the NSIS version.' }
    $manifest = Join-Path $scratch 'work\DXDataParser\COLLECT-00.toc'
    & $Python (Join-Path $PSScriptRoot 'stage_licenses.py') $Version $notices $manifest $bundle `
        --nsis-version $compilerVersion
    if ($LASTEXITCODE -ne 0) { throw "License staging failed (exit $LASTEXITCODE)." }

    $installer = Join-Path $scratch $name
    & $MakeNsis /V3 "/DAPP_VERSION=$Version" "/DPAYLOAD_DIR=$bundle" `
        "/DVC_RUNTIME_VERSION=$minimumRuntime" "/DVC_RUNTIME_FILES=$runtimeNames" `
        "/DVC_RUNTIME_HELPER=$(Join-Path $PSScriptRoot 'ensure_vc_runtime.ps1')" `
        "/DVC_RUNTIME_CLEANUP=$cleanup" `
        "/DOUTPUT_FILE=$installer" (Join-Path $PSScriptRoot 'windows_installer.nsi')
    if ($LASTEXITCODE -ne 0) { throw "NSIS failed (exit $LASTEXITCODE)." }

    New-Item -ItemType Directory -Force -Path $dist | Out-Null
    Move-Item -LiteralPath $installer -Destination $output
    Copy-Item -LiteralPath (Join-Path $bundle 'THIRD_PARTY_NOTICES.txt') -Destination $notice
    Write-Output $output
    Write-Output $notice
}
finally {
    $env:PYINSTALLER_CONFIG_DIR = $originalConfig
    Remove-Item -LiteralPath $scratch -Recurse -Force
}
