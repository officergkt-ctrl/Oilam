using OpenCvSharp;
namespace LenovoBacklightManager.Services;

// Samples one frame locally. Frames are never saved or uploaded.
public sealed class WebcamLightMeter : IDisposable
{
    public double? SampleBrightness(int cameraIndex = 0)
    {
        using var camera = new VideoCapture(cameraIndex);
        if (!camera.IsOpened()) return null;
        using var frame = new Mat();
        if (!camera.Read(frame) || frame.Empty()) return null;
        using var gray = new Mat();
        Cv2.CvtColor(frame, gray, ColorConversionCodes.BGR2GRAY);
        return Cv2.Mean(gray).Val0;
    }
    public void Dispose() { }
}