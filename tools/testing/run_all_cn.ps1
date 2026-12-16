# Every CodeNodes suite on both Blender versions.
# Suites that need the GPU run windowed on a hidden desktop (WinSta0\CNTests): a real GPU context,
# but no window ever appears on the user's screen. Everything else runs in background mode (-b).
# Blender builds: -Blender 'path\to\blender.exe','path\to\other\blender.exe' (version read from each),
# default every "Blender X.Y" under C:\Program Files\Blender Foundation. -Deps: a folder of Python
# packages the plain suites import (numpy etc.), if your Python lacks them.
param([string]$Repo = "", [string[]]$Only = @(),
      [string[]]$Blender = @(), [string]$Python = "", [string]$Deps = "")
# powershell -File passes "a,b" as one string, so split the lists here.
$Blender = @($Blender | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$Only = @($Only | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Repo) { $Repo = (Resolve-Path (Join-Path $here "..\..")).Path }   # $PSScriptRoot can be empty in param()
Add-Type -Path "$here\HiddenRun.cs"
$py = if ($Python) { $Python } else { (Get-Command python -ErrorAction Stop).Source }
if ($Deps) { $env:PYTHONPATH = $Deps }
$T = "$Repo\tests"
New-Item -ItemType Directory -Force "$env:TEMP\codenodes-tests" | Out-Null
function Want($s) { return ($Only.Count -eq 0) -or ($Only -contains $s) }
foreach ($s in 'test_mesher.py', 'test_graph.py', 'test_rpc.py', 'test_shapes_vendored.py', 'test_noise_parity.py', 'test_shape_nodes_gaps.py', 'test_factory.py', 'test_decl.py') {
    if (-not (Want $s) -or -not (Test-Path "$T\$s")) { continue }
    $out = & $py "$T\$s" 2>&1 | Select-Object -Last 1
    "{0,-22} {1}" -f $s, $out
}
if (Want 'expressnode') {     # ExpressNode's own suite (pytest), no Blender
    $out = & $py -m pytest "$T\expressnode" -q -p no:cacheprovider 2>&1 | Select-Object -Last 1
    "{0,-22} {1}" -f 'expressnode', $out
}
if ($Blender.Count -eq 0) {
    $Blender = Get-ChildItem "$env:ProgramFiles\Blender Foundation\Blender *\blender.exe" -ErrorAction SilentlyContinue |
        ForEach-Object { $_.FullName }
}
if ($Blender.Count -eq 0) { throw "no Blender found; pass -Blender 'path\to\blender.exe'" }
$versions = @($Blender | ForEach-Object {
    $v = ((& $_ --version 2>$null | Select-Object -First 1) -replace '^Blender\s+', '').Trim()
    , @($v, $_)
})
$windowed = 'test_blender.py', 'test_nodes.py', 'test_bake.py', 'test_volume.py', 'test_particles.py', 'test_agent.py',
            'test_server.py', 'test_shape_blender.py', 'test_bake_nodes.py', 'test_gn_link.py', 'test_link.py',
            'test_gpu_nodes.py', 'test_modular.py', 'test_graph_chains.py', 'test_gpu_cache.py', 'test_lights.py', 'test_live_preview.py', 'test_galaxy.py', 'test_render_f12.py',
            'test_uses.py', 'test_lists.py', 'test_explode.py', 'test_groups.py', 'test_explode_ui.py'
$background = 'test_shape_v2_blender.py', 'test_shape_v3_blender.py', 'test_shape_nodes_blender.py', 'test_gn.py', 'test_gn_library.py', 'test_nodes_to_code.py', 'test_web.py', 'test_farm.py', 'test_factory_blender.py',
              'test_geonodes_library.py', 'test_node_reference.py', 'test_render_form.py', 'test_vgeo.py'
foreach ($v in $versions) {
    foreach ($s in $windowed) {
        if (-not (Want $s) -or -not (Test-Path "$T\$s")) { continue }
        $log = "$env:TEMP\codenodes-tests\all_$($v[0])_$s.log"
        $code = [HiddenRun]::Run("`"$($v[1])`" --factory-startup --enable-event-simulate --python `"$T\$s`"", $Repo, $log, 900000)
        if ($code -eq 9999) { $res = "TIMEOUT" }
        else { $res = ((Get-Content $log | Select-String 'ALL \d+ CHECKS|FAIL|^SKIPPED') | ForEach-Object { $_.Line }) -join ' | ' }
        "{0} {1,-22} {2}" -f $v[0], $s, $res
    }
    foreach ($s in $background) {
        if (-not (Want $s) -or -not (Test-Path "$T\$s")) { continue }
        $res = & $v[1] -b --factory-startup --python "$T\$s" 2>&1 | Select-String 'ALL \d+ CHECKS|^FAIL|^SKIPPED' | ForEach-Object { $_.Line }
        "{0} {1,-22} {2}" -f $v[0], $s, ($res -join ' | ')
    }
}
