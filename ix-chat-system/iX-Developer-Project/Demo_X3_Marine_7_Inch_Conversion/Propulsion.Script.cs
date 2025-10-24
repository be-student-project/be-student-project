//--------------------------------------------------------------
// Press F1 to get help with using script.
// To access an object that is not located in the current class, start the call with Globals.
// When using events and timers be cautious not to generate memory leaks,
// please see the help for more information.
//---------------------------------------------------------------

namespace Neo.ApplicationFramework.Generated
{
    using System.Windows.Forms;
    using System;
    using System.Drawing;
    using Neo.ApplicationFramework.Tools;
    using Neo.ApplicationFramework.Common.Graphics.Logic;
    using Neo.ApplicationFramework.Controls;
    using Neo.ApplicationFramework.Interfaces;
    using Neo.ApplicationFramework.Controls.Script;

    public partial class Propulsion
    {
        public static int SetPropulsionValue(VariantValue tagValue, ShapeCFAdapter bar, AnalogNumericCFAdapter input)
        {
            // Limit out of bounds values
            if (tagValue > 100)
            {
                tagValue = 100;
                input.Value = tagValue;
            }
            if (tagValue < -95)
            {
                tagValue = -95;
                input.Value = tagValue;
            }

            if (tagValue >= 0)
            {
                bar.Top = 456 - (tagValue * (456 - 378) / 100); // Adjust top based on tag value
            }
            else
            {
                bar.Top = 456; // Adjust top based on tag value
            }

            // Remove negative sign if tag value is below 0
            if (tagValue < 0)
            {
                tagValue = -tagValue;
            }

            // Adjust height based on tag value percentage
            bar.Height = 83 * tagValue / 100;

            return tagValue;
        }
    }
}