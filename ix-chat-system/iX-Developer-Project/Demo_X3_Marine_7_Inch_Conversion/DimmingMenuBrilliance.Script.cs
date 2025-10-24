//--------------------------------------------------------------
//--------------------------------------------------------------
// Press F1 to get help about using script.
// To access an object that is not located in the current class, start the call with Globals.
// When using events and timers be cautious not to generate memoryleaks,
// please see the help for more information.
//---------------------------------------------------------------

namespace Neo.ApplicationFramework.Generated
{
    using System.Drawing;

    public partial class DimmingMenuBrilliance
    {
        private void DimmingMenuBrilliance_Opened(System.Object sender, System.EventArgs e)
        {
            DialogCloser.CloseDialogs(nameof(Globals.DimmingMenuBrilliance), nameof(Globals.DimmingMenuDayNight));
            this.FormBorderStyle = System.Windows.Forms.FormBorderStyle.None;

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

        private void ChangeThemeNight()
        {
            BackgroundPop.Fill = Color.Black;
            Rectangle.Outline = ThemeVariables.NightForeground;
            Rectangle2.Outline = ThemeVariables.NightForeground;
            Rectangle2.Fill = ThemeVariables.NightForeground;
            Text1.FontColor = ThemeVariables.NightForeground;
            Globals.Tags.PopupBtns.Value = 1;
            Globals.Tags.togglebutton_brilliance.Value = 2;
            Globals.Tags.PopupPlusMinus.Value = 1;
            SliderDay.Visible = false;
            SliderNight.Visible = true;
            SliderBrightDay.Visible = false;
            SliderDusk.Visible = false;
        }

        private void ChangeThemeDusk()
        {
            BackgroundPop.Fill = ThemeVariables.DuskBackground;
            Rectangle.Outline = ThemeVariables.DuskForeground;
            Text1.FontColor = Color.White;
            Globals.Tags.PopupBtns.Value = 0;
            Globals.Tags.togglebutton_brilliance.Value = 0;
            Globals.Tags.PopupPlusMinus.Value = 0;
            SliderDay.Visible = false;
            SliderNight.Visible = false;
            SliderBrightDay.Visible = false;
            SliderDusk.Visible = true;
        }

        private void ChangeThemeBrightDay()
        {
            BackgroundPop.Fill = ThemeVariables.BrightDayBackground;
            Rectangle.Outline = ThemeVariables.BrightDayForeground;
            Text1.FontColor = ThemeVariables.BrightDayForeground;
            Globals.Tags.PopupBtns.Value = 2;
            Globals.Tags.togglebutton_brilliance.Value = 4;
            Globals.Tags.PopupPlusMinus.Value = 2;
            SliderDay.Visible = false;
            SliderNight.Visible = false;
            SliderBrightDay.Visible = true;
            SliderDusk.Visible = false;
        }

        private void ChangeThemeDay()
        {
            BackgroundPop.Fill = ThemeVariables.DayBackground;
            Rectangle.Outline = ColorTranslator.FromHtml("#7E7E7E");
            Text1.FontColor = ThemeVariables.DayForeground;
            Globals.Tags.PopupBtns.Value = 3;
            Globals.Tags.togglebutton_brilliance.Value = 4;
            Globals.Tags.PopupPlusMinus.Value = 3;
            SliderDay.Visible = true;
            SliderNight.Visible = false;
            SliderBrightDay.Visible = false;
            SliderDusk.Visible = false;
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
            else if (Globals.Tags.theme.Value == ThemeVariables.Dusk)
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
            else if (Globals.Tags.theme.Value == ThemeVariables.Day || Globals.Tags.theme.Value == ThemeVariables.BrightDay)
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
    }
}