param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8443,
    [string]$BindAddress = "192.168.31.244",
    [switch]$Reload
)

$ErrorActionPreference = "Stop"

$certDir = Join-Path $PSScriptRoot "certs"
$keyFile = Join-Path $certDir "notepad-key.pem"
$certFile = Join-Path $certDir "notepad-cert.pem"
$python = Join-Path $PSScriptRoot "..\.venv\Scripts\python.exe"

if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Project Python environment not found: $python"
}

if (!(Test-Path -LiteralPath $keyFile) -or !(Test-Path -LiteralPath $certFile)) {
    throw "HTTPS certificates not found. Run generate_local_cert.py or create the certificates with mkcert first."
}

# Resolve the application independently of the caller's current directory.
# Windows Proactor transports can raise WinError 10054 after a peer resets TLS.
$uvicornArgs = @(
    "-m", "uvicorn", "app.main:app",
    "--app-dir", $PSScriptRoot,
    "--host", $BindAddress,
    "--port", $Port,
    "--loop", "asyncio:SelectorEventLoop",
    "--timeout-graceful-shutdown", "10",
    "--ssl-keyfile", $keyFile,
    "--ssl-certfile", $certFile
)
if ($Reload) {
    $uvicornArgs += @("--reload", "--reload-dir", $PSScriptRoot)
}

& $python @uvicornArgs
if ($LASTEXITCODE -ne 0) {
    throw "HTTPS server exited with code $LASTEXITCODE"
}
