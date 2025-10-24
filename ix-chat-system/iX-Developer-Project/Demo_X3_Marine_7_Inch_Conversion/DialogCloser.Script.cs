//--------------------------------------------------------------
// Press F1 to get help with using script.
// To access an object that is not located in the current class, start the call with Globals.
// When using events and timers be cautious not to generate memory leaks,
// please see the help for more information.
//---------------------------------------------------------------

namespace Neo.ApplicationFramework.Generated
{
    using System.Linq;

    public partial class DialogCloser
    {
        /// <summary>
        /// Helper method that closes all dialog screens except the ones sent as exceptions in the except parameter
        /// </summary>
        /// <param name="except">Dialog screesn that should not be closed.</param>
        public static void CloseDialogs(params string[] except)
        {
            if (!except.Any(x => x == nameof(Globals.DimmingMenuBrilliance)))
            {
                Globals.DimmingMenuBrilliance.Close();
            }
            if (!except.Any(x => x == nameof(Globals.DimmingMenuDayNight)))
            {
                Globals.DimmingMenuDayNight.Close();
            }
            if (!except.Any(x => x == nameof(Globals.AppChange)))
            {
                Globals.AppChange.Close();
            }
            if (!except.Any(x => x == nameof(Globals.Login)))
            {
                Globals.Login.Close();
            }
        }
    }
}