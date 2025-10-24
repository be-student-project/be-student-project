/*using System;
using System.Threading.Tasks;
using Beijer.Ix.ChatClient;

namespace Neo.ApplicationFramework.Generated
{
    public partial class ScriptModule1
    {
        private static ChatClient client = new ChatClient("http://127.0.0.1:3000");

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
                Globals.Tags.ResponseMessage.Value = "Processing...";
                
                // TEMPORARY: Hard-code a prompt for testing
                string prompt = "What is the status?";
                
                // Show what we're sending
                Globals.Tags.PromptText.Value = prompt;
                
                string response = await client.AskOnceAsync(prompt);
                Globals.Tags.ConnectionStatus.Value = true;
                Globals.Tags.ResponseMessage.Value = response;
            }
            catch (Exception ex)
            {
                Globals.Tags.ConnectionStatus.Value = false;
                Globals.Tags.ResponseMessage.Value = $"Error: {ex.Message}";
            }
        }

        public async void StreamPrompt()
        {
            try
            {
                // Set status to show we're processing
                Globals.Tags.StreamMessage.Value = "Starting stream...";
                
                // Get prompt from tag
                string prompt = Globals.Tags.PromptText.Value.ToString();
                
                if (string.IsNullOrEmpty(prompt))
                {
                    Globals.Tags.ConnectionStatus.Value = false;
                    Globals.Tags.StreamMessage.Value = "Please enter a prompt.";
                    return;
                }
                
                // Clear previous stream output
                Globals.Tags.StreamMessage.Value = "";
                
                await Task.Run(() => {
                    client.StreamWithEvents(prompt, (SseEvent evt) =>
                    {
                        // Append to stream message tag
                        string currentStream = Globals.Tags.StreamMessage.Value.ToString();
                        Globals.Tags.StreamMessage.Value = currentStream + $"[{evt.Event}] {evt.Data}\n";
                    });
                });
                
                Globals.Tags.ConnectionStatus.Value = true;
            }
            catch (Exception ex)
            {
                Globals.Tags.ConnectionStatus.Value = false;
                Globals.Tags.StreamMessage.Value = $"Error: {ex.Message}";
            }
        }
    }
} */