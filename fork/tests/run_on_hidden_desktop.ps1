# Runs a program on a separate, invisible Windows desktop and waits for it to exit.
#
# Windows created on that desktop never appear on the desktop you are working on and cannot take
# keyboard focus from it. Use it for viewport tests that need a real Blender window.
#
#   powershell -File run_on_hidden_desktop.ps1 -CommandLine '"C:\path\blender.exe" --args ...' `
#       [-TimeoutSeconds 180] [-Environment @{ NAME = 'value' }]
#
# Exit code: the program's exit code, or 258 if it was stopped after the timeout.
param(
  [string]$CommandLine = "",
  # Alternative to -CommandLine: a text file holding the command line (avoids quoting problems).
  [string]$CommandLineFile = "",
  [int]$TimeoutSeconds = 180,
  [hashtable]$Environment = @{}
)

if ($CommandLineFile) { $CommandLine = (Get-Content -Raw $CommandLineFile).Trim() }
if (-not $CommandLine) { Write-Error "No command line given"; exit 2 }

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;

public static class HiddenDesktop {
  [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
  public struct STARTUPINFO {
    public int cb; public string lpReserved; public string lpDesktop; public string lpTitle;
    public int dwX; public int dwY; public int dwXSize; public int dwYSize;
    public int dwXCountChars; public int dwYCountChars; public int dwFillAttribute;
    public int dwFlags; public short wShowWindow; public short cbReserved2;
    public IntPtr lpReserved2; public IntPtr hStdInput; public IntPtr hStdOutput; public IntPtr hStdError;
  }
  [StructLayout(LayoutKind.Sequential)]
  public struct PROCESS_INFORMATION {
    public IntPtr hProcess; public IntPtr hThread; public int dwProcessId; public int dwThreadId;
  }
  [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
  public static extern IntPtr CreateDesktop(string lpszDesktop, IntPtr lpszDevice, IntPtr pDevmode,
                                            int dwFlags, uint dwDesiredAccess, IntPtr lpsa);
  [DllImport("user32.dll", SetLastError = true)]
  public static extern bool CloseDesktop(IntPtr hDesktop);
  [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
  public static extern bool CreateProcess(string lpApplicationName, string lpCommandLine,
                                          IntPtr lpProcessAttributes, IntPtr lpThreadAttributes,
                                          bool bInheritHandles, uint dwCreationFlags,
                                          IntPtr lpEnvironment, string lpCurrentDirectory,
                                          ref STARTUPINFO lpStartupInfo,
                                          out PROCESS_INFORMATION lpProcessInformation);
  [DllImport("kernel32.dll", SetLastError = true)]
  public static extern uint WaitForSingleObject(IntPtr hHandle, uint dwMilliseconds);
  [DllImport("kernel32.dll", SetLastError = true)]
  public static extern bool TerminateProcess(IntPtr hProcess, uint uExitCode);
  [DllImport("kernel32.dll", SetLastError = true)]
  public static extern bool GetExitCodeProcess(IntPtr hProcess, out uint lpExitCode);
  [DllImport("kernel32.dll", SetLastError = true)]
  public static extern bool CloseHandle(IntPtr hObject);

  public static int Run(string commandLine, int timeoutMs) {
    const uint GENERIC_ALL = 0x10000000;
    const uint CREATE_NO_WINDOW = 0x08000000;
    string name = "ForkBenchDesktop";
    IntPtr desktop = CreateDesktop(name, IntPtr.Zero, IntPtr.Zero, 0, GENERIC_ALL, IntPtr.Zero);
    if (desktop == IntPtr.Zero) {
      throw new Exception("CreateDesktop failed: " + Marshal.GetLastWin32Error());
    }
    try {
      STARTUPINFO si = new STARTUPINFO();
      si.cb = Marshal.SizeOf(typeof(STARTUPINFO));
      si.lpDesktop = name;
      PROCESS_INFORMATION pi;
      if (!CreateProcess(null, commandLine, IntPtr.Zero, IntPtr.Zero, false, CREATE_NO_WINDOW,
                         IntPtr.Zero, null, ref si, out pi)) {
        throw new Exception("CreateProcess failed: " + Marshal.GetLastWin32Error());
      }
      uint wait = WaitForSingleObject(pi.hProcess, (uint)timeoutMs);
      uint code = 258;
      if (wait != 0) {
        TerminateProcess(pi.hProcess, 258);
      }
      else {
        GetExitCodeProcess(pi.hProcess, out code);
      }
      CloseHandle(pi.hThread);
      CloseHandle(pi.hProcess);
      return (int)code;
    }
    finally {
      CloseDesktop(desktop);
    }
  }
}
'@

# The program gets its own temporary folder, unless the caller sets one. Blender writes its
# "Recover Last Session" file (quit.blend) to the temporary folder when it quits; with the
# user's own folder a test run would replace the session saved by their real Blender.
$testTemp = Join-Path ([IO.Path]::GetTempPath()) 'blender_fork_tests'
New-Item -ItemType Directory -Force -Path $testTemp | Out-Null
foreach ($name in 'TEMP', 'TMP') {
  if (-not $Environment.ContainsKey($name)) { $Environment[$name] = $testTemp }
}

$saved = @{}
foreach ($key in @($Environment.Keys)) {
  $saved[$key] = [Environment]::GetEnvironmentVariable($key)
  [Environment]::SetEnvironmentVariable($key, [string]$Environment[$key])
}
try {
  $code = [HiddenDesktop]::Run($CommandLine, $TimeoutSeconds * 1000)
}
finally {
  foreach ($key in $saved.Keys) {
    [Environment]::SetEnvironmentVariable($key, $saved[$key])
  }
}
exit $code
