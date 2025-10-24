//--------------------------------------------------------------
// Press F1 to get help with using script.
// To access an object that is not located in the current class, start the call with Globals.
// When using events and timers be cautious not to generate memory leaks,
// please see the help for more information.
//---------------------------------------------------------------

namespace Neo.ApplicationFramework.Generated
{
    public partial class GlobalAlarmHandling
    {
        private readonly System.Timers.Timer lubOilTimer = new System.Timers.Timer(1000);

        private void GlobalAlarmHandling_Created(System.Object sender, System.EventArgs e)
        {
            Globals.AlarmServer.AlarmsChanged += AlarmServer_AlarmsChanged;
            lubOilTimer.Enabled = true;
            lubOilTimer.Elapsed += LubOilTimer_Elapsed;
            SetAlarmStatus();
        }

        /// <summary>
        /// Timer event to simulate changing temperature for the Lub Oil, to be able to trigger and fix
        /// the alarm for Lub Oil.
        /// </summary>
        private void LubOilTimer_Elapsed(object sender, System.Timers.ElapsedEventArgs e)
        {
            if (Globals.Tags.LubeOilPump1.Value == 1 && Globals.Tags.LubeOilTemperature.Value < 100)
            {
                Globals.Tags.LubeOilTemperature.Value++;
            }
            else if (Globals.Tags.LubeOilPump1.Value == 0 && Globals.Tags.LubeOilTemperature.Value > 60)
            {
                Globals.Tags.LubeOilTemperature.Value--;
            }
        }

        private void AlarmServer_AlarmsChanged(object sender, Interfaces.Events.AlarmEventsEventArgs e)
        {
            SetAlarmStatus();
        }

        /// <summary>
        /// Simple example on how alarms can be connected to a multi picture to display
        /// different states.
        /// </summary>
        private static void SetAlarmStatus()
        {
            if (Globals.AlarmServer.IsAnyAcknowledged && !Globals.AlarmServer.IsAnyActive)
            {
                Globals.Tags.Application_GVL_AlarmStatus_AS_1_.Value = 2;
                Globals.Tags.Application_GVL_Flash_AS_1_.Value = 0;
            }
            else if (Globals.AlarmServer.IsAnyActive)
            {
                Globals.Tags.Application_GVL_AlarmStatus_AS_1_.Value = 1;
                Globals.Tags.Application_GVL_Flash_AS_1_.Value = 1;
            }
            else
            {
                Globals.Tags.Application_GVL_AlarmStatus_AS_1_.Value = 0;
                Globals.Tags.Application_GVL_Flash_AS_1_.Value = 0;
            }
        }
    }
}