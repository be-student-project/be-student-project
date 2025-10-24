//--------------------------------------------------------------
// Press F1 to get help with using script.
// To access an object that is not located in the current class, start the call with Globals.
// When using events and timers be cautious not to generate memory leaks,
// please see the help for more information.
//---------------------------------------------------------------

namespace Neo.ApplicationFramework.Generated
{
    using QRCoder;
    using System.Drawing;
    using System.Windows.Forms;

    public partial class QRCodeHelper
    {
        /// <summary>
        /// Helper method that initalizes the QRCode generator from the nuget
        /// </summary>
        public static void InitializeQRCode(PictureBox pictureBox, string foregroundColor, string backgroundColor)
        {
            using (QRCodeGenerator qrGenerator = new QRCodeGenerator())
            using (QRCodeData qrCodeData = qrGenerator.CreateQrCode("www.beijerelectronics.com", QRCodeGenerator.ECCLevel.Q))
            using (QRCode qrCode = new QRCode(qrCodeData))
            {
                Color qrForeground = ColorTranslator.FromHtml(foregroundColor);
                Color qrBackground = ColorTranslator.FromHtml(backgroundColor);
                Bitmap qrCodeImage = qrCode.GetGraphic(5, qrForeground, qrBackground, false); //true if need padding
                pictureBox.SizeMode = PictureBoxSizeMode.StretchImage;
                pictureBox.Dock = DockStyle.Fill;
                pictureBox.Image = qrCodeImage;
            }
        }

        /// <summary>
        /// Helper method that initalizes the QRCode generator from the nuget
        /// </summary>
        public static void InitializeQRCode(PictureBox pictureBox)
        {
            using (QRCodeGenerator qrGenerator = new QRCodeGenerator())
            using (QRCodeData qrCodeData = qrGenerator.CreateQrCode("www.beijerelectronics.com", QRCodeGenerator.ECCLevel.Q))
            using (QRCode qrCode = new QRCode(qrCodeData))
            {
                Bitmap qrCodeImage = qrCode.GetGraphic(5);
                pictureBox.SizeMode = PictureBoxSizeMode.StretchImage;
                pictureBox.Dock = DockStyle.Fill;
                pictureBox.Image = qrCodeImage;
            }
        }
    }
}