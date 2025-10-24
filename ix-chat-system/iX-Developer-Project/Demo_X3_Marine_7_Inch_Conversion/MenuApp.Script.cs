//--------------------------------------------------------------
// Press F1 to get help with using script.
// To access an object that is not located in the current class, start the call with Globals.
// When using events and timers be cautious not to generate memory leaks,
// please see the help for more information.
//---------------------------------------------------------------

namespace Neo.ApplicationFramework.Generated
{
    public partial class MenuApp
    {
        private void MenuApp_Closing(System.Object sender, System.ComponentModel.CancelEventArgs e)
        {
            DialogCloser.CloseDialogs(string.Empty);
        }
    }
}