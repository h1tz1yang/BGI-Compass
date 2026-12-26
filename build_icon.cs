// Build-only helper. Encode each ICO frame as a transparent PNG with Windows GDI+.
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;

internal static class BuildIcon
{
    private static byte[] Frame(Image source, int size)
    {
        using (var pixels = new Bitmap(size, size, PixelFormat.Format32bppArgb))
        using (var buffer = new MemoryStream())
        {
            using (var g = Graphics.FromImage(pixels))
            {
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                g.PixelOffsetMode = PixelOffsetMode.Half;
                g.DrawImage(source, new Rectangle(0, 0, size, size),
                            0, 0, source.Width, source.Height, GraphicsUnit.Pixel);
            }
            pixels.Save(buffer, ImageFormat.Png);
            return buffer.ToArray();
        }
    }

    private static void Main(string[] args)
    {
        int[] sizes = { 16, 20, 24, 32, 40, 48, 64, 96, 128 };
        using (var source = Image.FromFile(args[0]))
        using (var writer = new BinaryWriter(File.Create(args[1])))
        {
            writer.Write((ushort)0);
            writer.Write((ushort)1);
            writer.Write((ushort)sizes.Length);
            int offset = 6 + 16 * sizes.Length;
            foreach (int size in sizes)
            {
                byte[] png = Frame(source, size);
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
