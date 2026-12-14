$ErrorActionPreference = 'Stop'

Push-Location (Join-Path $PSScriptRoot '..')
try {
    $pythonVersion = (Get-Content .github/windows-python-version -Raw).Trim()
    python -c "import platform, sys, sysconfig; sys.exit(0 if platform.python_version() == '$pythonVersion' and sysconfig.get_platform() == 'win-amd64' else 1)"
    if ($LASTEXITCODE -ne 0) { throw "Use Python $pythonVersion para Windows x64." }

    python -m pip install --only-binary=:all: -r requirements-build-windows.txt
    if ($LASTEXITCODE -ne 0) { throw 'A instalação das dependências falhou.' }

    python -m PyInstaller --noconfirm --clean --onedir --windowed --name wslView --icon assets/icon.ico --add-data 'assets;assets' --collect-data customtkinter main.py
    if ($LASTEXITCODE -ne 0) { throw 'O empacotamento falhou.' }

    $dist = (Resolve-Path dist).Path
    $appDir = Join-Path $dist 'wslView'
    Copy-Item -LiteralPath LICENSE -Destination (Join-Path $appDir 'LICENSE')
    $zip = Join-Path $dist 'wslView-windows-x64.zip'
    if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip }
    if (Test-Path -LiteralPath "$zip.sha256") { Remove-Item -LiteralPath "$zip.sha256" }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::CreateFromDirectory(
        $appDir, $zip, [System.IO.Compression.CompressionLevel]::Optimal, $true
    )

    $temp = Join-Path ([System.IO.Path]::GetTempPath()) ('wslview-smoke-' + [guid]::NewGuid())
    $package = Join-Path $temp 'package'
    $workingDir = Join-Path $temp 'cwd'
    New-Item -ItemType Directory -Path $workingDir -Force | Out-Null
    try {
        Expand-Archive -LiteralPath $zip -DestinationPath $package
        if (-not (Test-Path -LiteralPath (Join-Path $package 'wslView/LICENSE') -PathType Leaf)) {
            throw 'O ZIP não contém o arquivo wslView/LICENSE.'
        }
        $exe = Join-Path $package 'wslView/wslView.exe'
        $report = Join-Path $workingDir 'wslview-smoke.txt'
        $process = Start-Process -FilePath $exe -ArgumentList '--smoke-test', ('"' + $report + '"') -WorkingDirectory $workingDir -PassThru
        if (-not $process.WaitForExit(30000)) {
            Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
            $process.WaitForExit()
            throw 'O executável não encerrou o smoke em 30 segundos.'
        }
        $result = if (Test-Path -LiteralPath $report) { (Get-Content -LiteralPath $report -Raw -Encoding UTF8).Trim() }
        if ($process.ExitCode -ne 0 -or $result -ne 'Janela inicializada e encerrada.') {
            throw "Smoke falhou (código $($process.ExitCode)): $result"
        }
        Write-Host "Smoke Windows x64: $result"
    } finally {
        Remove-Item -LiteralPath $temp -Recurse -Force
    }

    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
    [System.IO.File]::WriteAllText("$zip.sha256", "$hash  wslView-windows-x64.zip`n", [System.Text.Encoding]::ASCII)
} finally {
    Pop-Location
}
