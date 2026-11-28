param([string]$SupportDirectory)
$ErrorActionPreference = 'Stop'
$repoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
if (-not $SupportDirectory) { $SupportDirectory = Join-Path $repoRoot 'Support' }
$SupportDirectory = [IO.Path]::GetFullPath($SupportDirectory)
$manifestPath = Join-Path $repoRoot 'mods/ra-content/installer/downloads.yaml'
$manifest = Get-Content -LiteralPath $manifestPath -Raw
$quickInstall = ($manifest -split '(?m)^basefiles:', 2)[0]
$expectedSha1 = [regex]::Match($quickInstall, '(?m)^\tSHA1: ([a-f0-9]+)').Groups[1].Value
$mirrorList = [regex]::Match($quickInstall, '(?m)^\tMirrorList: (\S+)').Groups[1].Value
if (-not $expectedSha1 -or -not $mirrorList.StartsWith('https://www.openra.net/')) {
    throw 'The official quick-install manifest has an unexpected format.'
}
$entries = [regex]::Matches($quickInstall, '(?m)^\t\t\^SupportDir\|([^:\r\n]+): ([^\r\n]+)')
if ($entries.Count -lt 10) { throw 'The official content manifest has too few extraction entries.' }
$downloadDirectory = Join-Path $SupportDirectory 'downloads'
New-Item -ItemType Directory -Path $downloadDirectory -Force | Out-Null
$archivePath = Join-Path $downloadDirectory 'ra-quickinstall.zip'
$verifiedArchive = (Test-Path -LiteralPath $archivePath) -and
    ((Get-FileHash -LiteralPath $archivePath -Algorithm SHA1).Hash -eq $expectedSha1)
if (-not $verifiedArchive) {
    $listResponse = Invoke-WebRequest -Uri $mirrorList -UseBasicParsing -TimeoutSec 60
    $mirrors = @($listResponse.Content -split '\r?\n' | ForEach-Object { $_.Trim() } |
        Where-Object { $_ -match '^https?://' })
    if ($mirrors.Count -eq 0) { throw 'The official content mirror list is empty.' }
    $failures = [Collections.Generic.List[string]]::new()
    foreach ($mirror in $mirrors) {
        try {
            Write-Host "Downloading the official Red Alert content package from $mirror"
            Invoke-WebRequest -Uri $mirror -OutFile $archivePath -UseBasicParsing -TimeoutSec 300
            $actualSha1 = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA1).Hash
            if ($actualSha1 -ne $expectedSha1) { throw "SHA1 mismatch: $actualSha1" }
            $verifiedArchive = $true
            break
        }
        catch { $failures.Add($_.Exception.Message) }
    }
    if (-not $verifiedArchive) { throw ('All official content mirrors failed: ' + ($failures -join '; ')) }
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [IO.Compression.ZipFile]::OpenRead($archivePath)
$extracted = [Collections.Generic.List[object]]::new()
try {
    foreach ($entry in $entries) {
        $relativeDestination = $entry.Groups[1].Value.Trim()
        $entryName = $entry.Groups[2].Value.Trim()
        $destination = [IO.Path]::GetFullPath((Join-Path $SupportDirectory $relativeDestination))
        $safePrefix = $SupportDirectory.TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
        if (-not $destination.StartsWith($safePrefix, [StringComparison]::OrdinalIgnoreCase)) {
            throw "Content destination escapes the support directory: $relativeDestination"
        }
        $zipEntry = $archive.GetEntry($entryName)
        if ($null -eq $zipEntry) { throw "Official archive is missing $entryName" }
        New-Item -ItemType Directory -Path ([IO.Path]::GetDirectoryName($destination)) -Force | Out-Null
        [IO.Compression.ZipFileExtensions]::ExtractToFile($zipEntry, $destination, $true)
        $extracted.Add([ordered]@{
            file = $relativeDestination
            bytes = (Get-Item -LiteralPath $destination).Length
            sha256 = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLowerInvariant()
        })
    }
}
finally { $archive.Dispose() }
$receipt = [ordered]@{
    downloaded_at = [DateTime]::UtcNow.ToString('o')
    manifest = 'mods/ra-content/installer/downloads.yaml'
    official_mirror_list = $mirrorList
    verified_archive_sha1 = $expectedSha1
    extracted_files = $extracted
}
$receiptPath = Join-Path $downloadDirectory 'ra-content-receipt.json'
$receipt | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $receiptPath -Encoding utf8
Write-Host "Verified and installed $($extracted.Count) Red Alert content files. Receipt: $receiptPath"
