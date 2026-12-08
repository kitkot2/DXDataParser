param(
    [Parameter(Mandatory)] [version] $MinimumVersion,
    [Parameter(Mandatory)] [string] $RuntimeFiles,
    [Parameter(Mandatory)] [string] $DownloadDirectory
)

$ErrorActionPreference = 'Stop'
$runtimePath = 'Microsoft\VisualStudio\14.0\VC\Runtimes\x64'
$libraryNames = $RuntimeFiles.Split(',')

function Test-VcRuntime {
    foreach ($key in @("HKLM:\SOFTWARE\$runtimePath", "HKLM:\SOFTWARE\Wow6432Node\$runtimePath")) {
        $runtime = Get-ItemProperty -LiteralPath $key -ErrorAction SilentlyContinue
        $version = $null
        if ($runtime.Installed -eq 1 -and
            [version]::TryParse(([string] $runtime.Version).TrimStart('v', 'V'), [ref] $version) -and
            $version -ge $MinimumVersion) {
            foreach ($library in $libraryNames) {
                if (-not (Test-Path -LiteralPath (Join-Path ([Environment]::SystemDirectory) $library) -PathType Leaf)) {
                    return $false
                }
            }
            return $true
        }
    }
    return $false
}

$download = Join-Path $DownloadDirectory 'vc_redist.x64.exe'
try {
    if (Test-VcRuntime) {
        Write-Host 'A compatible Microsoft Visual C++ Runtime (x64) is installed.'
        return 0
    }

    Write-Host 'Downloading Microsoft Visual C++ Redistributable (x64).'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing -Uri 'https://aka.ms/vc14/vc_redist.x64.exe' `
        -OutFile $download -TimeoutSec 120
    $signature = Get-AuthenticodeSignature -LiteralPath $download
    if ($signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne 'Microsoft Corporation') {
        throw 'The downloaded Runtime installer does not have a valid Microsoft signature.'
    }
    if (Test-VcRuntime) {
        return 0
    }

    $install = Start-Process -FilePath $download -Verb RunAs -Wait -PassThru `
        -ArgumentList @('/install', '/quiet', '/norestart')
    if ($install.ExitCode -eq 3010) {
        return 3010
    }
    if (-not (Test-VcRuntime)) {
        throw "Microsoft Visual C++ Runtime setup returned $($install.ExitCode) and the required version is unavailable."
    }
    return 0
}
catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    return 1
}
finally {
    Remove-Item -LiteralPath $download -ErrorAction SilentlyContinue
}
