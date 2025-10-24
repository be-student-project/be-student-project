//--------------------------------------------------------------
// Press F1 to get help about using script.
// To access an object that is not located in the current class, start the call with Globals.
// When using events and timers be cautious not to generate memoryleaks,
// please see the help for more information.
//---------------------------------------------------------------

namespace Neo.ApplicationFramework.Generated
{
    using System.Drawing;

    public partial class DimmingMenuDayNight
    {
        private void DimmingMenuDayNight_Opened(System.Object sender, System.EventArgs e)
        {
            DialogCloser.CloseDialogs(nameof(Globals.DimmingMenuBrilliance), nameof(Globals.DimmingMenuDayNight));
            this.FormBorderStyle = System.Windows.Forms.FormBorderStyle.None;
            Globals.Tags.ClosePopup.Value = true;

            if (Globals.Tags.theme.Value == ThemeVariables.Night)
            {
                ChangeThemeNight();
            }
            else if (Globals.Tags.theme.Value == ThemeVariables.Dusk)
            {
                ChangeThemeDusk();
            }
            else if (Globals.Tags.theme.Value == ThemeVariables.Day)
            {
                ChangeThemeDay();
            }
            else if (Globals.Tags.theme.Value == ThemeVariables.BrightDay)
            {
                ChangeThemeBrightDay();
            }
        }

        private void closePopBtn_MouseDown(System.Object sender, System.Windows.Forms.MouseEventArgs e)
        {
            Globals.Tags.ClosePopup.Value = false;
        }

        private void ChangeThemeNight()
        {
            BackgroundPop.Fill = Color.Black;
            Rectangle1.Outline = ThemeVariables.NightForeground;
            Text1.FontColor = ThemeVariables.NightForeground;
            Globals.Tags.popUpTheme.Value = 1;
            Globals.Tags.togglebutton_brilliance.Value = 2;
            Globals.Tags.dayBtn.Value = 3;
            Globals.Tags.PopupClose.Value = 1;
            Globals.Tags.theme.Value = ThemeVariables.Night;
        }

        private void ChangeThemeDusk()
        {
            BackgroundPop.Fill = ThemeVariables.DuskBackground;
            Rectangle1.Outline = ThemeVariables.DuskForeground;
            Text1.FontColor = Color.White;
            Globals.Tags.popUpTheme.Value = 0;
            Globals.Tags.togglebutton_brilliance.Value = 0;
            Globals.Tags.dayBtn.Value = 0;
            Globals.Tags.PopupClose.Value = 0;
            Globals.Tags.theme.Value = ThemeVariables.Dusk;
        }

        private void ChangeThemeBrightDay()
        {
            BackgroundPop.Fill = FromHex("#FFFFFF");
            Rectangle1.Outline = FromHex("#0000FF");
            Text1.FontColor = FromHex("#0000FF");
            Globals.Tags.popUpTheme.Value = 2;
            Globals.Tags.togglebutton_brilliance.Value = 4;
            Globals.Tags.dayBtn.Value = 2;
            Globals.Tags.PopupClose.Value = 2;
            Globals.Tags.theme.Value = ThemeVariables.BrightDay;
        }

        private void ChangeThemeDay()
        {
            BackgroundPop.Fill = FromHex("#FCFCFC");
            Rectangle1.Outline = FromHex("#7E7E7E");
            Text1.FontColor = FromHex("#7E7E7E");
            Globals.Tags.popUpTheme.Value = 3;
            Globals.Tags.togglebutton_brilliance.Value = 4;
            Globals.Tags.dayBtn.Value = 1;
            Globals.Tags.PopupClose.Value = 3;
            Globals.Tags.theme.Value = ThemeVariables.Day;
        }

        private void ToggleBtn_MouseDown(System.Object sender, System.Windows.Forms.MouseEventArgs e)
        {
            if (Globals.Tags.theme.Value == ThemeVariables.Night)
            {
                if (Globals.Tags.togglebutton_brilliance.Value == 2)
                {
                    Globals.Tags.togglebutton_brilliance.Value = 3;
                }
                else
                {
                    Globals.Tags.togglebutton_brilliance.Value = 2;
                }
            }
            if (Globals.Tags.theme.Value == ThemeVariables.Dusk)
            {
                if (Globals.Tags.togglebutton_brilliance.Value == 0)
                {
                    Globals.Tags.togglebutton_brilliance.Value = 1;
                }
                else
                {
                    Globals.Tags.togglebutton_brilliance.Value = 0;
                }
            }
            if (Globals.Tags.theme.Value == ThemeVariables.BrightDay || Globals.Tags.theme.Value == ThemeVariables.Day)
            {
                if (Globals.Tags.togglebutton_brilliance.Value == 4)
                {
                    Globals.Tags.togglebutton_brilliance.Value = 5;
                }
                else
                {
                    Globals.Tags.togglebutton_brilliance.Value = 4;
                }
            }
        }

        // GET THE STRING RGB HTML
        public static Color FromHex(string color)
        {
            return ColorTranslator.FromHtml(color);
        }

        private void NightBtn_MouseUp(System.Object sender, System.Windows.Forms.MouseEventArgs e)
        {
            Globals.Tags.ClosePopup.Value = true;
            ErrorMessage.Visible = false;
            ChangeThemeNight();
        }

        private void DuskBtn_MouseUp(System.Object sender, System.Windows.Forms.MouseEventArgs e)
        {
            Globals.Tags.ClosePopup.Value = true;
            ErrorMessage.Visible = false;
            ChangeThemeDusk();
        }

        private void DayBtn_MouseUp(System.Object sender, System.Windows.Forms.MouseEventArgs e)
        {
            Globals.Tags.ClosePopup.Value = true;
            ErrorMessage.Visible = false;
            ChangeThemeDay();
        }

        private void BrightDayBtn_MouseUp(System.Object sender, System.Windows.Forms.MouseEventArgs e)
        {
            Globals.Tags.ClosePopup.Value = true;
            ErrorMessage.Visible = false;
            ChangeThemeBrightDay();
        }
    }
}