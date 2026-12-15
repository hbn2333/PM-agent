# Local check of the 042_new Z solver on one homogeneous, 8 x 8 x 16 domain.
[CmdletBinding()]
param(
    [string]$SourcePath = 'D:\code\LB_conduct_anisotropism\042_new\cpp\mpi_thermal_anisotropy_z.cpp'
)
$ErrorActionPreference = 'Stop'
$utf8 = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = $utf8
$root = Join-Path (Split-Path -Parent $PSScriptRoot) '.runtime\lbm'
$runId = [guid]::NewGuid().ToString('N')
$folder = Join-Path $root $runId
$build = 'D:\carbonfoam\benchmarks\note7\01_single_straight_rod\solver\build.cmd'
$mpi = 'C:\Program Files (x86)\MSMPI\Bin\mpiexec.exe'
$result = [ordered]@{ok=$false; detail=''; run_id=$runId; cells=0; max_abs_error=$null}
try {
    New-Item -ItemType Directory -Path $folder | Out-Null
    foreach ($file in @($SourcePath, $build, $mpi)) {
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
            throw "缺少本机文件 $file"
        }
    }
    $source = (Resolve-Path -LiteralPath $SourcePath).ProviderPath
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $result.source_sha256 = [BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($source))).Replace('-', '')
    } finally { $sha.Dispose() }
    # The Linux header is unused. Only the per-run copy is adapted to MSVC.
    Get-Content -LiteralPath $SourcePath -Encoding UTF8 |
        Where-Object { $_ -ne '#include <unistd.h>' } |
        Set-Content -LiteralPath (Join-Path $folder 'mpi_thermal_local.cpp') -Encoding UTF8
    Copy-Item -LiteralPath $build -Destination $folder
    Push-Location -LiteralPath $folder
    try {
        & .\build.cmd > build.log 2>&1
        if ($LASTEXITCODE -ne 0) { throw 'MSVC 编译失败，请检查本次运行的 build.log。' }
        # Input is x, y, z with z fastest and a one-cell halo on every side.
        Set-Content -LiteralPath data0000.dat -Value (@('0 0 1.57079632679') * (10*10*18)) -Encoding ascii
        & $mpi -n 1 .\lbm.exe --input-dir . --output-dir run --tx 8 --ty 8 --tz 16 --px 1 --py 1 --pz 1 --max-steps 500 --output-every 500 > solver.log 2>&1
        if ($LASTEXITCODE -ne 0) { throw '本机 MPI 求解失败，请检查本次运行的 solver.log。' }
        $rows = Get-Content -LiteralPath 'run\LBM_500\Proc0.dat' -Encoding ascii
        $result.cells = $rows.Count
        if ($rows.Count -ne 1024) { throw "预期 1024 个内部节点，实际为 $($rows.Count)。" }
        $err = 0.0
        for ($i = 0; $i -lt $rows.Count; $i++) {
            $cols = $rows[$i].Trim() -split '\s+'
            if ($cols.Count -ne 2 -or $cols[1] -ne '0') { throw "节点 $i 的输出格式或均匀材料标记异常。" }
            $t = [double]::Parse($cols[0], [cultureinfo]::InvariantCulture)
            if ([double]::IsNaN($t) -or [double]::IsInfinity($t)) { throw "节点 $i 的温度不是有限值。" }
            # The output is ordered by increasing z, with 64 cells on each plane.
            $expected = 1 - ([math]::Floor($i / 64) + 0.5) / 16
            $err = [math]::Max($err, [math]::Abs($t - $expected))
        }
        $result.max_abs_error = $err
        if ($err -ge 1e-6) { throw "温度最大绝对误差 $err 未低于 1e-6。" }
        $result.ok = $true
        $result.detail = "均匀导热体 8×8×16，单进程，编号 500。1024 个节点与线性温度解的最大绝对误差为 $err（按输出精度）。仅验证本机小算例。"
    } finally {
        Pop-Location
    }
} catch {
    $result.detail = $_.Exception.Message
}
$json = $result | ConvertTo-Json -Compress
[IO.File]::WriteAllText((Join-Path $folder 'summary.json'), $json, $utf8)
$pending = Join-Path $root "$runId.tmp"
$latest = Join-Path $root 'summary.json'
[IO.File]::WriteAllText($pending, $json, $utf8)
try {
    [IO.File]::Move($pending, $latest)
} catch [System.IO.IOException] {
    if (-not [IO.File]::Exists($latest)) { throw }
    [IO.File]::Replace($pending, $latest, [System.Management.Automation.Language.NullString]::Value)
}
Write-Output $json
if (-not $result.ok) { exit 1 }
exit 0
