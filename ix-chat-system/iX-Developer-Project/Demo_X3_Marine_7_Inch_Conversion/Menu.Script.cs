//--------------------------------------------------------------
// Press F1 to get help about using script.
// To access an object that is not located in the current class, start the call with Globals.
// When using events and timers be cautious not to generate memoryleaks,
// please see the help for more information.
//---------------------------------------------------------------

namespace Neo.ApplicationFramework.Generated
{
    public partial class Menu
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
    }
}