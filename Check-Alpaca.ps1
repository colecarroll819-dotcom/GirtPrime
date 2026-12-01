# Read-only check of Alpaca paper account and historical market-data access.
$ErrorActionPreference = 'Stop'
$paper = 'https://paper-api.alpaca.markets/v2/account'
$data = 'https://data.alpaca.markets/v2/stocks/SPY/bars?timeframe=1Day&start=2024-01-02&end=2024-01-10&limit=5&feed=sip&adjustment=all'
$key = $null; $secret = $null; $headers = $null
try {
    $key = [System.Net.NetworkCredential]::new('', (Read-Host 'Alpaca PAPER API key ID' -AsSecureString)).Password
    $secret = [System.Net.NetworkCredential]::new('', (Read-Host 'Alpaca PAPER API secret' -AsSecureString)).Password
    if (-not $key -or -not $secret) { throw 'Both paper credentials are required.' }
    $headers = @{'APCA-API-KEY-ID'=$key; 'APCA-API-SECRET-KEY'=$secret}
    $account = Invoke-RestMethod -Method Get -Uri $paper -Headers $headers -TimeoutSec 30
    Write-Host "Paper account authenticated. Status: $($account.status)" -ForegroundColor Green
    $bars = Invoke-RestMethod -Method Get -Uri $data -Headers $headers -TimeoutSec 30
    if (@($bars.bars).Count -lt 1 -or $null -eq $bars.bars) { throw 'No historical SIP bars returned.' }
    Write-Host "Historical SIP data available: $(@($bars.bars).Count) sample bars." -ForegroundColor Green
    Write-Host 'Read-only checks passed. No orders placed. No credentials written to disk.'
} catch {
    $status = $null
    if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode }
    if ($status) { Write-Host "Alpaca request failed: HTTP $status. Check paper credentials and market data permissions." -ForegroundColor Red }
    else { Write-Host 'Alpaca check failed. Check credentials, connectivity and data availability.' -ForegroundColor Red }
    exit 1
} finally { $headers = $null; $key = $null; $secret = $null }
