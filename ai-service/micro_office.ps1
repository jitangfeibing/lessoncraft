param(
    [Parameter(Mandatory)][ValidateSet('frames','voice')][string]$Action,
    [Parameter(Mandatory)][string]$Folder
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($Action -eq 'frames') {
    $existing = Get-Process -Name POWERPNT -ErrorAction SilentlyContinue
    $app = New-Object -ComObject PowerPoint.Application
    $presentation = $null
    try {
        $presentation = $app.Presentations.Open((Join-Path $Folder 'source.pptx'), -1, 0, 0)
        $aspect = $presentation.PageSetup.SlideWidth / $presentation.PageSetup.SlideHeight
        $width = [math]::Round([math]::Min(1280, 720 * $aspect))
        $height = [math]::Round([math]::Min(720, 1280 / $aspect))
        foreach ($slide in $presentation.Slides) {
            $target = Join-Path $Folder ("page-{0}.png" -f $slide.SlideIndex)
            $slide.Export($target, 'PNG', $width, $height)
        }
    } finally {
        if ($presentation) { $presentation.Close() }
        if (-not $existing -and $app.Presentations.Count -eq 0) { $app.Quit() }
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app)
    }
} else {
    Add-Type -AssemblyName System.Speech
    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
    try {
        $voice = $synth.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'zh-CN' } | Select-Object -First 1
        if (-not $voice) { throw 'A Windows zh-CN desktop voice is required.' }
        $synth.SelectVoice($voice.VoiceInfo.Name)
        $cues = Get-Content -LiteralPath (Join-Path $Folder 'cues.json') -Encoding UTF8 -Raw | ConvertFrom-Json
        foreach ($cue in $cues) {
            $synth.SetOutputToWaveFile((Join-Path $Folder ("voice-{0}.wav" -f $cue.page)))
            $synth.Speak([string]$cue.narration)
            $synth.SetOutputToNull()
        }
    } finally {
        $synth.Dispose()
    }
}
