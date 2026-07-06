param(
    [string]$Root = "C:\workspace\data",
    [string]$StartMonth = "2017-01",
    [switch]$DiscoverOnly,
    [string]$CopyVerifiedFrom,
    [string[]]$Symbols
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Net.Http

$defaultSymbols = @(
    "BTCUSDT",
    "ETHUSDT",
    "BNBUSDT",
    "DOGEUSDT",
    "LINKUSDT",
    "SOLUSDT",
    "PAXGUSDT",
    "TRUMPUSDT",
    "HYPERUSDT"
)

if (-not $Symbols -or $Symbols.Count -eq 0) {
    $Symbols = $defaultSymbols
}

$baseUrl = "https://data.binance.vision/data/spot/monthly/klines"
$endMonth = Get-Date -Format "yyyy-MM"
$client = [System.Net.Http.HttpClient]::new()
$client.Timeout = [TimeSpan]::FromMinutes(30)

function Get-Months([string]$start, [string]$end) {
    $current = [datetime]::ParseExact("$start-01", "yyyy-MM-dd", $null)
    $last = [datetime]::ParseExact("$end-01", "yyyy-MM-dd", $null)
    while ($current -le $last) {
        $current.ToString("yyyy-MM")
        $current = $current.AddMonths(1)
    }
}

function Test-Url([string]$url) {
    $request = [System.Net.Http.HttpRequestMessage]::new([System.Net.Http.HttpMethod]::Head, $url)
    $response = $client.SendAsync($request).GetAwaiter().GetResult()
    try {
        if ($response.StatusCode -eq [System.Net.HttpStatusCode]::OK) {
            $length = $response.Content.Headers.ContentLength
            return @{ Exists = $true; Length = if ($null -eq $length) { 0L } else { [int64]$length } }
        }
        if ($response.StatusCode -eq [System.Net.HttpStatusCode]::NotFound) {
            return @{ Exists = $false; Length = 0L }
        }
        throw "HEAD failed $([int]$response.StatusCode) $url"
    }
    finally {
        $response.Dispose()
        $request.Dispose()
    }
}

function Save-Url([string]$url, [string]$path) {
    $tmp = "$path.download"
    Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue

    $response = $client.GetAsync($url, [System.Net.Http.HttpCompletionOption]::ResponseHeadersRead).GetAwaiter().GetResult()
    try {
        if (-not $response.IsSuccessStatusCode) {
            throw "GET failed $([int]$response.StatusCode) $url"
        }
        New-Item -ItemType Directory -Path (Split-Path -Parent $path) -Force | Out-Null
        $inputStream = $response.Content.ReadAsStreamAsync().GetAwaiter().GetResult()
        $outputStream = [System.IO.File]::Create($tmp)
        try {
            $inputStream.CopyTo($outputStream)
        }
        finally {
            $outputStream.Dispose()
            $inputStream.Dispose()
        }
        Move-Item -LiteralPath $tmp -Destination $path -Force
        return (Get-Item -LiteralPath $path).Length
    }
    finally {
        $response.Dispose()
    }
}

function Read-ExpectedHash([string]$path) {
    $text = Get-Content -Raw -LiteralPath $path
    $match = [regex]::Match($text, "(?i)\b[a-f0-9]{64}\b")
    if (-not $match.Success) {
        throw "No SHA256 hash found in $path"
    }
    return $match.Value.ToLowerInvariant()
}

function Test-ZipHash([string]$zipPath, [string]$checksumPath) {
    $expected = Read-ExpectedHash $checksumPath
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $zipPath).Hash.ToLowerInvariant()
    return @{
        Ok = $expected -eq $actual
        Expected = $expected
        Actual = $actual
    }
}

$rows = @{}
$failures = [System.Collections.Generic.List[object]]::new()
$totals = [ordered]@{
    available = 0
    zip_downloaded = 0
    checksum_downloaded = 0
    copied = 0
    skipped = 0
    failed = 0
    downloaded_bytes = 0L
    copied_bytes = 0L
    skipped_bytes = 0L
}

