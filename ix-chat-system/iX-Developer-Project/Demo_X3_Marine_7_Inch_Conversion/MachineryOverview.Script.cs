//--------------------------------------------------------------
// Press F1 to get help about using script.
// To access an object that is not located in the current class, start the call with Globals.
// When using events and timers be cautious not to generate memoryleaks,
// please see the help for more information.
//---------------------------------------------------------------


using Neo.ApplicationFramework.Interfaces;

namespace Neo.ApplicationFramework.Generated
{
    public partial class MachineryOverview
    {
        private void MultiPicture4_MouseUp(System.Object sender, System.Windows.Forms.MouseEventArgs e)
        {
            if (Globals.Tags.WindDirection.Value > 7)
            {
                Globals.Tags.WindDirection.Value = 0;
            }
        }

        private void MultiPicture3_MouseUp(System.Object sender, System.Windows.Forms.MouseEventArgs e)
        {
            if (Globals.Tags.CurrentDirection.Value > 7)
            {
                Globals.Tags.CurrentDirection.Value = 0;
            }
        }

        private void Text10_MouseUp(System.Object sender, System.Windows.Forms.MouseEventArgs e)
        {
            if (Globals.Tags.Generator1Status.Value > 3)
            {
                Globals.Tags.Generator1Status.Value = 0;
            }
        }

        private void MachineryOverview_Opened(System.Object sender, System.EventArgs e)
        {
            Globals.Tags.theme.ValueChange += Theme_InitializeQRCode;

            // Execute to initialize the QRCode for the current theme when opening the screen
            Theme_InitializeQRCode(sender, null);
        }

        private void MainPropulsionLeft_ValueChanged(System.Object sender, Core.Api.DataSource.ValueChangedEventArgs e)
        {
            var value = Propulsion.SetPropulsionValue((VariantValue)e.Value, bar2, MainPropulsionLeft);
        }

        private void MainPropulsionRight_ValueChanged(System.Object sender, Core.Api.DataSource.ValueChangedEventArgs e)
        {
            Propulsion.SetPropulsionValue((VariantValue)e.Value, bar1, MainPropulsionRight);
        }

        private void Theme_InitializeQRCode(System.Object sender, Core.Api.DataSource.ValueChangedEventArgs e)
        {
            /*if (Globals.Tags.theme.Value == 0)
            {
                QRCodeHelper.InitializeQRCode(PictureBox, "#33BBFF", "#404040");
            }
            else if (Globals.Tags.theme.Value == 1)
            {
                QRCodeHelper.InitializeQRCode(PictureBox, "#0000FF", "#FFFFFF");
            }
            else if (Globals.Tags.theme.Value == 2)
            {
                QRCodeHelper.InitializeQRCode(PictureBox, "#325B9A", "#F7F7F7");
            }
            else
            {
                QRCodeHelper.InitializeQRCode(PictureBox, "#004D00", "#000000");
            }*/
        }
    }
}