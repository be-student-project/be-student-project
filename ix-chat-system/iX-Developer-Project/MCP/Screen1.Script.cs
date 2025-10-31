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
	using System.Threading.Tasks;
	using Beijer.Ix.ChatClient;
    
    
    public partial class Screen1
    {
		private static ChatClient client = new ChatClient("http://127.0.0.1:8090");

        public async void TestConnection()
        {
            try
            {
                // Test if we can update tags at all
                Globals.Tags.ResponseMessage.Value = "Testing connection...";
                
                // Add a small delay to see the message
                await Task.Delay(1000);
                
                bool isConnected = await client.TestConnectionAsync();
                
                // Set result in tags that the screen can read
                Globals.Tags.ConnectionStatus.Value = isConnected;
                Globals.Tags.ResponseMessage.Value = isConnected ? "Connection: Successful" : "Connection: Failed";
                
                // Also try setting a simple test value
                Globals.Tags.StreamMessage.Value = $"Test completed at {DateTime.Now}";
            }
            catch (Exception ex)
            {
                Globals.Tags.ConnectionStatus.Value = false;
                Globals.Tags.ResponseMessage.Value = $"Error: {ex.Message}";
                Globals.Tags.StreamMessage.Value = $"Exception: {ex.ToString()}";
            }
        }

        public async void SendPrompt()
        {
            try
            {
                OutputTextBox.Text = "Processing...";
                
                string prompt = TextBox.Text;
                
                string response = await client.AskOnceAsync(prompt);
                Globals.Tags.ConnectionStatus.Value = true;
                OutputTextBox.Text = response;
            }
            catch (Exception ex)
            {
                Globals.Tags.ConnectionStatus.Value = false;
                OutputTextBox.Text = $"Error: {ex.Message}";
            }
        }

        public async void StreamPrompt()
        {
            try
            {
                // Set status to show we're processing
                OutputTextBox.Text = "Starting stream...";
                
                string prompt = m_TextBox.Text;
                
                if (string.IsNullOrEmpty(prompt))
                {
                    Globals.Tags.ConnectionStatus.Value = false;
                    OutputTextBox.Text = "Please enter a prompt.";
                    return;
                }
                
                // Clear previous stream output
                OutputTextBox.Text = "";
                
                await Task.Run(() => {
                    client.StreamWithEvents(prompt, (SseEvent evt) =>
                    {
                        // Append to stream message tag
                        string currentStream = OutputTextBox.Text;
                        OutputTextBox.Text = currentStream + $"[{evt.Event}] {evt.Data}\n";
                    });
                });
                
                Globals.Tags.ConnectionStatus.Value = true;
            }
            catch (Exception ex)
            {
                Globals.Tags.ConnectionStatus.Value = false;
                OutputTextBox.Text = $"Error: {ex.Message}";
            }
        }
		
		void SendPromptButton_Click(System.Object sender, System.EventArgs e)
		{
			SendPrompt();
		}
		void StreamPromptButton_Click(System.Object sender, System.EventArgs e)
		{
			StreamPrompt();
		}
		
		void TestConnectionButton_Click(System.Object sender, System.EventArgs e)
		{
			TestConnection();
		}
    }
}
