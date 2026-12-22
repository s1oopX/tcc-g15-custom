param(
    [string]$Out = "D:\dev\tcc-g15-custom\logs\game-$((Get-Date -Format 'yyyyMMdd-HHmmss')).csv",
    [int]$Seconds = 1200
)
$ErrorActionPreference = 'SilentlyContinue'
$mo = New-Object System.Management.ManagementObject 'root\WMI:AWCCWmiMethodFunction.InstanceName="ACPI\\PNP0C14\\AWCC_0"'
function Call([string]$m,[uint32]$a2){ $in=$mo.GetMethodParameters($m); $in['arg2']=[uint32]$a2; $o=$mo.InvokeMethod($m,$in,[System.Management.InvokeMethodOptions]::new()); return $o['argr'] }
$cores = (Get-CimInstance Win32_ComputerSystem).NumberOfLogicalProcessors
$gpuQuery = 'temperature.gpu,power.draw,clocks.gr,clocks.mem,utilization.gpu,utilization.memory,clocks_throttle_reasons.active,clocks_throttle_reasons.sw_power_cap,clocks_throttle_reasons.hw_slowdown,clocks_throttle_reasons.hw_thermal_slowdown'
"t,cpu_c,gpu_c,cpu_rpm,gpu_rpm,cpu_mhz,cpu_util,gpu_c,gpu_w,gpu_mhz,gpu_util,gpu_mem_util,thr_active,thr_power,thr_hw,thr_thermal,proc" | Set-Content $Out -Encoding UTF8
$sw = [Diagnostics.Stopwatch]::StartNew()
$prev = Get-Process | Select-Object Id,ProcessName,CPU
$procSample = ''
while($sw.Elapsed.TotalSeconds -lt $Seconds) {
    $t = Get-Date -Format 'HH:mm:ss'
    $cpuC = Call 'Thermal_Information' 0x104
    $gpuC = Call 'Thermal_Information' 0x604
    $cpuR = Call 'Thermal_Information' 0x3205
    $gpuR = Call 'Thermal_Information' 0x3305
    $pi = Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -Filter "Name='_Total'"
    $cpuMHz = [math]::Round(2208 * $pi.PercentProcessorPerformance / 100)
    $cpuUtil = $pi.PercentProcessorTime
    $g = (nvidia-smi --query-gpu=$gpuQuery --format=csv,noheader,nounits 2>$null) -split ',\s*'
    if($g.Count -ge 10){ $gC=$g[0]; $gW=$g[1]; $gM=$g[2]; $gU=$g[4]; $gMm=$g[5]; $tA=$g[6]; $tP=$g[7]; $tH=$g[8]; $tT=$g[9] } else { $gC=$gW=$gM=$gU=$gMm=$tA=$tP=$tH=$tT='' }
    # top process by CPU over the last second (sampled every 5 s to keep overhead low)
    if(-not $procSample -or ($sw.Elapsed.TotalSeconds % 5) -lt 1){
        $cur = Get-Process | Select-Object Id,ProcessName,CPU
        $best = $null; $bestD = 0
        foreach($p in $cur){ $o=$prev | Where-Object Id -eq $p.Id; if($o -and $p.CPU -ne $null -and $o.CPU -ne $null){ $d=$p.CPU-$o.CPU; if($d -gt $bestD){ $bestD=$d; $best=$p.ProcessName } } }
        $prev = $cur
        if($best){ $procSample = "$best($([math]::Round($bestD,1)))" } else { $procSample='' }
    }
    "$t,$cpuC,$gpuC,$cpuR,$gpuR,$cpuMHz,$cpuUtil,$gC,$gW,$gM,$gU,$gMm,$tA,$tP,$tH,$tT,$procSample" | Add-Content $Out -Encoding UTF8
    Start-Sleep -Seconds 1
}
"done -> $Out"
