param(
    [string]$Python = "python",
    [switch]$Audit
)

$ErrorActionPreference = "Stop"
$env:QT_QPA_PLATFORM = "offscreen"

# Windows PowerShell 5 + ErrorActionPreference=Stop turns a native command's
# FIRST stderr line into a terminating NativeCommandError, whatever the exit
# code. pip_audit warns, compileall walks .venv (third-party SyntaxWarnings),
# pytest may log to stderr. None of that is a gate failure. Every gate runs
# through this helper: stderr is merged into the stream, the real exit code is
# the verdict.
function Invoke-Gate {
    param([Parameter(Mandatory)][scriptblock]$Gate)
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & $Gate 2>&1 | ForEach-Object { Write-Output "$_" }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $saved
    if ($code -ne 0) { exit $code }
}

Invoke-Gate { & $Python -m pytest -q }

Invoke-Gate { & $Python -m compileall -q . }

Invoke-Gate { & $Python -c "import api, asset_cache, audio, audio_capture, audio_recorder, brand, brand_migration, config, credential_store, cuda_libs, cuda_runtime, diagnostics, filetranscribe, hotkey, i18n, livespeech, localspeech, media_tools, meeting, notes, ocr, update, operation, overlay, paste, screen_recorder, screenshot_capture, settings_ui, sounds, startup, theme, tinyasr_speech, trayicon, vad, verbatim, window_targets, wordarc, worker; print('all imports ok')" }

$Iss = Get-Content -LiteralPath (Join-Path $PSScriptRoot "installer\wordarc.iss") -Raw
foreach ($marker in @('PrivilegesRequired=admin', 'UsePreviousAppDir=no', 'ArchitecturesInstallIn64BitMode=x64compatible', 'SetupLogging=yes', 'WORDARC_READY', 'CleanOldPortable', 'runasoriginaluser', 'OutputBaseFilename=WordArc-{#AppVersion}', 'GetEnv("WORDARC_VERSION")', 'GetEnv("WORDARC_VERSION_NUM")')) {
    if ($Iss -notmatch [regex]::Escape($marker)) { throw "installer/wordarc.iss marker eksik: $marker" }
}
Write-Host "Installer markers ok." -ForegroundColor Green

if ($Audit) {
    # requirements-lock.txt + requirements-cuda.txt contain the complete,
    # exactly pinned runtime set (CUDA DLL'leri dahil); avoid re-resolving
    # large GUI wheels during every release build.
    # CVE-2026-137940 (Pillow 13.0.0 ImageMath integer division/modulo hardware
    # exception): no fixed release exists yet and WordArc never imports
    # PIL.ImageMath, so the audit gate waives this single ID explicitly.
    Invoke-Gate { & $Python -m pip_audit -r requirements-lock.txt -r requirements-cuda.txt --no-deps --disable-pip `
        --vulnerability-service osv --timeout 15 --progress-spinner off --ignore-vuln CVE-2026-137940 }
    # SBOM covers both runtime files (not only the lockfile).
    $SbomReq = Join-Path ([IO.Path]::GetTempPath()) "wordarc-sbom-requirements.txt"
    Get-Content requirements-lock.txt, requirements-cuda.txt | Set-Content $SbomReq
    Invoke-Gate { & $Python -m cyclonedx_py requirements $SbomReq `
        --output-reproducible --output-file sbom.json }
    Remove-Item $SbomReq -ErrorAction SilentlyContinue
}

Write-Host "Checks passed." -ForegroundColor Green
