<#
.SYNOPSIS
Verificacao SOMENTE LEITURA e nao destrutiva do runtime OpenCode + Ollama (Qwen3-1.7B) no Windows.

.DESCRIPTION
- NAO instala programas.
- NAO baixa modelos.
- NAO inicia servicos.
- NAO altera configuracoes do Windows nem expoe segredos.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1
powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1 -SaveEvidence
powershell -ExecutionPolicy Bypass -File brain\scripts\check_brain_runtime.ps1 -LiveChat -SaveEvidence
#>
param(
    [switch]$LiveChat,
    [switch]$SaveEvidence
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
$env:PYTHONUTF8 = "1"
$env:PYTHONDONTWRITEBYTECODE = "1"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Resolve-Path (Join-Path $scriptDir "..\..")
Set-Location $repoRoot

Write-Host "[brain-check] Windows read-only check | LiveChat=$($LiveChat.IsPresent)"
Write-Host "[brain-check] Repositorio: $repoRoot"

# Pre-requisitos basico do host (somente leitura)
try {
    $osInfo = Get-CimInstance Win32_OperatingSystem
    $ramMb = [math]::Floor($osInfo.TotalVisibleMemorySize / 1024)
    Write-Host "[info] OS: $($osInfo.Caption) | RAM total: ${ramMb} MB (recomendado >= 8192 MB para 32K num_ctx)"
} catch {
    Write-Host "[aviso] Nao foi possivel ler RAM total via CIM."
}

$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) {
    $pyCmd = Get-Command python3 -ErrorAction SilentlyContinue
}
if (-not $pyCmd) {
    Write-Error "Python 3.11+ nao encontrado no PATH."
    exit 1
}

$liveFlag = if ($LiveChat.IsPresent) { "true" } else { "false" }
$saveFlag = if ($SaveEvidence.IsPresent) { "true" } else { "false" }
$payload = "{`"include_live_chat`": $liveFlag, `"save_evidence`": $saveFlag}"

$reportRaw = $payload | & $pyCmd.Source -m brain.cli diagnose
if ($LASTEXITCODE -ne 0 -or -not $reportRaw) {
    Write-Error "Falha ao obter saida JSON de brain.cli diagnose."
    exit 1
}

$data = ($reportRaw -join "`n") | ConvertFrom-Json
$pre = $data.prerequisites
$oc = $data.status.opencode
$ol = $data.status.ollama
$probe = $data.probe
$mem = $data.memory

Write-Host ""
Write-Host "=== DIAGNOSTICO DO CEREBRO (OpenCode + Ollama + Qwen3-1.7B) ==="
Write-Host "Estado geral        : $($data.overall_state)"
Write-Host "Resumo              : $($data.diagnostic_summary)"
Write-Host "SO / Arquitetura    : $($pre.os) $($pre.os_release) ($($pre.arch))"
Write-Host "Python              : $($pre.python_version)"
$hw = $pre.hardware_profile
Write-Host "RAM total (MB)      : $($pre.ram_total_mb) (recomendado >= $($pre.ram_recommended_mb))"
Write-Host "Disco livre (MB)    : $($pre.disk_free_mb) (recomendado >= $($pre.disk_recommended_mb))"
if ($hw) {
    Write-Host "Perfil hardware     : $($hw.label) ($($hw.profile_id))"
}
Write-Host "Binario ollama      : $(if ($pre.ollama_binary_found) { 'encontrado' } else { 'ausente' })"
Write-Host "Binario opencode    : $(if ($pre.opencode_binary_found) { 'encontrado' } else { 'ausente' })"
Write-Host "opencode.json       : $(if ($pre.opencode_config_exists) { 'ok' } else { 'ausente' })"
Write-Host "Modelfile 32k       : $(if ($pre.modelfile_exists) { 'ok' } else { 'ausente' })"
Write-Host "Ollama acessivel    : $($ol.reachable) ($($ol.url))"
Write-Host "Qwen no Ollama      : $($data.qwen_confirmed_in_ollama) (alvo=$($ol.target_model), base=$($ol.fallback_model))"
Write-Host "OpenCode saudavel   : $($oc.healthy) ($($oc.url))"
Write-Host "Conversa verificada : $($data.end_to_end_verified)"
Write-Host "Modelo verificado   : $($data.model_verified) ($($probe.model_check_outcome))"
if ($mem) {
    $memLabel = if ($mem.brain_chat_auto_memory_integrated) { 'integrada' } else { 'separada (manual)' }
    Write-Host "Memoria no chat     : $memLabel | episodios Markdown=$($mem.markdown_episodes_count)"
}

if ($probe.attempted) {
    Write-Host "Provedor reportado  : $($probe.provider_reported)"
    Write-Host "Modelo reportado    : $($probe.model_reported)"
    if ($null -ne $probe.latency_ms) {
        Write-Host "Latencia (ms)       : $($probe.latency_ms)"
    }
    if ($probe.tool_calls_detected) {
        $toolNames = ($probe.tool_call_names -join ", ")
        Write-Host "Ferramentas usadas  : SIM ($toolNames)"
    } else {
        Write-Host "Ferramentas usadas  : nao detectado"
    }
    if ($probe.reply_preview) {
        Write-Host "Trecho da resposta  : $($probe.reply_preview)"
    }
    if ($probe.error_code) {
        Write-Host "Codigo de erro      : $($probe.error_code)"
    }
}

if ($data.evidence_file) {
    Write-Host "Evidencia salva em  : $($data.evidence_file)"
}

if ($data.component_readiness -and $data.component_readiness.Count -gt 0) {
    Write-Host ""
    Write-Host "Prontidao por componente (5 estados oficiais):"
    foreach ($item in $data.component_readiness) {
        Write-Host "  - [$($item.status)] $($item.component): $($item.detail)"
    }
}

if ($pre.warnings -and $pre.warnings.Count -gt 0) {
    Write-Host ""
    Write-Host "Avisos de pre-requisitos:"
    foreach ($w in $pre.warnings) {
        Write-Host "  - $w"
    }
}

if ($data.next_steps -and $data.next_steps.Count -gt 0) {
    Write-Host ""
    Write-Host "Proximos passos:"
    foreach ($s in $data.next_steps) {
        Write-Host "  - $s"
    }
}

if ($data.overall_state -eq "conversation_verified_qwen" -and -not $probe.tool_calls_detected) {
    exit 0
}
exit 10
