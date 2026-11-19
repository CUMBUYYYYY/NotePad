$ErrorActionPreference = "Stop"

$certDir = Join-Path $PSScriptRoot "certs"
$keyFile = Join-Path $certDir "notepad-key.pem"
$certFile = Join-Path $certDir "notepad-cert.pem"
$python = Join-Path $PSScriptRoot "..\.venv\Scripts\python.exe"

if (!(Test-Path -LiteralPath $keyFile) -or !(Test-Path -LiteralPath $certFile)) {
    throw "HTTPS certificates not found. Create certs\notepad-key.pem and certs\notepad-cert.pem with mkcert first."
}

& $python -m uvicorn main:app --host 0.0.0.0 --port 8443 --ssl-keyfile $keyFile --ssl-certfile $certFile
