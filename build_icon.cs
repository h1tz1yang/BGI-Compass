// Build-only helper. Encode each ICO frame as a transparent PNG with Windows GDI+.
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;

internal static class BuildIcon
{
    private static byte[] Frame(int size)
    {
        using (var pixels = new Bitmap(size, size, PixelFormat.Format32bppArgb))
        using (var buffer = new MemoryStream())
        {
            using (var g = Graphics.FromImage(pixels))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.ScaleTransform(size / 48f, size / 48f);
                using (var brush = new LinearGradientBrush(new Point(4, 4), new Point(42, 44),
                    Color.FromArgb(164, 244, 255), Color.FromArgb(48, 114, 214)))
                using (var ring = new Pen(brush, 5))
                {
                    g.DrawEllipse(ring, 4, 4, 40, 40);
                    g.FillPolygon(brush, new Point[] {new Point(35, 12), new Point(28, 28),
                        new Point(13, 36), new Point(20, 20)});
                    g.FillEllipse(Brushes.White, 21, 21, 6, 6);
                }
            }
            pixels.Save(buffer, ImageFormat.Png);
            return buffer.ToArray();
        }
    }

    private static void Main(string[] args)
    {
        int[] sizes = { 16, 20, 24, 32, 40, 48, 64, 96, 128 };
        using (var writer = new BinaryWriter(File.Create(args[0])))
        {
            writer.Write((ushort)0);
            writer.Write((ushort)1);
            writer.Write((ushort)sizes.Length);
            int offset = 6 + 16 * sizes.Length;
            foreach (int size in sizes)
            {
                byte[] png = Frame(size);
                writer.Write((byte)size);
                writer.Write((byte)size);
                writer.Write((ushort)0);
                writer.Write((ushort)1);
                writer.Write((ushort)32);
                writer.Write(png.Length);
                writer.Write(offset);
                long next = writer.BaseStream.Position;
                writer.BaseStream.Position = offset;
                writer.Write(png);
                writer.BaseStream.Position = next;
                offset += png.Length;
            }
        }
    }
}
