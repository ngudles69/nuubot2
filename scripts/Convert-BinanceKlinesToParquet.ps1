param(
    [string]$Root = "C:\workspace\data",
    [string[]]$Periods = @("monthly"),
    [string[]]$Symbols,
    [string[]]$Timeframes,
    [switch]$Overwrite
)

$ErrorActionPreference = "Stop"

$script = Join-Path $PSScriptRoot "kline2parquet.py"
$inputFolder = Join-Path $Root "binance\raw\spot"
$outputFolder = Join-Path $Root "parquet"

$argsList = @(
    "run",
    "python",
    $script,
    "--input-folder",
    $inputFolder,
    "--output-folder",
    $outputFolder
)

if ($Periods -and $Periods.Count -gt 0) {
    $argsList += "--periods"
    $argsList += $Periods
}
if ($Symbols -and $Symbols.Count -gt 0) {
    $argsList += "--symbols"
    $argsList += $Symbols
}
if ($Timeframes -and $Timeframes.Count -gt 0) {
    $argsList += "--timeframes"
    $argsList += $Timeframes
}
if ($Overwrite) {
    $argsList += "--force"
}

& uv @argsList
