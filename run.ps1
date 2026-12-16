param([switch]$Setup, [switch]$StartDatabases, [switch]$Stop)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$runtime = Join-Path $root '.runtime'
$stateFile = Join-Path $runtime 'app-processes.json'
Push-Location -LiteralPath $root

function Stop-App {
    if (-not (Test-Path -LiteralPath $stateFile)) { return }
    foreach ($item in (Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json)) {
        $process = Get-Process -Id $item.Id -ErrorAction SilentlyContinue
        if ($process -and $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $item.Ticks) {
            Stop-Process -Id $process.Id
        }
    }
    Remove-Item -LiteralPath $stateFile
}

function Invoke-Checked($executable, [string[]]$commandArgs) {
    & $executable @commandArgs
    if ($LASTEXITCODE -ne 0) { throw "Command failed: $executable" }
}

function Wait-Http($url) {
    for ($attempt = 0; $attempt -lt 35; $attempt++) {
        try { return Invoke-RestMethod -Uri $url -TimeoutSec 2 }
        catch { Start-Sleep -Milliseconds 800 }
    }
    throw "Service did not respond: $url. Check logs in .runtime."
}

function Start-AppProcess($name, $executable, $arguments, $workdir) {
    $process = Start-Process -FilePath $executable -ArgumentList $arguments -WorkingDirectory $workdir -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime "$name.log") -RedirectStandardError (Join-Path $runtime "$name.error.log")
    $script:apps += @{Id=$process.Id; Ticks=$process.StartTime.ToUniversalTime().Ticks.ToString()}
    ConvertTo-Json -InputObject @($script:apps) | Set-Content -LiteralPath $stateFile -Encoding UTF8
}

try {
    if ($Stop) { Stop-App; return }
    New-Item -ItemType Directory -Force $runtime | Out-Null
    Stop-App
    if (-not (Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }
    foreach ($line in (Get-Content -LiteralPath '.env' -Encoding UTF8)) {
        if ($line -match '^\s*([A-Za-z][A-Za-z0-9_]*)=(.*)$') {
            $key = $Matches[1]
            $value = $Matches[2].Trim()
            if ($key -match '^(MODEL_[A-Z_]+|PPT_[A-Z_]+|OCR_[A-Z_]+|MYSQL_[A-Z_]+|REDIS_[A-Z_]+|AI_PORT|JAVA_PORT|ADMIN_INITIAL_PASSWORD|TEACHER_INITIAL_PASSWORD)$') {
                [Environment]::SetEnvironmentVariable($key, $value, 'Process')
            }
        }
    }
    if (-not $env:MYSQL_PASSWORD -or $env:MYSQL_PASSWORD -eq 'change_me_db_password') {
        throw 'Set MYSQL_PASSWORD in .env before starting LessonCraft.'
    }
    if ($StartDatabases -and (-not $env:MYSQL_ROOT_PASSWORD -or $env:MYSQL_ROOT_PASSWORD -eq 'change_me_root_password')) {
        throw 'Set MYSQL_ROOT_PASSWORD in .env before starting MySQL with Compose.'
    }
    foreach ($key in @('ADMIN_INITIAL_PASSWORD','TEACHER_INITIAL_PASSWORD')) {
        if (-not [Environment]::GetEnvironmentVariable($key, 'Process')) {
            $password = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(16)).ToLowerInvariant()
            Add-Content -LiteralPath '.env' -Value "$key=$password" -Encoding UTF8
            [Environment]::SetEnvironmentVariable($key, $password, 'Process')
        }
    }
    if (-not $env:AI_PORT) { $env:AI_PORT = '8000' }
    if (-not $env:JAVA_PORT) { $env:JAVA_PORT = '8080' }
    $env:AI_URL = "http://127.0.0.1:$env:AI_PORT"
    $env:JAVA_API_URL = "http://127.0.0.1:$env:JAVA_PORT"
    $env:PYTHONIOENCODING = 'utf-8'
    foreach ($port in @([int]$env:AI_PORT, [int]$env:JAVA_PORT, 5173)) {
        if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) {
            throw "App port $port is already in use."
        }
    }

    if ($StartDatabases) {
        Invoke-Checked 'docker.exe' @('compose','up','-d','--wait')
    }
    $python = Join-Path $root '.venv/Scripts/python.exe'
    $jar = 'backend/target/lessoncraft-backend-0.1.0.jar'
    if ($Setup -or -not (Test-Path $jar) -or -not (Test-Path $python) -or -not (Test-Path 'frontend/node_modules/vite/bin/vite.js')) {
        if (-not (Test-Path $python)) { Invoke-Checked 'python.exe' @('-m','venv','.venv') }
        Invoke-Checked $python @('-m','pip','install','-r','ai-service/requirements.txt')
        Invoke-Checked 'npm.cmd' @('--prefix','frontend','ci','--no-audit','--no-fund')
        $maven = Get-Command mvn.cmd -ErrorAction SilentlyContinue
        if ($maven) {
            $mavenExe = $maven.Source
        } else {
            $mavenExe = Join-Path $root '.tools/apache-maven-3.9.11/bin/mvn.cmd'
            if (-not (Test-Path $mavenExe)) {
                New-Item -ItemType Directory -Force '.tools' | Out-Null
                $uri = 'https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.9.11/apache-maven-3.9.11-bin.zip'
                Invoke-WebRequest -Uri $uri -OutFile '.tools/maven.zip'
                Expand-Archive -LiteralPath '.tools/maven.zip' -DestinationPath '.tools' -Force
            }
        }
        Invoke-Checked $mavenExe @('-B','-ntp','-f','backend/pom.xml','clean','package')
    }

    $script:apps = @()
    $javaSettings = & java.exe -XshowSettings:properties -version 2>&1 | ForEach-Object { $_.ToString() }
    $javaProperty = $javaSettings | Where-Object { $_ -match '^\s*java\.home\s*=' } | Select-Object -First 1
    if (-not $javaProperty) { throw 'Java 17 or later is required.' }
    $javaRuntime = Join-Path (($javaProperty -split '=',2)[1].Trim()) 'bin/java.exe'
    try {
        Start-AppProcess 'ai' $python @('-m','uvicorn','main:app','--app-dir','ai-service','--host','127.0.0.1','--port',$env:AI_PORT) $root
        Wait-Http "$env:AI_URL/health" | Out-Null
        Start-AppProcess 'java' $javaRuntime @('-jar',$jar) $root
        $apiHealth = Wait-Http "$env:JAVA_API_URL/api/health"
        if ($apiHealth.redis -ne 'ok') { throw "Redis is unavailable. Check the REDIS settings in .env." }
        Start-AppProcess 'frontend' 'node.exe' @('node_modules/vite/bin/vite.js','--host','127.0.0.1','--port','5173','--strictPort') (Join-Path $root 'frontend')
        Wait-Http 'http://127.0.0.1:5173/' | Out-Null
        Write-Output 'LessonCraft workbench: http://127.0.0.1:5173/'
    } catch {
        Stop-App
        throw
    }
} finally {
    Pop-Location
}
