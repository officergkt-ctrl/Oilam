using LenovoBacklightManager.Services;
using Microsoft.Win32;
using System.Windows;
using System.Windows.Threading;

namespace LenovoBacklightManager;

public partial class MainWindow : Window
{
    private readonly EnergyDrvController _device = new();
    private readonly WebcamLightMeter _camera = new();
    private readonly DispatcherTimer _timer = new() { Interval = TimeSpan.FromSeconds(20) };
    private bool _connected;
    private int? _lastSet;

    public MainWindow()
    {
        InitializeComponent();
        StartupCheck.IsChecked = IsStartupEnabled();
        _timer.Tick += (_, _) => ApplyAutomation();
        _timer.Start();
        CheckDevice();
        Microsoft.Win32.SystemEvents.PowerModeChanged += PowerModeChanged;
        Closed += (_, _) => { _timer.Stop(); Microsoft.Win32.SystemEvents.PowerModeChanged -= PowerModeChanged; _device.Dispose(); _camera.Dispose(); };
    }

    private void Check_Click(object sender, RoutedEventArgs e) => CheckDevice();
    private void CheckDevice()
    {
        _connected = _device.TryConnect(out string message);
        StatusText.Text = message;
        bool enabled = _connected && _device.TryGetLevel(out _);
        OffButton.IsEnabled = LowButton.IsEnabled = HighButton.IsEnabled = enabled;
        if (!enabled && _connected) StatusText.Text += " The returned state is not a supported mapping; manual controls are disabled.";
    }
    private void Set(int level)
    {
        if (!_connected) return;
        if (_device.TrySetLevel(level, out string msg)) { _lastSet = level; StatusText.Text = msg; }
        else StatusText.Text = "Could not change backlight: " + msg;
    }
    private void Off_Click(object s, RoutedEventArgs e) => Set(0);
    private void Low_Click(object s, RoutedEventArgs e) => Set(1);
    private void High_Click(object s, RoutedEventArgs e) => Set(2);
    private void SettingsChanged(object sender, RoutedEventArgs e) => ApplyAutomation();

    private void ApplyAutomation()
    {
        if (!_connected) return;
        DateTime now = DateTime.Now;
        if (ScheduleCheck.IsChecked == true && TryTime(ScheduleOn.Text, out var on) && TryTime(ScheduleOff.Text, out var off))
        {
            bool active = on <= off ? now.TimeOfDay >= on && now.TimeOfDay < off : now.TimeOfDay >= on || now.TimeOfDay < off;
            SetIfChanged(active ? 2 : 0); return;
        }
        if (AutoCheck.IsChecked == true && TryTime(DayStart.Text, out var day) && TryTime(NightStart.Text, out var night))
        {
            bool isDay = day <= night ? now.TimeOfDay >= day && now.TimeOfDay < night : now.TimeOfDay >= day || now.TimeOfDay < night;
            int target = isDay ? 2 : 1;
            if (CameraCheck.IsChecked == true)
            {
                double? sample = _camera.SampleBrightness();
                if (sample.HasValue && sample.Value < 65) target = 1;
            }
            SetIfChanged(target);
        }
        else if (KeepCheck.IsChecked == true && _lastSet.HasValue) Set(_lastSet.Value);
    }
    private void SetIfChanged(int level) { if (_lastSet != level) Set(level); }
    private static bool TryTime(string value, out TimeSpan time) => TimeSpan.TryParseExact(value, @"hh\:mm", null, out time);

    private void Camera_Click(object sender, RoutedEventArgs e)
    {
        double? value = _camera.SampleBrightness();
        CameraStatus.Text = value.HasValue ? $"Approximate image brightness: {value.Value:F0}/255 (not lux)." : "Could not read a webcam frame. Check camera access and close other camera apps.";
    }
    private void Startup_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run", true)!;
            string exe = Environment.ProcessPath ?? System.IO.Path.Combine(AppContext.BaseDirectory, "LenovoBacklightManager.exe");
            if (StartupCheck.IsChecked == true) key.SetValue("LenovoBacklightManager", $"\"{exe}\"");
            else key.DeleteValue("LenovoBacklightManager", false);
        }
        catch (Exception ex) { System.Windows.MessageBox.Show("Could not update startup setting: " + ex.Message, "Lenovo Backlight Manager"); StartupCheck.IsChecked = IsStartupEnabled(); }
    }
    private static bool IsStartupEnabled()
    {
        using var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run", false);
        return key?.GetValue("LenovoBacklightManager") is not null;
    }
    private void PowerModeChanged(object? sender, Microsoft.Win32.PowerModeChangedEventArgs e)
    {
        if (e.Mode == Microsoft.Win32.PowerModes.Resume) Dispatcher.BeginInvoke(CheckDevice);
    }
}