foreach ($symbol in $symbols) {
    $rows[$symbol] = [ordered]@{
        available = 0
        zip_downloaded = 0
        checksum_downloaded = 0
        copied = 0
        skipped = 0
        failed = 0
        downloaded_bytes = 0L
        copied_bytes = 0L
        skipped_bytes = 0L
    }

    foreach ($month in Get-Months $StartMonth $endMonth) {
        $file = "$symbol-1s-$month.zip"
        $url = "$baseUrl/$symbol/1s/$file"
        $head = Test-Url $url
        if (-not $head.Exists) {
            continue
        }

        $rows[$symbol].available++
        $totals.available++

        $dir = Join-Path $Root "binance\raw\spot\monthly\klines\$symbol\1s"
        $zipPath = Join-Path $dir $file
        $checksumPath = "$zipPath.CHECKSUM"
        $checksumUrl = "$url.CHECKSUM"
        $zipWasDownloaded = $false
        $checksumWasDownloaded = $false
        $zipWasCopied = $false

        try {
            if ($CopyVerifiedFrom -and -not (Test-Path -LiteralPath $zipPath)) {
                $fromZip = Join-Path $CopyVerifiedFrom "binance\raw\spot\monthly\klines\$symbol\1s\$file"
                $fromChecksum = "$fromZip.CHECKSUM"
                if ((Test-Path -LiteralPath $fromZip) -and (Test-Path -LiteralPath $fromChecksum)) {
                    $fromHash = Test-ZipHash $fromZip $fromChecksum
                    if ($fromHash.Ok) {
                        New-Item -ItemType Directory -Path $dir -Force | Out-Null
                        Copy-Item -LiteralPath $fromZip -Destination $zipPath -Force
                        Copy-Item -LiteralPath $fromChecksum -Destination $checksumPath -Force
                        $zipWasCopied = $true
                        $copyBytes = (Get-Item -LiteralPath $zipPath).Length + (Get-Item -LiteralPath $checksumPath).Length
                        $rows[$symbol].copied++
                        $rows[$symbol].copied_bytes += $copyBytes
                        $totals.copied++
                        $totals.copied_bytes += $copyBytes
                        Write-Host "COPY     $symbol $month verified $copyBytes"
                    }
                }
            }

            if (-not (Test-Path -LiteralPath $checksumPath)) {
                if (-not $DiscoverOnly) {
                    $bytes = Save-Url $checksumUrl $checksumPath
                    $checksumWasDownloaded = $true
                    $rows[$symbol].checksum_downloaded++
                    $rows[$symbol].downloaded_bytes += $bytes
                    $totals.checksum_downloaded++
                    $totals.downloaded_bytes += $bytes
                    Write-Host "CHECKSUM $symbol $month downloaded $bytes"
                }
            }

            if (-not (Test-Path -LiteralPath $zipPath)) {
                if (-not $DiscoverOnly) {
                    $bytes = Save-Url $url $zipPath
                    $zipWasDownloaded = $true
                    $rows[$symbol].zip_downloaded++
                    $rows[$symbol].downloaded_bytes += $bytes
                    $totals.zip_downloaded++
                    $totals.downloaded_bytes += $bytes
                    Write-Host "ZIP      $symbol $month downloaded $bytes"
                }
            }

            if ($DiscoverOnly) {
                Write-Host "FOUND    $symbol $month $($head.Length)"
                continue
            }

            $hash = Test-ZipHash $zipPath $checksumPath
            if ($hash.Ok) {
                if (-not $zipWasDownloaded -and -not $zipWasCopied) {
                    $skipBytes = (Get-Item -LiteralPath $zipPath).Length
                    if (-not $checksumWasDownloaded) {
                        $skipBytes += (Get-Item -LiteralPath $checksumPath).Length
                    }
                    $rows[$symbol].skipped++
                    $rows[$symbol].skipped_bytes += $skipBytes
                    $totals.skipped++
                    $totals.skipped_bytes += $skipBytes
                    Write-Host "SKIP     $symbol $month verified $skipBytes"
                }
            }
            else {
                $rows[$symbol].failed++
                $totals.failed++
                $failures.Add([ordered]@{
                    symbol = $symbol
                    month = $month
                    path = $zipPath
                    expected = $hash.Expected
                    actual = $hash.Actual
                })
                Write-Host "FAIL     $symbol $month $zipPath"
            }
        }
        catch {
            $rows[$symbol].failed++
            $totals.failed++
            $failures.Add([ordered]@{
                symbol = $symbol
                month = $month
                path = $zipPath
                error = $_.Exception.Message
            })
            Write-Host "ERROR    $symbol $month $($_.Exception.Message)"
        }
    }
}

Write-Host ""
Write-Host "SUMMARY"
foreach ($symbol in $symbols) {
    $r = $rows[$symbol]
    Write-Host ("{0}: available={1} zip_downloaded={2} checksum_downloaded={3} copied={4} skipped={5} failed={6} downloaded_bytes={7} copied_bytes={8} skipped_bytes={9}" -f $symbol, $r.available, $r.zip_downloaded, $r.checksum_downloaded, $r.copied, $r.skipped, $r.failed, $r.downloaded_bytes, $r.copied_bytes, $r.skipped_bytes)
}
Write-Host ("TOTAL: available={0} zip_downloaded={1} checksum_downloaded={2} copied={3} skipped={4} failed={5} downloaded_bytes={6} copied_bytes={7} skipped_bytes={8}" -f $totals.available, $totals.zip_downloaded, $totals.checksum_downloaded, $totals.copied, $totals.skipped, $totals.failed, $totals.downloaded_bytes, $totals.copied_bytes, $totals.skipped_bytes)

if ($failures.Count -gt 0) {
    Write-Host ""
    Write-Host "FAILURES"
    foreach ($failure in $failures) {
        if ($failure.expected) {
            Write-Host ("{0} {1} path={2} expected={3} actual={4}" -f $failure.symbol, $failure.month, $failure.path, $failure.expected, $failure.actual)
        }
        else {
            Write-Host ("{0} {1} path={2} error={3}" -f $failure.symbol, $failure.month, $failure.path, $failure.error)
        }
    }
    exit 1
}
