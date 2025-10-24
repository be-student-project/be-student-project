//--------------------------------------------------------------
// Press F1 to get help with using script.
// To access an object that is not located in the current class, start the call with Globals.
// When using events and timers be cautious not to generate memory leaks,
// please see the help for more information.
//---------------------------------------------------------------

namespace Neo.ApplicationFramework.Generated
{
    using System.Drawing;

    public partial class ThemeVariables
    {
        public static readonly Color NightBackground = ColorTranslator.FromHtml("#806B00");
        public static readonly Color NightForeground = ColorTranslator.FromHtml("#806B00");
        public static readonly Color DuskBackground = ColorTranslator.FromHtml("#4C4C4C");
        public static readonly Color DuskForeground = ColorTranslator.FromHtml("#575757");
        public static readonly Color DayBackground = ColorTranslator.FromHtml("#FCFCFC");
        public static readonly Color DayForeground = ColorTranslator.FromHtml("#325B9A");
        public static readonly Color BrightDayBackground = ColorTranslator.FromHtml("#FFFFFF");
        public static readonly Color BrightDayForeground = ColorTranslator.FromHtml("#0000FF");

        public static readonly int Dusk = 0;
        public static readonly int BrightDay = 1;
        public static readonly int Day = 2;
        public static readonly int Night = 3;
    }
}