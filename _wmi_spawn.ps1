param(
    [Parameter(Mandatory=$true)][string]$Cmd,
    [Parameter(Mandatory=$true)][string]$Dir
)
$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
    CommandLine     = $Cmd
    CurrentDirectory = $Dir
}
"PID=$($r.ProcessId) RC=$($r.ReturnValue)"
if ($r.ReturnValue -ne 0) { exit 1 }
