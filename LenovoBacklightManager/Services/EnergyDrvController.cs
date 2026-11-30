using Microsoft.Win32.SafeHandles;
using System.ComponentModel;
using System.Runtime.InteropServices;

namespace LenovoBacklightManager.Services;

// Experimental interface based on community reverse engineering. No driver is installed.
// Only use if the Lenovo EnergyDrv device is already present. Unknown responses are rejected.
public sealed class EnergyDrvController : IDisposable
{
    private const uint Ioctl = 0x83102144;
    private const uint GetCommand = 0x32;
    private const uint SetCommand = 0x33;
    private const uint ShareReadWrite = 0xC0000000;
    private SafeFileHandle? _handle;

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateFile(string name, uint access, uint share, IntPtr security, uint creation, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool DeviceIoControl(SafeFileHandle h, uint code, ref uint input, uint inputSize, out uint output, uint outputSize, out uint returned, IntPtr overlapped);

    public bool TryConnect(out string message)
    {
        _handle?.Dispose();
        _handle = CreateFile("\\\\.\\EnergyDrv", ShareReadWrite, 0, IntPtr.Zero, 3, 0, IntPtr.Zero);
        if (_handle.IsInvalid) { int e = Marshal.GetLastWin32Error(); _handle.Dispose(); _handle = null; message = $"Lenovo EnergyDrv is not available (Windows error {e})."; return false; }
        if (!TryGetRaw(out uint raw)) { message = "EnergyDrv opened, but its backlight response was not recognized. Controls remain disabled."; return false; }
        message = $"EnergyDrv detected. Current state: {DescribeRaw(raw)}. This interface is experimental.";
        return true;
    }

    public bool TryGetLevel(out int level)
    {
        level = -1;
        if (!TryGetRaw(out uint raw)) return false;
        level = DecodeLevel(raw);
        return level >= 0;
    }

    public bool TrySetLevel(int level, out string message)
    {
        if (level is < 0 or > 2) { message = "Unsupported level."; return false; }
        if (_handle is null || _handle.IsInvalid) { message = "EnergyDrv is not connected."; return false; }
        uint input = ((uint)level << 16) | SetCommand;
        if (!DeviceIoControl(_handle, Ioctl, ref input, 4, out _, 4, out _, IntPtr.Zero)) { message = new Win32Exception(Marshal.GetLastWin32Error()).Message; return false; }
        Thread.Sleep(150);
        if (!TryGetLevel(out int actual) || actual != level) { message = "The device did not confirm the requested level."; return false; }
        message = "Backlight setting confirmed.";
        return true;
    }

    private bool TryGetRaw(out uint raw)
    {
        raw = 0;
        if (_handle is null || _handle.IsInvalid) return false;
        uint input = GetCommand;
        return DeviceIoControl(_handle, Ioctl, ref input, 4, out raw, 4, out uint returned, IntPtr.Zero) && returned >= 4;
    }

    private static int DecodeLevel(uint value) => value switch
    {
        0x00000001 or 0x00010001 => 0,
        0x00000003 or 0x00010003 => 1,
        0x00000005 or 0x00010005 => 2,
        _ => -1
    };
    private static string DescribeRaw(uint value) => DecodeLevel(value) switch { 0 => "Off", 1 => "Low", 2 => "High", _ => $"Unknown (0x{value:X8})" };
    public void Dispose() { _handle?.Dispose(); _handle = null; }
}