//--------------------------------------------------------------
// Press F1 to get help about using script.
// To access an object that is not located in the current class, start the call with Globals.
// When using events and timers be cautious not to generate memoryleaks,
// please see the help for more information.
//---------------------------------------------------------------

namespace Neo.ApplicationFramework.Generated
{
    public partial class About
    {
        private void About_Opened(System.Object sender, System.EventArgs e)
        {
            QRCodeHelper.InitializeQRCode(PictureBox, "#4C4C4C", "#96A9B9");
        }
    }
}